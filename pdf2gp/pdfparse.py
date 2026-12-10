"""Standard PDF content-stream parser for vector guitar TAB sheets.

Supports FlateDecode streams, compressed object streams (/ObjStm), single or
array /Contents, page-level /Resources inheritance, Form XObject (Do) recursion,
Type0 (Identity-H + ToUnicode with variable code_bytes) and Simple Fonts
(TrueType/Type1 with MacRoman/WinAnsi/Differences and ToUnicode), Tj/TJ text
operators with CTM-aware font sizing, and standard PDF path state machine
(m/l/c/v/y/re/h/S/s/f/F/f*/B/B*/b/b*/W/n).

Coordinates are PDF user space after applying the content transform (y points up).
"""

import math
import re
import zlib

# 常见 PDF Glyph Name 到 Unicode 字符映射（用于 SimpleFont /Differences）
_GLYPH_NAME_MAP = {
    "space": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "quotesingle": "'",
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "plus": "+",
    "comma": ",",
    "hyphen": "-",
    "minus": "-",
    "period": ".",
    "slash": "/",
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
    "bullet": "•",
    "endash": "–",
    "emdash": "—",
    "degree": "°",
    "onequarter": "¼",
    "onehalf": "½",
    "threequarters": "¾",
    "multiply": "×",
    "divide": "÷",
    "sharp": "♯",
    "flat": "♭",
    "natural": "♮",
}
for _ch in range(ord("A"), ord("Z") + 1):
    _GLYPH_NAME_MAP[chr(_ch)] = chr(_ch)
for _ch in range(ord("a"), ord("z") + 1):
    _GLYPH_NAME_MAP[chr(_ch)] = chr(_ch)


def _extract_dict_body(raw, pos):
    """从 << 位置提取配平嵌套 <<...>> 的字典内部字节切片，失败返回 None。"""
    if pos < 0 or raw[pos:pos + 2] != b"<<":
        return None
    depth = 0
    i = pos
    n = len(raw)
    while i < n:
        if raw[i:i + 2] == b"<<":
            depth += 1
            i += 2
            continue
        if raw[i:i + 2] == b">>":
            depth -= 1
            if depth == 0:
                return raw[pos + 2:i]
            i += 2
            continue
        if raw[i:i + 1] == b"(":
            # 跳过字面字符串内的括号干扰
            i += 1
            pdepth = 1
            while i < n and pdepth > 0:
                if raw[i:i + 1] == b"\\":
                    i += 2
                    continue
                if raw[i:i + 1] == b"(":
                    pdepth += 1
                elif raw[i:i + 1] == b")":
                    pdepth -= 1
                i += 1
            continue
        i += 1
    return None


def _extract_array_body(raw, pos):
    """从 [ 位置提取配平嵌套 [...] 的数组内部字节切片，失败返回 None。"""
    if pos < 0 or raw[pos:pos + 1] != b"[":
        return None
    depth = 0
    i = pos
    n = len(raw)
    while i < n:
        ch = raw[i:i + 1]
        if ch == b"[":
            depth += 1
        elif ch == b"]":
            depth -= 1
            if depth == 0:
                return raw[pos + 1:i]
        elif ch == b"(":
            i += 1
            pdepth = 1
            while i < n and pdepth > 0:
                if raw[i:i + 1] == b"\\":
                    i += 2
                    continue
                if raw[i:i + 1] == b"(":
                    pdepth += 1
                elif raw[i:i + 1] == b")":
                    pdepth -= 1
                i += 1
            continue
        i += 1
    return None


def _encoding_table(name):
    """根据标准 PDF 编码名称构建单字节码位映射表。"""
    table = {}
    if name == "MacRomanEncoding":
        codec = "mac_roman"
    elif name == "WinAnsiEncoding":
        codec = "cp1252"
    else:
        codec = "latin-1"
    for code in range(256):
        if code < 32:
            continue
        try:
            table[code] = bytes([code]).decode(codec)
        except UnicodeDecodeError:
            table[code] = chr(code)
    return table


