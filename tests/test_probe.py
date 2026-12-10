"""针对 pdf2gp.probe 的单元测试（不创建 Tk 窗口）。"""
from pathlib import Path
import tempfile
import unittest
import zlib

from pdf2gp.probe import (
    ScoreInfo,
    note_names_to_midi,
    parse_tempo_from_text,
    parse_tuning_from_text,
    probe_pdf,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def _build_minimal_pdf(page_streams: list[bytes]) -> bytes:
    """构造仅含基本对象与 FlateDecode 内容流的极简合法 PDF 字节。"""
    objs: list[tuple[int, bytes]] = []
    # 对象 1: Catalog, 对象 2: Pages
    page_ids = []
    next_id = 3
    for stream_bytes in page_streams:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)
        objs.append(
            (
                page_id,
                f"<< /Type /Page /Parent 2 0 R /Contents {content_id} 0 R >>".encode("ascii"),
            )
        )
        compressed = zlib.compress(stream_bytes)
        objs.append(
            (
                content_id,
                b"<< /Length "
                + str(len(compressed)).encode("ascii")
                + b" /Filter /FlateDecode >>\nstream\n"
                + compressed
                + b"\nendstream",
            )
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    all_objs = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")),
        *objs,
    ]
    buf = bytearray(b"%PDF-1.4\n")
    for obj_id, body in all_objs:
        buf.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")
    buf.extend(b"%%EOF\n")
    return bytes(buf)


def _tab_staff_stream(y0: float, x0: float = 40.0, x1: float = 540.0, gap: float = 6.0) -> bytes:
    """生成 6 条水平弦线的 PDF 路径命令。"""
    cmds = []
    for idx in range(6):
        y = y0 + idx * gap
        cmds.append(f"{x0:.1f} {y:.1f} m {x1:.1f} {y:.1f} l S")
    return "\n".join(cmds).encode("ascii")