# --------------------------------------------------------------------------
# low level object access
# --------------------------------------------------------------------------
class Pdf:
    def __init__(self, path):
        with open(path, "rb") as f:
            self.raw = f.read()
        self.objs = {}
        for m in re.finditer(rb"(\d+)\s+\d+\s+obj\b", self.raw):
            num = int(m.group(1))
            end = self.raw.find(b"endobj", m.end())
            if end >= 0:
                self.objs[num] = self.raw[m.end():end]
        self._unpack_obj_streams()
        self.pages = self._collect_pages()
        if not self.pages:
            raise ValueError("No supported PDF pages found (requires plain page objects).")
        self._font_cache = {}
        self._load_fonts()

    def _unpack_obj_streams(self):
        """解包 PDF 1.5+ 的 /ObjStm 压缩对象流，补全 self.objs。"""
        for num in list(self.objs):
            body = self.objs[num]
            head = body.split(b"stream", 1)[0]
            if not re.search(rb"/Type\s*/ObjStm\b", head):
                continue
            m_n = re.search(rb"/N\s+(\d+)", head)
            m_first = re.search(rb"/First\s+(\d+)", head)
            if not (m_n and m_first):
                continue
            data = self.stream_of(num)
            if not data:
                continue
            count = int(m_n.group(1))
            first = int(m_first.group(1))
            header = data[:first].decode("latin-1", errors="replace")
            nums = [int(x) for x in re.findall(r"\d+", header)]
            pairs = [(nums[2 * k], nums[2 * k + 1]) for k in range(min(count, len(nums) // 2))]
            for idx, (obj_id, rel_off) in enumerate(pairs):
                start = first + rel_off
                stop = first + pairs[idx + 1][1] if idx + 1 < len(pairs) else len(data)
                if obj_id not in self.objs and 0 <= start <= stop <= len(data):
                    self.objs[obj_id] = data[start:stop]

    def _collect_pages(self):
        """优先沿 Catalog -> Pages -> Kids 树按页面顺序展开，失败时回退排序扫描。"""
        root_id = None
        m_root = re.search(rb"/Root\s+(\d+)\s+\d+\s+R", self.raw)
        if m_root:
            root_id = int(m_root.group(1))
        else:
            for n, body in self.objs.items():
                if re.search(rb"/Type\s*/Catalog\b", body):
                    root_id = n
                    break

        if root_id is not None and root_id in self.objs:
            m_pages = re.search(rb"/Pages\s+(\d+)\s+\d+\s+R", self.objs[root_id])
            if m_pages:
                ordered = []
                visited = set()

                def walk(node_id):
                    if node_id in visited or node_id not in self.objs:
                        return
                    visited.add(node_id)
                    body = self.objs[node_id]
                    if re.search(rb"/Type\s*/Pages\b", body):
                        km = re.search(rb"/Kids\s*\[", body)
                        if km:
                            arr = _extract_array_body(body, km.end() - 1)
                            if arr is not None:
                                for ref in re.findall(rb"(\d+)\s+\d+\s+R", arr):
                                    walk(int(ref))
                    elif re.search(rb"/Type\s*/Page(?![a-zA-Z])", body):
                        ordered.append(node_id)

                walk(int(m_pages.group(1)))
                if ordered:
                    return ordered

        return [
            n for n in sorted(self.objs)
            if re.search(rb"/Type\s*/Page(?![a-zA-Z])", self.objs[n])
            and not re.search(rb"/Type\s*/Pages\b", self.objs[n])
        ]

    def stream_of(self, num):
        body = self.objs.get(num, b"")
        i = body.find(b"stream")
        if i < 0:
            return None
        j = body.find(b"\n", i)
        if j < 0:
            j = body.find(b"\r", i)
        if j < 0:
            return None
        j += 1
        k = body.find(b"endstream", j)
        if k < 0:
            return None
        raw = body[j:k]
        # 去掉 endstream 前的单个 CRLF/LF（避免影响无压缩文本或 zlib）
        if raw.endswith(b"\r\n"):
            raw = raw[:-2]
        elif raw.endswith((b"\n", b"\r")):
            raw = raw[:-1]
        if re.search(rb"/Filter\s*(?:/FlateDecode|\[\s*/FlateDecode)", body[:i]):
            try:
                return zlib.decompress(raw)
            except zlib.error:
                return raw
        try:
            return zlib.decompress(raw)
        except zlib.error:
            return raw

    def _resolve_dict_or_ref(self, parent_body, key_pattern):
        """解析键对应的内联字典或间接引用对象体。"""
        m_ref = re.search(key_pattern + rb"\s+(\d+)\s+\d+\s+R", parent_body)
        if m_ref:
            ref_id = int(m_ref.group(1))
            ref_body = self.objs.get(ref_id, b"")
            pos = ref_body.find(b"<<")
            inner = _extract_dict_body(ref_body, pos) if pos >= 0 else None
            return inner if inner is not None else ref_body
        m_dict = re.search(key_pattern + rb"\s*<<", parent_body)
        if m_dict:
            return _extract_dict_body(parent_body, m_dict.end() - 2)
        return None

    def _resolve_array_or_ref(self, parent_body, key_pattern):
        """解析键对应的内联数组或间接引用数组字节切片。"""
        m_ref = re.search(key_pattern + rb"\s+(\d+)\s+\d+\s+R", parent_body)
        if m_ref:
            ref_body = self.objs.get(int(m_ref.group(1)), b"")
            pos = ref_body.find(b"[")
            return _extract_array_body(ref_body, pos) if pos >= 0 else None
        m_arr = re.search(key_pattern + rb"\s*\[", parent_body)
        if m_arr:
            return _extract_array_body(parent_body, m_arr.end() - 1)
        return None

    # -- fonts ---------------------------------------------------------
    def _to_unicode(self, num):
        stream = self.stream_of(num)
        if not stream:
            return {}, 2
        data = stream.decode("latin-1")
        out = {}
        max_bytes = 0

        for mm in re.finditer(r"begincodespacerange(.*?)endcodespacerange", data, re.S):
            for hx in re.findall(r"<([0-9A-Fa-f]+)>", mm.group(1)):
                max_bytes = max(max_bytes, len(hx) // 2)

        def uni(hexstr):
            if len(hexstr) % 2 == 1:
                hexstr = "0" + hexstr
            raw_bytes = bytes.fromhex(hexstr)
            if len(raw_bytes) == 1:
                return chr(raw_bytes[0])
            return raw_bytes.decode("utf-16-be", errors="replace")

        for mm in re.finditer(r"beginbfchar(.*?)endbfchar", data, re.S):
            for a, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", mm.group(1)):
                max_bytes = max(max_bytes, len(a) // 2)
                out[int(a, 16)] = uni(c)
        for mm in re.finditer(r"beginbfrange(.*?)endbfrange", data, re.S):
            for a, b, rest in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]+>)",
                mm.group(1),
                re.S,
            ):
                max_bytes = max(max_bytes, len(a) // 2)
                start, end = int(a, 16), int(b, 16)
                if rest.startswith("["):
                    for i, item in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", rest)):
                        if start + i <= end:
                            out[start + i] = uni(item)
                else:
                    base = int(rest.strip("<>"), 16)
                    for k in range(end - start + 1):
                        out[start + k] = chr(base + k)
        return out, (max_bytes or 2)

    def _parse_cid_widths(self, cf_body):
        widths = {}
        arr = self._resolve_array_or_ref(cf_body, rb"/W")
        if arr is None:
            return widths
        toks = re.findall(r"\[|\]|-?\d+(?:\.\d+)?", arr.decode("latin-1"))
        i = 0
        while i < len(toks):
            t = toks[i]
            if t in "[]":
                i += 1
                continue
            cid = int(float(t))
            if i + 1 >= len(toks):
                break
            if toks[i + 1] == "[":
                i += 2
                k = 0
                while i < len(toks) and toks[i] != "]":
                    widths[cid + k] = float(toks[i])
                    i += 1
                    k += 1
                i += 1
            elif i + 2 < len(toks) and toks[i + 2] not in "[]":
                end_cid = int(float(toks[i + 1]))
                w = float(toks[i + 2])
                for c in range(cid, end_cid + 1):
                    widths[c] = w
                i += 3
            else:
                i += 1
        return widths

    def _parse_simple_encoding(self, body):
        """解析 Simple Font 的 /Encoding（内置编码或含 /Differences 的编码字典）。"""
        enc_dict = self._resolve_dict_or_ref(body, rb"/Encoding")
        if enc_dict is not None:
            m_base = re.search(rb"/BaseEncoding\s*/([A-Za-z0-9]+)", enc_dict)
            base_name = m_base.group(1).decode("ascii", errors="ignore") if m_base else "WinAnsiEncoding"
            table = _encoding_table(base_name)
            diff = self._resolve_array_or_ref(enc_dict, rb"/Differences")
            if diff is not None:
                code = 0
                for tok in re.findall(rb"/([^\s/()<>[\]{}%]+)|(\d+)", diff):
                    if tok[1]:
                        code = int(tok[1])
                    elif tok[0]:
                        gname = tok[0].decode("latin-1")
                        if gname in _GLYPH_NAME_MAP:
                            table[code] = _GLYPH_NAME_MAP[gname]
                        code += 1
            return table

        m_enc = re.search(rb"/Encoding\s*/([A-Za-z0-9]+)", body)
        if m_enc:
            return _encoding_table(m_enc.group(1).decode("ascii", errors="ignore"))
        return _encoding_table("WinAnsiEncoding")

    def _parse_font_obj(self, num):
        if num in self._font_cache:
            return self._font_cache[num]
        body = self.objs.get(num, b"")
        is_type0 = bool(re.search(rb"/Subtype\s*/Type0\b", body))
        tu = re.search(rb"/ToUnicode\s+(\d+)\s+\d+\s+R", body)
        uni, code_bytes = self._to_unicode(int(tu.group(1))) if tu else ({}, 2 if is_type0 else 1)

        widths = {}
        default_width = 1000.0 if is_type0 else 500.0
        enc_map = {}

        if is_type0:
            desc_arr = self._resolve_array_or_ref(body, rb"/DescendantFonts")
            if desc_arr is not None:
                m_cf = re.search(rb"(\d+)\s+\d+\s+R", desc_arr)
                if m_cf:
                    cf = self.objs.get(int(m_cf.group(1)), b"")
                    m_dw = re.search(rb"/DW\s+(\d+(?:\.\d+)?)", cf)
                    if m_dw:
                        default_width = float(m_dw.group(1))
                    widths = self._parse_cid_widths(cf)
            if not tu or code_bytes <= 0:
                code_bytes = 2
        else:
            code_bytes = 1
            enc_map = self._parse_simple_encoding(body)
            m_fc = re.search(rb"/FirstChar\s+(\d+)", body)
            w_arr = self._resolve_array_or_ref(body, rb"/Widths")
            if m_fc and w_arr is not None:
                first = int(m_fc.group(1))
                for idx, w in enumerate(re.findall(rb"-?\d+(?:\.\d+)?", w_arr)):
                    widths[first + idx] = float(w)

        fd = {
            "uni": uni,
            "enc": enc_map,
            "widths": widths,
            "default_width": default_width,
            "is_type0": is_type0,
            "code_bytes": code_bytes,
        }
        self._font_cache[num] = fd
        return fd

    def _extract_resources(self, res_dict):
        """从 /Resources 字典中解析 Font 与 XObject 映射表。"""
        fonts = {}
        xobjs = {}
        if res_dict is None:
            return fonts, xobjs
        font_dict = self._resolve_dict_or_ref(res_dict, rb"/Font")
        if font_dict is not None:
            for name, ref in re.findall(rb"/([^\s/()<>[\]{}%]+)\s+(\d+)\s+\d+\s+R", font_dict):
                fonts[name.decode("latin-1")] = self._parse_font_obj(int(ref))
        xobj_dict = self._resolve_dict_or_ref(res_dict, rb"/XObject")
        if xobj_dict is not None:
            for name, ref in re.findall(rb"/([^\s/()<>[\]{}%]+)\s+(\d+)\s+\d+\s+R", xobj_dict):
                xobjs[name.decode("latin-1")] = int(ref)
        return fonts, xobjs

    def _page_resources(self, page_num):
        """沿页节点及其 /Parent 链查找并合并当前页可用的字体与 XObject 资源映射。"""
        cur = page_num
        chain = []
        visited = set()
        while cur is not None and cur not in visited and cur in self.objs:
            visited.add(cur)
            chain.append(self.objs[cur])
            m_par = re.search(rb"/Parent\s+(\d+)\s+\d+\s+R", self.objs[cur])
            cur = int(m_par.group(1)) if m_par else None

        fonts = {}
        xobjs = {}
        for node_body in reversed(chain):
            res_dict = self._resolve_dict_or_ref(node_body, rb"/Resources")
            if res_dict is None:
                continue
            f_map, x_map = self._extract_resources(res_dict)
            fonts.update(f_map)
            xobjs.update(x_map)
        return fonts, xobjs

    def _load_fonts(self):
        refs = {}
        for n in sorted(self.objs):
            font_dict = self._resolve_dict_or_ref(self.objs[n], rb"/Font")
            if font_dict is not None:
                for name, ref in re.findall(rb"/([^\s/()<>[\]{}%]+)\s+(\d+)\s+\d+\s+R", font_dict):
                    refs[name.decode("latin-1")] = int(ref)
        self.fonts = {name: self._parse_font_obj(num) for name, num in refs.items()}

    # -- page content --------------------------------------------------
    def page_content(self, index):
        page = self.objs[self.pages[index]]
        arr_body = self._resolve_array_or_ref(page, rb"/Contents")
        if arr_body is not None:
            chunks = []
            for ref in re.findall(rb"(\d+)\s+\d+\s+R", arr_body):
                s = self.stream_of(int(ref))
                if s:
                    chunks.append(s)
            if chunks:
                return b"\n".join(chunks).decode("latin-1")
        c = re.search(rb"/Contents\s+(\d+)\s+\d+\s+R", page)
        if not c:
            raise ValueError(f"Page {index + 1}: expected a valid /Contents stream.")
        s = self.stream_of(int(c.group(1)))
        if s is None:
            raise ValueError(f"Page {index + 1}: missing content stream.")
        return s.decode("latin-1")

    def parse_page(self, index):
        """Return dict(segs, rects, fills, glyphs, beziers) for one page."""
        toks = tokenize(self.page_content(index))
        page_fonts, page_xobjs = self._page_resources(self.pages[index])
        if not page_fonts:
            page_fonts = self.fonts
        runner = _PageStreamRunner(self)
        runner.exec_tokens(toks, page_fonts, page_xobjs)
        return {
            "segs": runner.segs,
            "rects": runner.rects,
            "fills": runner.fills,
            "glyphs": runner.glyphs,
            "beziers": runner.beziers,
        }


class _PageStreamRunner:
    """执行单页 PDF 内容流（含递归 Form XObject）并收集几何与字形输出。"""

    def __init__(self, pdf):
        self.pdf = pdf
        self.ctm = (1, 0, 0, 1, 0, 0)
        self.stack = []
        self.tm = (1, 0, 0, 1, 0, 0)
        self.tlm = self.tm
        self.fname = None
        self.fs = 10.0
        self.tc = 0.0
        self.tw = 0.0
        self.th = 1.0
        self.tl = 0.0
        self.lw = 1.0
        self.fill = (0, 0, 0)
        self.stroke = (0, 0, 0)

        self.segs = []      # (p0, p1, linewidth, color)
        self.rects = []     # (x, y, w, h, fillcolor)
        self.fills = []     # (points, fillcolor)
        self.beziers = []   # (p0, c1, c2, p3) in device space
        self.glyphs = []
        self.subpaths = []
        self.cur_sub = []
        self.bt_id = 0

    def _flush_cur_sub(self):
        if self.cur_sub:
            self.subpaths.append(self.cur_sub)
            self.cur_sub = []

    def _close_cur_sub(self):
        if self.cur_sub:
            if len(self.cur_sub) > 1 and self.cur_sub[-1] != self.cur_sub[0]:
                self.cur_sub.append(self.cur_sub[0])
            self.subpaths.append(self.cur_sub)
            self.cur_sub = []

    def _record_axis_aligned_rect(self, pts, color):
        """将 4/5 顶点的轴对齐矩形同步记录到 rects（兼容 re f/S 与 m l l l h f/S）。"""
        if len(pts) in (4, 5):
            xs = sorted({round(p[0], 3) for p in pts})
            ys = sorted({round(p[1], 3) for p in pts})
            if len(xs) == 2 and len(ys) == 2:
                w = xs[1] - xs[0]
                h = ys[1] - ys[0]
                if w > 0 and h > 0:
                    self.rects.append((xs[0], ys[0], w, h, color))

    def _do_stroke(self, record_rects=True):
        self._flush_cur_sub()
        for sp in self.subpaths:
            if len(sp) >= 2:
                pts = [apply(self.ctm, x, y) for x, y in sp]
                for i in range(len(pts) - 1):
                    self.segs.append((pts[i], pts[i + 1], self.lw, self.stroke))
                if record_rects and len(sp) >= 4 and sp[0] == sp[-1]:
                    self._record_axis_aligned_rect(pts, self.stroke)

    def _do_fill(self):
        self._flush_cur_sub()
        for sp in self.subpaths:
            if len(sp) >= 3:
                pts = [apply(self.ctm, x, y) for x, y in sp]
                self.fills.append((pts, self.fill))
                self._record_axis_aligned_rect(pts, self.fill)

    def _emit_code(self, fd, code):
        if code in fd["uni"]:
            ch = fd["uni"][code]
        elif not fd["is_type0"]:
            ch = fd["enc"].get(code, chr(code))
        else:
            ch = "\ufffd"

        trm = mul((self.fs * self.th, 0, 0, self.fs, 0, 0), mul(self.tm, self.ctm))
        eff_size = math.hypot(trm[0], trm[1]) or abs(self.fs)
        self.glyphs.append({
            "font": self.fname,
            "ch": ch,
            "x": trm[4],
            "y": trm[5],
            "size": eff_size,
            "bt": self.bt_id,
        })
        w = fd["widths"].get(code, fd["default_width"])
        adv = (w / 1000.0 * self.fs + self.tc + (self.tw if ch == " " else 0.0)) * self.th
        self.tm = mul((1, 0, 0, 1, adv, 0), self.tm)

    def _emit_text_ops(self, cur_ops, cur_fonts):
        fd = cur_fonts.get(self.fname) or self.pdf.fonts.get(self.fname) or {
            "uni": {}, "enc": {}, "widths": {},
            "default_width": 500.0, "is_type0": False, "code_bytes": 1,
        }
        cbytes = max(1, int(fd.get("code_bytes", 1)))
        for kind, val in cur_ops:
            if kind == "hex":
                step = cbytes * 2
                for i in range(0, len(val) - step + 1, step):
                    self._emit_code(fd, int(val[i:i + step], 16))
            elif kind == "str":
                if fd["is_type0"] and cbytes >= 2:
                    raw_b = val.encode("latin-1", errors="replace")
                    for i in range(0, len(raw_b) - cbytes + 1, cbytes):
                        self._emit_code(fd, int.from_bytes(raw_b[i:i + cbytes], "big"))
                else:
                    for ch_raw in val:
                        self._emit_code(fd, ord(ch_raw))
            elif kind == "num":
                adv = (-val / 1000.0) * self.fs * self.th
                self.tm = mul((1, 0, 0, 1, adv, 0), self.tm)

    def _handle_text_op(self, op, nums, names, ops, cur_fonts):
        if op == "BT":
            self.bt_id += 1
            self.tm = (1, 0, 0, 1, 0, 0)
            self.tlm = self.tm
        elif op == "Tc" and nums:
            self.tc = nums[-1]
        elif op == "Tw" and nums:
            self.tw = nums[-1]
        elif op == "Tz" and nums:
            self.th = nums[-1] / 100.0
        elif op == "TL" and nums:
            self.tl = nums[-1]
        elif op == "Tf":
            if nums:
                self.fs = nums[-1]
            if names:
                self.fname = names[-1]
        elif op == "Tm" and len(nums) >= 6:
            self.tm = tuple(nums[-6:])
            self.tlm = self.tm
        elif op == "Td" and len(nums) >= 2:
            self.tm = mul((1, 0, 0, 1, nums[-2], nums[-1]), self.tlm)
            self.tlm = self.tm
        elif op == "TD" and len(nums) >= 2:
            self.tl = -nums[-1]
            self.tm = mul((1, 0, 0, 1, nums[-2], nums[-1]), self.tlm)
            self.tlm = self.tm
        elif op == "T*":
            self.tm = mul((1, 0, 0, 1, 0, -self.tl), self.tlm)
            self.tlm = self.tm
        elif op in ("Tj", "TJ"):
            self._emit_text_ops(ops, cur_fonts)
        elif op == "'":
            self.tm = mul((1, 0, 0, 1, 0, -self.tl), self.tlm)
            self.tlm = self.tm
            self._emit_text_ops(ops, cur_fonts)
        elif op == '"':
            if len(nums) >= 2:
                self.tw, self.tc = nums[-2], nums[-1]
            self.tm = mul((1, 0, 0, 1, 0, -self.tl), self.tlm)
            self.tlm = self.tm
            self._emit_text_ops(ops, cur_fonts)

    def _handle_path_op(self, op, nums):
        if op == "re" and len(nums) >= 4:
            self._flush_cur_sub()
            x, y, w, h = nums[-4:]
            self.subpaths.append([
                (x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y),
            ])
        elif op == "m" and len(nums) >= 2:
            self._flush_cur_sub()
            self.cur_sub = [(nums[-2], nums[-1])]
        elif op == "l" and len(nums) >= 2:
            self.cur_sub.append((nums[-2], nums[-1]))
        elif op == "c" and len(nums) >= 6:
            x1, y1, x2, y2, x3, y3 = nums[-6:]
            p0 = apply(self.ctm, *self.cur_sub[-1]) if self.cur_sub else (0.0, 0.0)
            self.beziers.append(
                (p0, apply(self.ctm, x1, y1), apply(self.ctm, x2, y2), apply(self.ctm, x3, y3))
            )
            self.cur_sub.append((x3, y3))
        elif op == "v" and len(nums) >= 4:
            x2, y2, x3, y3 = nums[-4:]
            p0_raw = self.cur_sub[-1] if self.cur_sub else (0.0, 0.0)
            p0 = apply(self.ctm, *p0_raw)
            self.beziers.append((p0, p0, apply(self.ctm, x2, y2), apply(self.ctm, x3, y3)))
            self.cur_sub.append((x3, y3))
        elif op == "y" and len(nums) >= 4:
            x1, y1, x3, y3 = nums[-4:]
            p0 = apply(self.ctm, *self.cur_sub[-1]) if self.cur_sub else (0.0, 0.0)
            p3 = apply(self.ctm, x3, y3)
            self.beziers.append((p0, apply(self.ctm, x1, y1), p3, p3))
            self.cur_sub.append((x3, y3))
        elif op == "h":
            self._close_cur_sub()
        elif op == "S":
            self._do_stroke()
            self.subpaths = []
        elif op == "s":
            self._close_cur_sub()
            self._do_stroke()
            self.subpaths = []
        elif op in ("f", "F", "f*"):
            self._do_fill()
            self.subpaths = []
        elif op in ("B", "B*"):
            self._do_fill()
            self._do_stroke(record_rects=False)
            self.subpaths = []
        elif op in ("b", "b*"):
            self._close_cur_sub()
            self._do_fill()
            self._do_stroke(record_rects=False)
            self.subpaths = []
        elif op == "n":
            self.subpaths = []
            self.cur_sub = []

    def _exec_form_xobject(self, name, cur_fonts, cur_xobjs, depth, active_xobjs):
        xobj_id = cur_xobjs.get(name)
        if xobj_id is None or depth >= 8 or xobj_id in active_xobjs:
            return
        xbody = self.pdf.objs.get(xobj_id, b"")
        xhead = xbody.split(b"stream", 1)[0]
        if not re.search(rb"/Subtype\s*/Form\b", xhead):
            return
        xstream = self.pdf.stream_of(xobj_id)
        if not xstream:
            return
        form_matrix = (1, 0, 0, 1, 0, 0)
        m_arr = self.pdf._resolve_array_or_ref(xhead, rb"/Matrix")
        if m_arr is not None:
            m_nums = [float(v) for v in re.findall(rb"-?\d+(?:\.\d+)?", m_arr)]
            if len(m_nums) >= 6:
                form_matrix = tuple(m_nums[:6])
        sub_fonts = dict(cur_fonts)
        sub_xobjs = dict(cur_xobjs)
        sub_res = self.pdf._resolve_dict_or_ref(xhead, rb"/Resources")
        if sub_res is not None:
            sf, sx = self.pdf._extract_resources(sub_res)
            sub_fonts.update(sf)
            sub_xobjs.update(sx)
        saved = (
            self.ctm, self.lw, self.fs, self.fname, self.fill, self.stroke,
            self.tc, self.tw, self.th, self.tl, self.tm, self.tlm,
            self.subpaths, self.cur_sub,
        )
        self.ctm = mul(form_matrix, self.ctm)
        self.subpaths = []
        self.cur_sub = []
        try:
            self.exec_tokens(
                tokenize(xstream.decode("latin-1")),
                sub_fonts,
                sub_xobjs,
                depth + 1,
                active_xobjs | {xobj_id},
            )
        finally:
            (
                self.ctm, self.lw, self.fs, self.fname, self.fill, self.stroke,
                self.tc, self.tw, self.th, self.tl, self.tm, self.tlm,
                self.subpaths, self.cur_sub,
            ) = saved

    def exec_tokens(self, cur_toks, cur_fonts, cur_xobjs, depth=0, active_xobjs=frozenset()):
        ops = []
        for tok, kind in cur_toks:
            if kind != "op":
                if kind != "arr":
                    ops.append((kind, tok))
                continue
            op = tok
            nums = [o[1] for o in ops if o[0] == "num"]
            names = [o[1] for o in ops if o[0] == "name"]

            if op == "q":
                self.stack.append((
                    self.ctm, self.lw, self.fs, self.fname, self.fill, self.stroke,
                    self.tc, self.tw, self.th, self.tl,
                ))
            elif op == "Q":
                if self.stack:
                    (
                        self.ctm, self.lw, self.fs, self.fname, self.fill, self.stroke,
                        self.tc, self.tw, self.th, self.tl,
                    ) = self.stack.pop()
            elif op == "cm" and len(nums) >= 6:
                self.ctm = mul(tuple(nums[-6:]), self.ctm)
            elif op == "w" and nums:
                self.lw = nums[-1]
            elif op in ("sc", "scn", "rg", "g"):
                if len(nums) >= 3:
                    self.fill = tuple(int(255 * v) for v in nums[-3:])
                elif len(nums) == 1:
                    self.fill = (int(255 * nums[-1]),) * 3
            elif op in ("SC", "SCN", "RG", "G"):
                if len(nums) >= 3:
                    self.stroke = tuple(int(255 * v) for v in nums[-3:])
                elif len(nums) == 1:
                    self.stroke = (int(255 * nums[-1]),) * 3
            elif op in ("BT", "Tc", "Tw", "Tz", "TL", "Tf", "Tm", "Td", "TD", "T*", "Tj", "TJ", "'", '"'):
                self._handle_text_op(op, nums, names, ops, cur_fonts)
            elif op in ("re", "m", "l", "c", "v", "y", "h", "S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
                self._handle_path_op(op, nums)
            elif op == "Do" and names:
                self._exec_form_xobject(names[-1], cur_fonts, cur_xobjs, depth, active_xobjs)
            ops = []


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2,
    )


def apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def tokenize(s):
    i, n = 0, len(s)
    out = []
    while i < n:
        ch = s[i]
        if ch in " \t\r\n\f\x00":
            i += 1
            continue
        if ch == "%":
            j = s.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if ch == "/":
            j = i + 1
            while j < n and s[j] not in " \t\r\n\f()<>[]{}/%":
                j += 1
            out.append((s[i + 1:j], "name"))
            i = j
            continue
        if ch == "(":
            depth, j, buf = 1, i + 1, []
            escapes = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
            while j < n:
                c2 = s[j]
                if c2 == "\\":
                    j += 1
                    if j >= n:
                        break
                    esc = s[j]
                    if esc in escapes:
                        buf.append(escapes[esc])
                        j += 1
                    elif esc in "\r\n":
                        if esc == "\r" and j + 1 < n and s[j + 1] == "\n":
                            j += 2
                        else:
                            j += 1
                    elif "0" <= esc <= "7":
                        oct_digits = esc
                        j += 1
                        for _ in range(2):
                            if j < n and "0" <= s[j] <= "7":
                                oct_digits += s[j]
                                j += 1
                            else:
                                break
                        buf.append(chr(int(oct_digits, 8) & 0xFF))
                    else:
                        buf.append(esc)
                        j += 1
                    continue
                if c2 == "(":
                    depth += 1
                elif c2 == ")":
                    depth -= 1
                    if depth == 0:
                        break
                buf.append(c2)
                j += 1
            out.append(("".join(buf), "str"))
            i = j + 1
            continue
        if ch == "<":
            if s[i:i + 2] == "<<":
                out.append(("<<", "op"))
                i += 2
                continue
            j = s.find(">", i)
            if j < 0:
                raise ValueError("Unterminated PDF hex string.")
            out.append((s[i + 1:j], "hex"))
            i = j + 1
            continue
        if ch == ">":
            if s[i:i + 2] == ">>":
                out.append((">>", "op"))
                i += 2
                continue
            i += 1
            continue
        if ch in "[]":
            out.append((ch, "arr"))
            i += 1
            continue
        if ch in "{}":
            out.append((ch, "op"))
            i += 1
            continue
        j = i
        while j < n and s[j] not in " \t\r\n\f()<>[]{}/%":
            j += 1
        if j == i:
            raise ValueError(f"Unexpected PDF delimiter at offset {i}.")
        tok = s[i:j]
        i = j
        try:
            out.append((float(tok), "num"))
        except ValueError:
            out.append((tok, "op"))
    return out