class ProbeTest(unittest.TestCase):
    def test_probe_real_examples(self):
        two_bars = probe_pdf(EXAMPLES / "two-bars.pdf")
        self.assertEqual(
            two_bars,
            ScoreInfo(tracks=2, tempo=None, tuning=None, title=None, artist=None),
        )

        optional_cases = [
            (
                "EXPOSE 'Burn Out!!!'[Gt1_2].pdf",
                ScoreInfo(
                    tracks=2,
                    tempo=190,
                    tuning=(36, 43, 48, 53, 57, 62),
                    title="EXPOSE 'Burn Out!!!'",
                    artist="RAISE A SUILEN",
                    time_signature=(4, 4),
                ),
            ),
            (
                "Final 轻音少女(K-ON) - Don't say lazy.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=181,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title='Don\'t Say "Lazy"',
                    artist="轻音少女",
                    time_signature=(4, 4),
                ),
            ),
            (
                "Final Roselia - Louder 吉他.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=195,
                    tuning=(38, 45, 50, 55, 59, 64),
                    title="LOUDER",
                    artist="Roselia",
                    time_signature=(4, 4),
                ),
            ),
            (
                "Final 滑滑蛋  Yui主音吉他.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=180,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title="Fuwa Fuwa Time",
                    artist="K-ON",
                    time_signature=(4, 4),
                ),
            ),
            (
                "Final春日影 吉他.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=97,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title="\u6625\u2f47\u5f71",
                    artist="MyGO!!!!!",
                    time_signature=(6, 8),
                ),
            ),
            (
                "Lost one的号哭 Final 吉他.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=162,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title="ロストワンの号哭",
                    artist=None,
                    time_signature=(4, 4),
                ),
            ),
            (
                "Final 花の塔 主音吉他.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=170,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title="花之塔",
                    artist=None,
                    time_signature=(4, 4),
                ),
            ),
            (
                "Final God Knows 主音吉他.pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=150,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title="God Knows",
                    artist=None,
                    time_signature=(4, 4),
                ),
            ),
            (
                "tst(1).pdf",
                ScoreInfo(
                    tracks=1,
                    tempo=100,
                    tuning=None,
                    title=None,
                    artist=None,
                    time_signature=(4, 4),
                ),
            ),
        ]
        for filename, expected in optional_cases:
            pdf_path = EXAMPLES / filename
            if not pdf_path.is_file():
                continue
            with self.subTest(pdf=filename):
                self.assertEqual(probe_pdf(pdf_path), expected)

    def test_note_names_to_midi(self):
        self.assertEqual(
            note_names_to_midi(["E", "A", "D", "G", "B", "E"]),
            (40, 45, 50, 55, 59, 64),
        )
        self.assertEqual(
            note_names_to_midi(["C", "G", "C", "F", "A", "D"]),
            (36, 43, 48, 53, 57, 62),
        )
        self.assertEqual(
            note_names_to_midi(["Eb", "Ab", "Db", "Gb", "Bb", "Eb"]),
            (39, 44, 49, 54, 58, 63),
        )
        self.assertEqual(
            note_names_to_midi(["D#", "G#", "C#", "F#", "A#", "D#"]),
            (39, 44, 49, 54, 58, 63),
        )
        self.assertEqual(
            note_names_to_midi(["E2", "A2", "D3", "G3", "B3", "E4"]),
            (40, 45, 50, 55, 59, 64),
        )
        self.assertEqual(
            note_names_to_midi(["C2", "G2", "C3", "F3", "A3", "D4"]),
            (36, 43, 48, 53, 57, 62),
        )
        # SMuFL 与 Unicode 升降号
        self.assertEqual(
            note_names_to_midi(["E\ue260", "A\ue260", "D\ue260", "G\ue260", "B\ue260", "E\ue260"]),
            (39, 44, 49, 54, 58, 63),
        )
        self.assertEqual(
            note_names_to_midi(["C♯", "G♯", "C♯", "F♯", "A♯", "D♯"]),
            (37, 44, 49, 54, 58, 63),
        )
        # 未收录在常见表里的通用推导（全四度调弦）
        self.assertEqual(
            note_names_to_midi(["E", "A", "D", "G", "C", "F"]),
            (40, 45, 50, 55, 60, 65),
        )

        with self.assertRaises(ValueError):
            note_names_to_midi(["E", "A", "D"])
        with self.assertRaises(ValueError):
            note_names_to_midi(["E", "A", "H", "G", "B", "E"])

    def test_parse_tuning_from_text(self):
        cases = [
            ("Standard tuning", (40, 45, 50, 55, 59, 64)),
            ("标准调弦", (40, 45, 50, 55, 59, 64)),
            ("Drop D", (38, 45, 50, 55, 59, 64)),
            ("Dropped D", (38, 45, 50, 55, 59, 64)),
            ("Drop C#", (37, 44, 49, 54, 58, 63)),
            ("Dropped C#", (37, 44, 49, 54, 58, 63)),
            ("Drop Db", (37, 44, 49, 54, 58, 63)),
            ("Drop C", (36, 43, 48, 53, 57, 62)),
            ("Dropped C", (36, 43, 48, 53, 57, 62)),
            ("Standard E", (40, 45, 50, 55, 59, 64)),
            ("Half step down", (39, 44, 49, 54, 58, 63)),
            ("Eb tuning", (39, 44, 49, 54, 58, 63)),
            ("D# standard", (39, 44, 49, 54, 58, 63)),
            ("降半音", (39, 44, 49, 54, 58, 63)),
            ("Full step down", (38, 43, 48, 53, 57, 62)),
            ("D standard", (38, 43, 48, 53, 57, 62)),
            ("全音降", (38, 43, 48, 53, 57, 62)),
            ("DADGAD", (38, 45, 50, 55, 57, 62)),
            ("Drop B", (35, 42, 47, 52, 56, 61)),
            ("Tuning: C G C F A D", (36, 43, 48, 53, 57, 62)),
            ("Tuning: E2 A2 D3 G3 B3 E4", (40, 45, 50, 55, 59, 64)),
            # 高到低（1 弦到 6 弦）自动反转为 6 弦到 1 弦
            ("Tuning: E B G D A E", (40, 45, 50, 55, 59, 64)),
            ("Tuning: D A F C G C", (36, 43, 48, 53, 57, 62)),
            ("Tuning: E4 B3 G3 D3 A2 E2", (40, 45, 50, 55, 59, 64)),
            # 弦号赋值写法
            ("1=E 2=B 3=G 4=D 5=A 6=E", (40, 45, 50, 55, 59, 64)),
            ("6=C 5=G 4=C 3=F 2=A 1=D", (36, 43, 48, 53, 57, 62)),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(parse_tuning_from_text(text), expected)

        # 不应误匹配普通和弦行或标题
        self.assertIsNone(parse_tuning_from_text("Cm Bb Ab G Cm F"))
        self.assertIsNone(parse_tuning_from_text("Intro - Guitar I"))

    def test_parse_tempo_from_text(self):
        self.assertEqual(parse_tempo_from_text("\ue1d5 = 190"), 190)
        self.assertEqual(parse_tempo_from_text("Moderate  = 181"), 181)
        self.assertEqual(parse_tempo_from_text("♩ = 120"), 120)
        self.assertEqual(parse_tempo_from_text("Tempo = 96"), 96)
        self.assertEqual(parse_tempo_from_text("140 BPM"), 140)
        self.assertEqual(parse_tempo_from_text("BPM: 120"), 120)
        self.assertEqual(parse_tempo_from_text(" = 165"), 165)

        # 排除简谱调号、非速度字段及越界值
        self.assertIsNone(parse_tempo_from_text("1=C"))
        self.assertIsNone(parse_tempo_from_text("Part A = 45"))
        self.assertIsNone(parse_tempo_from_text("Tempo = 15"))
        self.assertIsNone(parse_tempo_from_text("Tempo = 450"))

    def test_probe_falls_back_to_second_page_when_first_has_no_tabs(self):
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "cover_then_tab.pdf"
            page1 = b""  # 第 1 页无任何六线谱
            page2 = _tab_staff_stream(660.0)
            pdf_path.write_bytes(_build_minimal_pdf([page1, page2]))

            info = probe_pdf(pdf_path)
            self.assertEqual(info, ScoreInfo(tracks=1, tempo=None, tuning=None))

    def test_probe_supports_scaled_staff_simple_font_tj_and_contents_array(self):
        # 构造含 SimpleFont (MacRomanEncoding + TJ 数组)、缩放坐标系 (gap=12pt) 与 /Contents 流数组
        staff_part = _tab_staff_stream(600.0, x0=50.0, x1=860.0, gap=12.0)
        text_part = (
            b"q 0.15 0 0 0.15 80 780 cm BT 100 0 0 100 0 0 Tm /TT1 1 Tf "
            b"[(Dr) -0.2 (opped D)] TJ ET Q\n"
            b"q 0.15 0 0 0.15 80 740 cm BT 100 0 0 100 0 0 Tm /TT1 1 Tf "
            b"[(Tempo ) 0.2 (= 168)] TJ ET Q\n"
        )
        font_obj = b"<< /Type /Font /Subtype /TrueType /Encoding /MacRomanEncoding >>"
        res_obj = b"<< /Font << /TT1 3 0 R >> >>"
        c1 = zlib.compress(text_part)
        c2 = zlib.compress(staff_part)
        pdf_bytes = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [4 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n" + font_obj + b"\nendobj\n"
            b"4 0 obj\n<< /Type /Page /Parent 2 0 R /Resources " + res_obj + b" /Contents [5 0 R 6 0 R] >>\nendobj\n"
            b"5 0 obj\n<< /Length " + str(len(c1)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + c1 + b"\nendstream\nendobj\n"
            b"6 0 obj\n<< /Length " + str(len(c2)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + c2 + b"\nendstream\nendobj\n"
            b"%%EOF\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "scaled_simple_font.pdf"
            pdf_path.write_bytes(pdf_bytes)
            self.assertEqual(
                probe_pdf(pdf_path),
                ScoreInfo(tracks=1, tempo=168, tuning=(38, 45, 50, 55, 59, 64)),
            )

    def test_probe_supports_objstm_and_cover_header_merge(self):
        # 第 1 页无谱表但含页眉元信息，第 3 页才出现双轨谱表，且第 3 页对象位于 /ObjStm 压缩对象流中
        p1_stream = zlib.compress(
            b"BT /TT1 14 Tf 60 760 Td (Dropped C) Tj ET\n"
            b"BT /TT1 14 Tf 60 730 Td (152 BPM) Tj ET\n"
        )
        p2_stream = zlib.compress(b"")
        p3_stream = zlib.compress(_tab_staff_stream(640.0, gap=9.6) + b"\n" + _tab_staff_stream(540.0, gap=9.6))

        # 把 Page 3 (obj 10) 放进 ObjStm (obj 11)
        inner_obj = b"<< /Type /Page /Parent 2 0 R /Contents 12 0 R >>"
        header = b"10 0 "
        objstm_raw = zlib.compress(header + inner_obj)
        pdf_bytes = (
            b"%PDF-1.5\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R 5 0 R 10 0 R] /Count 3 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /TT1 4 0 R >> >> /Contents 6 0 R >>\nendobj\n"
            b"4 0 obj\n<< /Type /Font /Subtype /TrueType /Encoding /WinAnsiEncoding >>\nendobj\n"
            b"5 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 7 0 R >>\nendobj\n"
            b"6 0 obj\n<< /Length " + str(len(p1_stream)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + p1_stream + b"\nendstream\nendobj\n"
            b"7 0 obj\n<< /Length " + str(len(p2_stream)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + p2_stream + b"\nendstream\nendobj\n"
            b"11 0 obj\n<< /Type /ObjStm /N 1 /First " + str(len(header)).encode("ascii") + b" /Length " + str(len(objstm_raw)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + objstm_raw + b"\nendstream\nendobj\n"
            b"12 0 obj\n<< /Length " + str(len(p3_stream)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + p3_stream + b"\nendstream\nendobj\n"
            b"%%EOF\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "objstm_cover.pdf"
            pdf_path.write_bytes(pdf_bytes)
            self.assertEqual(
                probe_pdf(pdf_path),
                ScoreInfo(tracks=2, tempo=152, tuning=(36, 43, 48, 53, 57, 62)),
            )

    def _build_single_font_pdf(self, page_streams: list[bytes]) -> bytes:
        """构造含共享 /TT1 WinAnsiEncoding 字体的多页测试 PDF。"""
        objs: list[tuple[int, bytes]] = [
            (3, b"<< /Type /Font /Subtype /TrueType /Encoding /WinAnsiEncoding >>"),
        ]
        page_ids = []
        next_id = 4
        for stream_bytes in page_streams:
            page_id = next_id
            content_id = next_id + 1
            next_id += 2
            page_ids.append(page_id)
            objs.append(
                (
                    page_id,
                    f"<< /Type /Page /Parent 2 0 R /Resources << /Font << /TT1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii"),
                )
            )
            compressed = zlib.compress(stream_bytes)
            objs.append(
                (
                    content_id,
                    b"<< /Length "
                    + str(len(compressed)).encode("ascii")
                    + b" /Filter /FlateDecode >>\nstream\n"
                    + compressed
                    + b"\nendstream",
                )
            )
        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        all_objs = [
            (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
            (2, f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")),
            *objs,
        ]
        buf = bytearray(b"%PDF-1.4\n")
        for obj_id, body in all_objs:
            buf.extend(f"{obj_id} 0 obj\n".encode("ascii"))
            buf.extend(body)
            buf.extend(b"\nendobj\n")
        buf.extend(b"%%EOF\n")
        return bytes(buf)

    def test_probe_title_and_artist_centered_and_right_aligned_layouts(self):
        # 1) 居中曲名 + 居中作者 + 左对齐调弦/BPM/Intro（不能把 Intro 误判为作者）
        centered_stream = (
            _tab_staff_stream(600.0, x0=40.0, x1=540.0, gap=6.4)
            + b"\n"
            + b"BT /TT1 24 Tf 220 770 Td (Starlight Anthem) Tj ET\n"
            + b"BT /TT1 12 Tf 255 745 Td (The Neon Band) Tj ET\n"
            + b"BT /TT1 9 Tf 50 722 Td (Standard tuning) Tj ET\n"
            + b"BT /TT1 10 Tf 50 704 Td (Tempo = 142) Tj ET\n"
            + b"BT /TT1 10 Tf 55 684 Td (Intro) Tj ET\n"
        )
        # 2) 居中曲名 + 右对齐独立作者 + 次级署名行（应优先选中独立作者而非 Words & Music / Tabbed by）
        right_aligned_stream = (
            _tab_staff_stream(600.0, x0=40.0, x1=540.0, gap=6.4)
            + b"\n"
            + b"BT /TT1 20 Tf 230 780 Td (Midnight Riff) Tj ET\n"
            + b"BT /TT1 10 Tf 450 760 Td (Studio Collective) Tj ET\n"
            + b"BT /TT1 9 Tf 390 746 Td (Words & Music by Someone Else) Tj ET\n"
            + b"BT /TT1 8 Tf 440 734 Td (Tabbed by DemoUser) Tj ET\n"
        )
        # 3) 无独立作者时由 Words & Music by 提取兜底，同时忽略 Tabbed by
        credit_fallback_stream = (
            _tab_staff_stream(600.0, x0=40.0, x1=540.0, gap=6.4)
            + b"\n"
            + b"BT /TT1 22 Tf 225 780 Td (Acoustic Sketch) Tj ET\n"
            + b"BT /TT1 9 Tf 440 760 Td (Tabbed by TabberA) Tj ET\n"
            + b"BT /TT1 9 Tf 380 746 Td (Words & Music by Sample Composer) Tj ET\n"
        )
        # 4) 第 1 页无谱表封面页含大标题与作者，第 2 页才出现谱表（跨页合并）
        cover_p1 = (
            b"BT /TT1 28 Tf 210 720 Td (Cover Overture) Tj ET\n"
            + b"BT /TT1 14 Tf 245 690 Td (Guest Artist) Tj ET\n"
            + b"BT /TT1 11 Tf 60 650 Td (Drop D) Tj ET\n"
        )
        cover_p2 = (
            _tab_staff_stream(620.0, x0=40.0, x1=540.0, gap=6.4)
            + b"\nBT /TT1 10 Tf 60 695 Td (135 BPM) Tj ET\n"
        )

        with tempfile.TemporaryDirectory() as directory:
            p1 = Path(directory) / "centered.pdf"
            p1.write_bytes(self._build_single_font_pdf([centered_stream]))
            self.assertEqual(
                probe_pdf(p1),
                ScoreInfo(
                    tracks=1,
                    tempo=142,
                    tuning=(40, 45, 50, 55, 59, 64),
                    title="Starlight Anthem",
                    artist="The Neon Band",
                ),
            )

            p2 = Path(directory) / "right_aligned.pdf"
            p2.write_bytes(self._build_single_font_pdf([right_aligned_stream]))
            self.assertEqual(
                probe_pdf(p2),
                ScoreInfo(
                    tracks=1,
                    tempo=None,
                    tuning=None,
                    title="Midnight Riff",
                    artist="Studio Collective",
                ),
            )

            p3 = Path(directory) / "credit_fallback.pdf"
            p3.write_bytes(self._build_single_font_pdf([credit_fallback_stream]))
            self.assertEqual(
                probe_pdf(p3),
                ScoreInfo(
                    tracks=1,
                    tempo=None,
                    tuning=None,
                    title="Acoustic Sketch",
                    artist="Sample Composer",
                ),
            )

            p4 = Path(directory) / "cover_merge.pdf"
            p4.write_bytes(self._build_single_font_pdf([cover_p1, cover_p2]))
            self.assertEqual(
                probe_pdf(p4),
                ScoreInfo(
                    tracks=1,
                    tempo=135,
                    tuning=(38, 45, 50, 55, 59, 64),
                    title="Cover Overture",
                    artist="Guest Artist",
                ),
            )

            # 5) 页眉存在和弦总表行（Bsus2 B/F# B 等）但无作者名时，不得误将和弦行识别为作者
            chord_header_stream = (
                _tab_staff_stream(600.0, x0=40.0, x1=540.0, gap=6.4)
                + b"\n"
                + b"BT /TT1 22 Tf 220 780 Td (Chord Study) Tj ET\n"
                + b"BT /TT1 10 Tf 120 752 Td (Bsus2 B/F# B E/A F#7) Tj ET\n"
                + b"BT /TT1 10 Tf 120 734 Td (F#sus4) Tj ET\n"
            )
            p5 = Path(directory) / "chord_header.pdf"
            p5.write_bytes(self._build_single_font_pdf([chord_header_stream]))
            self.assertEqual(
                probe_pdf(p5),
                ScoreInfo(
                    tracks=1,
                    tempo=None,
                    tuning=None,
                    title="Chord Study",
                    artist=None,
                    time_signature=None,
                ),
            )

            # 6) 3 轨吉他六线谱自动探测 tracks=3
            three_track_stream = (
                _tab_staff_stream(660.0, x0=40.0, x1=540.0, gap=6.4)
                + b"\n"
                + _tab_staff_stream(600.0, x0=40.0, x1=540.0, gap=6.4)
                + b"\n"
                + _tab_staff_stream(540.0, x0=40.0, x1=540.0, gap=6.4)
                + b"\n40.0 540.0 m 40.0 692.0 l S\n540.0 540.0 m 540.0 692.0 l S\n"
            )
            p6 = Path(directory) / "three_tracks.pdf"
            p6.write_bytes(self._build_single_font_pdf([three_track_stream]))
            self.assertEqual(probe_pdf(p6).tracks, 3)

    def test_multi_string_tunings_per_track_probe_and_japanese_credits(self):
        # 1) 4/5/7/8 弦调弦音名与文本解析
        self.assertEqual(note_names_to_midi(["E", "A", "D", "G"]), (28, 33, 38, 43))
        self.assertEqual(note_names_to_midi(["B", "E", "A", "D", "G"]), (23, 28, 33, 38, 43))
        self.assertEqual(note_names_to_midi(["B", "E", "A", "D", "G", "B", "E"]), (35, 40, 45, 50, 55, 59, 64))
        self.assertEqual(note_names_to_midi(["F#", "B", "E", "A", "D", "G", "B", "E"]), (30, 35, 40, 45, 50, 55, 59, 64))
        self.assertEqual(parse_tuning_from_text("1=G 2=D 3=A 4=E"), (28, 33, 38, 43))
        self.assertEqual(parse_tuning_from_text("Drop D", string_count=4), (26, 33, 38, 43))

        # 2) 双轨异调 (上轨 6 弦 Drop D + 下轨 4 弦标准 E 贝斯) + 日文制作词行过滤
        cmds = [
            "60.0 540.0 m 60.0 692.0 l S",
            "540.0 540.0 m 540.0 692.0 l S",
        ]
        for idx, ch in enumerate(("D", "A", "D", "G", "B", "E")):
            y = 660.0 + idx * 6.4
            cmds.append(f"60.0 {y:.1f} m 540.0 {y:.1f} l S")
            cmds.append(f"BT /TT1 7 Tf 48.0 {y - 2.0:.1f} Td ({ch}) Tj ET")
        for idx, ch in enumerate(("E", "A", "D", "G")):
            y = 540.0 + idx * 8.0
            cmds.append(f"60.0 {y:.1f} m 540.0 {y:.1f} l S")
            cmds.append(f"BT /TT1 7 Tf 48.0 {y - 2.0:.1f} Td ({ch}) Tj ET")
        cmds.append("BT /TT1 8 Tf 150.0 538.0 Td (5) Tj ET")
        cmds.append("BT /TT1 22 Tf 220.0 770.0 Td (Mixed Band Score) Tj ET")
        # 日文制作署名行（含 UTF-16BE ToUnicode 测试跳过：用 ASCII 测非作者过滤则由 _is_non_title_metadata / _CREDIT_LINE_RE 直接测）
        mixed_stream = "\n".join(cmds).encode("ascii")

        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "mixed_band.pdf"
            pdf_path.write_bytes(self._build_single_font_pdf([mixed_stream]))
            info = probe_pdf(pdf_path)
            self.assertEqual(info.tracks, 2)
            self.assertEqual(info.title, "Mixed Band Score")
            self.assertEqual(info.tuning, (38, 45, 50, 55, 59, 64))
            self.assertEqual(info.track_tunings, ((38, 45, 50, 55, 59, 64), (28, 33, 38, 43)))
            self.assertEqual(info.track_string_counts, (6, 4))

        # 3) 日文制作行（作詞/作曲/編曲）不得误判为作者
        from pdf2gp.probe import _extract_title_and_artist
        jp_glyphs = [
            {"ch": c, "x": 220.0 + i * 12.0, "y": 760.0, "size": 22.0}
            for i, c in enumerate("Sample Song")
        ] + [
            {"ch": c, "x": 380.0 + i * 7.0, "y": 730.0, "size": 10.0}
            for i, c in enumerate("作詞・作曲: Tarou")
        ]
        title, artist = _extract_title_and_artist(jp_glyphs, None)
        self.assertEqual((title, artist), ("Sample Song", None))

    def test_probe_outlined_tempo_without_fonts(self):
        # 构造无 /Font 的全矢量转曲单页 PDF，包含 6 线 TAB 与 ♩ = 128 轮廓速度
        cmds = [_tab_staff_stream(600.0, x0=40.0, x1=520.0, gap=6.4).decode("ascii")]
        def fill_poly(pts):
            s = f"{pts[0][0]:.2f} {pts[0][1]:.2f} m " + " ".join(f"{x:.2f} {y:.2f} l" for x, y in pts[1:]) + " f"
            cmds.append(s)
        # 音符轮廓 + '=' 双横条 + 数字 '1' '2' '8'
        fill_poly([(65.0, 680.0), (68.5, 680.0), (68.5, 690.0), (65.0, 690.0)])
        fill_poly([(73.0, 684.5), (78.5, 684.5), (78.5, 685.1), (73.0, 685.1)])
        fill_poly([(73.0, 682.8), (78.5, 682.8), (78.5, 683.4), (73.0, 683.4)])
        # '1'
        fill_poly([(83.6, 688.0), (85.3, 688.0), (85.3, 681.2), (83.6, 681.2),
                   (83.6, 686.2), (82.1, 685.4), (81.8, 686.3)])
        # '2'
        fill_poly([(87.0, 686.2), (87.3, 687.5), (88.0, 688.0), (90.0, 688.0), (90.8, 687.2),
                   (90.9, 685.8), (90.1, 684.6), (88.1, 682.3), (90.9, 682.3), (90.9, 681.2),
                   (86.7, 681.2), (86.7, 682.3), (88.9, 684.6), (89.7, 685.8), (89.6, 686.8),
                   (88.0, 686.8), (87.8, 686.0)])
        # '8' (外框 + 上下双孔)
        fill_poly([(92.6, 681.2), (95.4, 681.2), (96.1, 682.7), (95.5, 684.5), (96.0, 686.2),
                   (95.3, 688.0), (92.7, 688.0), (92.0, 686.2), (92.5, 684.5), (91.9, 682.7)])
        fill_poly([(92.9, 685.0), (95.1, 685.0), (95.1, 687.0), (92.9, 687.0)])
        fill_poly([(92.8, 682.2), (95.2, 682.2), (95.2, 684.0), (92.8, 684.0)])

        stream = "\n".join(cmds).encode("ascii")
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "outlined_tempo.pdf"
            pdf_path.write_bytes(self._build_single_font_pdf([stream]))
            info = probe_pdf(pdf_path)
            self.assertEqual(info.tracks, 1)
            self.assertEqual(info.tempo, 128)
