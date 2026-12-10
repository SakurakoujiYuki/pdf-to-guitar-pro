"""拍号、速度（BPM）、Swing（TripletFeel）、调号与矢量轮廓品位 OCR 单元测试。"""
import unittest
from xml.etree import ElementTree as ET

from pdf2gp.gpif import Builder
from pdf2gp.notation import (
    TAB_CLEF,
    annotate_top_staff,
    outlined_tab_line_glyphs,
    outlined_tempos_in_band,
    outlined_triplet_feels_in_band,
    printed_system,
    read_glyph_system,
    staff_key_signatures,
    staff_tempos,
    staff_time_signatures,
    staff_triplet_feels,
)
from pdf2gp.rebuild import collect_tab, line_glyphs


def glyph(ch, x, y):
    return {"ch": ch, "x": x, "y": y, "size": 7}


def outlined_digit(digit, x, y_base, space, color=(0, 0, 0)):
    """构造无硬编码顶点数指纹的多边形轮廓数字（用于轮廓拍号测试）。"""
    w, h = 1.0 * space, 1.35 * space

    def scale(pts):
        return ([(x + px * w, y_base + py * h) for px, py in pts], color)

    if digit == 2:
        return [scale([
            (0.08, 0.72), (0.08, 0.88), (0.25, 0.98), (0.75, 0.98), (0.92, 0.85),
            (0.92, 0.65), (0.50, 0.35), (0.28, 0.22), (0.92, 0.22), (0.92, 0.06),
            (0.06, 0.06), (0.06, 0.22), (0.36, 0.44), (0.68, 0.68), (0.68, 0.82),
            (0.32, 0.82), (0.32, 0.72),
        ])]
    if digit == 4:
        outer = [
            (0.60, 0.98), (0.84, 0.98), (0.84, 0.36), (0.98, 0.36),
            (0.98, 0.20), (0.84, 0.20), (0.84, 0.02), (0.60, 0.02),
            (0.60, 0.20), (0.04, 0.20), (0.04, 0.36),
        ]
        hole = [(0.28, 0.36), (0.60, 0.36), (0.60, 0.72)]
        return [scale(outer), scale(hole)]
    if digit == 7:
        return [scale([
            (0.06, 0.98), (0.94, 0.98), (0.94, 0.82),
            (0.46, 0.02), (0.24, 0.02), (0.68, 0.82), (0.06, 0.82),
        ])]
    raise ValueError(digit)


class NotationMarkersTest(unittest.TestCase):
    def test_meter_changes_and_persists_across_empty_bars(self):
        space = 6.0
        tab = {"ys": list(range(100, 131, 6)), "x0": 10, "x1": 310, "notes": []}
        fills = (
            outlined_digit(2, 12, 100 + 2.5 * space, space)
            + outlined_digit(4, 12, 100 + 1.15 * space, space)
            + outlined_digit(4, 212, 100 + 2.5 * space, space)
            + outlined_digit(4, 212, 100 + 1.15 * space, space)
        )
        page = {"segs": [], "fills": fills}
        bars = printed_system(page, tab, [10, 110, 210, 310], (4, 4), {})
        self.assertEqual(bars, [((n, 4), [{"dur": float(n), "notes": []}]) for n in (2, 2, 4)])

    def test_smufl_time_signatures_mid_bar_changes_and_gpif_serialization(self):
        space = 6.0
        ys = [100.0 + i * space for i in range(6)]
        tab = {"ys": ys, "x0": 10.0, "x1": 610.0, "notes": []}
        # 依次放置 3/4, 6/8, 12/8, 5/4, 7/8, Common(4/4), Cut(2/2) 与各小节全休止符 \ue4e3
        glyphs = [
            glyph(TAB_CLEF, 15.0, ys[2]),
            # Bar 1: 3/4
            glyph("\ue083", 30.0, ys[3]), glyph("\ue084", 30.0, ys[1]), glyph("\ue4e3", 55.0, ys[3]),
            # Bar 2: 6/8
            glyph("\ue086", 115.0, ys[3]), glyph("\ue088", 115.0, ys[1]), glyph("\ue4e3", 145.0, ys[3]),
            # Bar 3: 12/8
            glyph("\ue081", 212.0, ys[3]), glyph("\ue082", 218.0, ys[3]),
            glyph("\ue088", 215.0, ys[1]), glyph("\ue4e3", 245.0, ys[3]),
            # Bar 4: 5/4
            glyph("\ue085", 315.0, ys[3]), glyph("\ue084", 315.0, ys[1]), glyph("\ue4e3", 345.0, ys[3]),
            # Bar 5: 7/8
            glyph("\ue087", 415.0, ys[3]), glyph("\ue088", 415.0, ys[1]), glyph("\ue4e3", 445.0, ys[3]),
            # Bar 6: Cut time (2/2)
            glyph("\ue08b", 515.0, ys[2]), glyph("\ue4e3", 545.0, ys[3]),
        ]
        page = {"glyphs": glyphs, "segs": [], "fills": [], "beziers": []}
        sigs = staff_time_signatures(page, tab, space)
        self.assertEqual([m for _, m in sigs], [(3, 4), (6, 8), (12, 8), (5, 4), (7, 8), (2, 2)])

        edges = [10.0, 110.0, 210.0, 310.0, 410.0, 510.0, 610.0]
        meters = [m for _, m in sigs]
        bars = read_glyph_system(page, tab, edges, {}, meters=meters)
        self.assertEqual(
            [[b["dur"] for b in bar] for bar in bars],
            [[3.0], [3.0], [3.0, 3.0], [4.0, 1.0], [3.0, 0.5], [4.0]],
        )
        measures = [{"beats": beats, "meter": m} for beats, m in zip(bars, meters)]
        parts = Builder([{"measures": measures, "tuning": [40, 45, 50, 55, 59, 64]}]).build()
        mbs = ET.fromstring("<MasterBars>" + parts["masterbars"] + "</MasterBars>")
        self.assertEqual(
            [mb.findtext("Time") for mb in mbs.findall("MasterBar")],
            ["3/4", "6/8", "12/8", "5/4", "7/8", "2/2"],
        )

    def test_large_text_time_signature_does_not_leak_into_frets(self):
        space = 8.0
        ys = [100.0 + i * space for i in range(6)]
        tab = {"ys": ys, "x0": 20.0, "x1": 220.0}
        # 大字号 6/8 拍号 + 正常品位 "12"
        glyphs = [
            {"ch": "6", "x": 36.0, "y": ys[0] + 2.6 * space, "size": 1.8 * space},
            {"ch": "8", "x": 36.0, "y": ys[0] + 1.1 * space, "size": 1.8 * space},
            {"ch": "1", "x": 80.0, "y": ys[2] - 0.1 * space, "size": 1.1 * space},
            {"ch": "2", "x": 85.0, "y": ys[2] - 0.1 * space, "size": 1.1 * space},
        ]
        page = {"glyphs": glyphs, "fills": []}
        self.assertEqual(staff_time_signatures(page, tab, space), [(36.0, (6, 8))])
        # line_glyphs 应过滤掉大字号拍号数字，只保留品位数字
        filtered = line_glyphs(page, ys[2], space=space)
        self.assertEqual([g["ch"] for g in filtered], ["1", "2"])

    def test_outlined_time_signatures_6_8_9_8_12_8_and_3_4(self):
        space = 10.0
        ys = [100.0 + i * space for i in range(6)]
        tab = {"ys": ys, "x0": 20.0, "x1": 420.0}
        black = (0, 0, 0)

        def rect(x, y, w, h):
            return ([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], black)

        # 构造带典型拓扑孔洞的 6/8、9/8、12/8 与窄型 1 + 经典轮廓 3/4
        def digit_6(x, y_base):
            return [rect(x, y_base, 1.0 * space, 1.35 * space),
                    rect(x + 0.3 * space, y_base + 0.15 * space, 0.4 * space, 0.45 * space)]

        def digit_8(x, y_base):
            return [rect(x, y_base, 1.0 * space, 1.35 * space),
                    rect(x + 0.25 * space, y_base + 0.15 * space, 0.5 * space, 0.4 * space),
                    rect(x + 0.25 * space, y_base + 0.8 * space, 0.5 * space, 0.4 * space)]

        def digit_9(x, y_base):
            return [rect(x, y_base, 1.0 * space, 1.35 * space),
                    rect(x + 0.3 * space, y_base + 0.8 * space, 0.4 * space, 0.42 * space)]

        def digit_1(x, y_base):
            return [rect(x, y_base, 0.4 * space, 1.35 * space)]

        def digit_3(x, y_base):
            # 经典的右侧连续双半圆“3”多边形
            w, h = 1.0 * space, 1.35 * space
            pts = [
                (0.1, 0.98), (0.85, 0.98), (0.98, 0.82), (0.98, 0.62), (0.72, 0.52),
                (0.98, 0.40), (0.98, 0.15), (0.85, 0.02), (0.1, 0.02), (0.1, 0.18),
                (0.70, 0.18), (0.70, 0.42), (0.35, 0.42), (0.35, 0.58), (0.70, 0.58),
                (0.70, 0.82), (0.1, 0.82), (0.1, 0.98),
            ]
            return [([(x + px * w, y_base + py * h) for px, py in pts], black)]

        def digit_4_poly(x, y_base):
            return outlined_digit(4, x, y_base, space, black)

        fills = []
        # 6/8 at x=40
        fills.extend(digit_6(40.0, ys[0] + 2.5 * space) + digit_8(40.0, ys[0] + 1.15 * space))
        # 9/8 at x=140
        fills.extend(digit_9(140.0, ys[0] + 2.5 * space) + digit_8(140.0, ys[0] + 1.15 * space))
        # 12/8 at x=240 (1 与 2 相邻聚成两位数分子，均使用真实轮廓多边形)
        fills.extend(digit_1(240.0, ys[0] + 2.5 * space))
        fills.extend(outlined_digit(2, 245.5, ys[0] + 2.5 * space, space, black))
        fills.extend(digit_8(243.0, ys[0] + 1.15 * space))
        # 3/4 at x=340
        fills.extend(digit_3(340.0, ys[0] + 2.5 * space) + digit_4_poly(340.0, ys[0] + 1.15 * space))

        sigs = staff_time_signatures({"glyphs": [], "fills": fills}, tab, space)
        self.assertEqual([m for _, m in sigs], [(6, 8), (9, 8), (12, 8), (3, 4)])

    def test_staff_tempos_smufl_outlined_and_leading_word_anchor(self):
        space = 10.0
        ys = [100.0 + i * space for i in range(6)]
        high = ys[-1]
        tab = {"ys": ys, "x0": 40.0, "x1": 440.0}
        edges = [40.0, 160.0, 300.0, 440.0]
        black = (0, 0, 0)

        # 1) 带前导词 "Moderate = 195"，其中 '=' 在 x=190 已落入第 2 小节，但词首在 Bar 1 (x=105)
        mod_chars = [
            {"ch": ch, "x": 105.0 + idx * 8.0, "y": high + 2.5 * space, "size": 15.0}
            for idx, ch in enumerate("Moderate")
        ]
        mod_eq = [
            {"ch": "=", "x": 190.0, "y": high + 2.5 * space, "size": 15.0},
            {"ch": "1", "x": 202.0, "y": high + 2.5 * space, "size": 15.0},
            {"ch": "9", "x": 210.0, "y": high + 2.5 * space, "size": 15.0},
            {"ch": "5", "x": 218.0, "y": high + 2.5 * space, "size": 15.0},
        ]
        # 2) Bar 3 出现轮廓音符 + 附点 + "= 120" -> (120, 3)
        note_fill = ([(325.0, high + 1.2 * space), (331.0, high + 1.2 * space),
                      (331.0, high + 2.7 * space), (325.0, high + 2.7 * space)], black)
        dot_fill = ([(333.0, high + 1.25 * space), (335.5, high + 1.25 * space),
                     (335.5, high + 1.5 * space), (333.0, high + 1.5 * space)], black)
        eq_120 = [
            {"ch": "=", "x": 340.0, "y": high + 1.3 * space, "size": 15.0},
            {"ch": "1", "x": 352.0, "y": high + 1.3 * space, "size": 15.0},
            {"ch": "2", "x": 360.0, "y": high + 1.3 * space, "size": 15.0},
            {"ch": "0", "x": 368.0, "y": high + 1.3 * space, "size": 15.0},
        ]
        # 3) Bar 2 出现调弦干扰 "6 = D"（不应被识别为速度）
        tuning_eq = [
            {"ch": "6", "x": 200.0, "y": high + 4.8 * space, "size": 12.0},
            {"ch": "=", "x": 210.0, "y": high + 4.8 * space, "size": 12.0},
            {"ch": "D", "x": 220.0, "y": high + 4.8 * space, "size": 12.0},
        ]
        page = {
            "glyphs": mod_chars + mod_eq + eq_120 + tuning_eq,
            "fills": [note_fill, dot_fill],
        }
        self.assertEqual(staff_tempos(page, tab, edges, space), {0: (195, 2), 2: (120, 3)})

        # SMuFL 附点四分与八分速度
        smufl_page = {
            "glyphs": [
                {"ch": "\ue1d5", "x": 50.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "\ue1e7", "x": 58.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "=", "x": 68.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "8", "x": 78.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "4", "x": 86.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "\ue1d7", "x": 180.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "=", "x": 192.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "1", "x": 202.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "6", "x": 210.0, "y": high + 2.0 * space, "size": 14.0},
                {"ch": "0", "x": 218.0, "y": high + 2.0 * space, "size": 14.0},
            ],
            "fills": [],
        }
        self.assertEqual(staff_tempos(smufl_page, tab, edges, space), {0: (84, 3), 1: (160, 1)})

    def test_annotate_top_staff_with_std_staff_and_trailing_space(self):
        sp = 6.0
        ys = [100.0 + i * sp for i in range(6)]
        std = {"ys": [160.0 + i * 4.5 for i in range(5)], "x0": 10.0, "x1": 110.0}
        tab = {"ys": ys, "x0": 10.0, "x1": 110.0}
        # 排练框 'B ' 与和弦 'Am' 均位于五线谱 std["ys"][-1] 之上
        top_std = std["ys"][-1]
        page = {
            "glyphs": [
                glyph("B", 22.0, top_std + 2.2 * sp),
                glyph(" ", 26.0, top_std + 2.2 * sp),
                dict(glyph("A", 52.0, top_std + 1.5 * sp), size=7.5),
                dict(glyph("m", 57.0, top_std + 1.5 * sp), size=7.5),
            ],
            "rects": [(20.0, top_std + 1.8 * sp, 10.0, 1.4 * sp, (0, 0, 0))],
        }
        measure = {"x0": 10.0, "x1": 110.0, "beats": [{"x": 55.0, "dur": 4.0, "notes": []}]}
        annotate_top_staff(page, tab, [measure], std_staff=std)
        self.assertEqual(measure.get("section"), "B")
        self.assertEqual(measure["beats"][0].get("chord_text"), "Am")

    def test_outlined_x32_time_signatures_and_no_vertex_count_fingerprint(self):
        space = 10.0
        ys = [100.0 + i * space for i in range(6)]
        tab = {"ys": ys, "x0": 20.0, "x1": 320.0}
        black = (0, 0, 0)

        def digit_3(x, y_base):
            w, h = 1.0 * space, 1.35 * space
            pts = [
                (0.1, 0.98), (0.85, 0.98), (0.98, 0.82), (0.98, 0.62), (0.72, 0.52),
                (0.98, 0.40), (0.98, 0.15), (0.85, 0.02), (0.1, 0.02), (0.1, 0.18),
                (0.70, 0.18), (0.70, 0.42), (0.35, 0.42), (0.35, 0.58), (0.70, 0.58),
                (0.70, 0.82), (0.1, 0.82), (0.1, 0.98),
            ]
            return [([(x + px * w, y_base + py * h) for px, py in pts], black)]

        def digit_6(x, y_base):
            def rect(rx, ry, rw, rh):
                return ([(rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh), (rx, ry)], black)
            return [
                rect(x, y_base, 1.0 * space, 1.35 * space),
                rect(x + 0.3 * space, y_base + 0.15 * space, 0.4 * space, 0.45 * space),
            ]

        def digit_1(x, y_base):
            return [([(x, y_base), (x + 0.4 * space, y_base), (x + 0.4 * space, y_base + 1.35 * space), (x, y_base + 1.35 * space)], black)]

        # 7/32 at x=40, 3/16 at x=160
        fills = (
            outlined_digit(7, 45.0, ys[0] + 2.5 * space, space, black)
            + digit_3(38.0, ys[0] + 1.15 * space)
            + outlined_digit(2, 50.0, ys[0] + 1.15 * space, space, black)
            + digit_3(165.0, ys[0] + 2.5 * space)
            + digit_1(158.0, ys[0] + 1.15 * space)
            + digit_6(164.0, ys[0] + 1.15 * space)
        )
        sigs = staff_time_signatures({"glyphs": [], "fills": fills}, tab, space)
        self.assertEqual([m for _, m in sigs], [(7, 32), (3, 16)])

        # 退化零面积 32/33 顶点线段不再依靠顶点数指纹误判为 2/4
        degen = [
            ([(240.0, ys[0] + 2.5 * space)] * 31 + [(249.0, ys[0] + 3.85 * space)], black),
            ([(240.0, ys[0] + 1.15 * space)] * 32 + [(249.0, ys[0] + 2.5 * space)], black),
        ]
        self.assertEqual(staff_time_signatures({"glyphs": [], "fills": degen}, tab, space), [])

    def test_staff_key_signatures_smufl_outlined_modulation_and_accidental_guard(self):
        s_sp = 6.4
        space = 9.6
        black = (0, 0, 0)
        std_ys = [200.0 + i * s_sp for i in range(5)]
        std_staff = {"ys": std_ys, "x0": 40.0, "x1": 600.0, "space": s_sp}

        def rect(x, y, w, h):
            return ([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], black)

        def vec_sharp(x, y):
            return [
                rect(x, y, 1.0 * s_sp, 2.75 * s_sp),
                rect(x + 0.31 * s_sp, y + 1.05 * s_sp, 0.38 * s_sp, 0.66 * s_sp),
            ]

        def vec_flat(x, y):
            return [
                rect(x, y, 0.9 * s_sp, 2.46 * s_sp),
                rect(x + 0.2 * s_sp, y + 0.32 * s_sp, 0.45 * s_sp, 0.78 * s_sp),
            ]

        def vec_natural(x, y):
            return [
                rect(x, y, 0.67 * s_sp, 2.70 * s_sp),
                rect(x + 0.15 * s_sp, y + 1.05 * s_sp, 0.36 * s_sp, 0.60 * s_sp),
            ]

        # 1) 矢量轮廓：Bar 1 高音谱号 + 2 个升号 (D 大调 +2)；Bar 2 首音前 1 个临时降号（不得误判为转调）；
        #    Bar 3 双线后 2 个还原号 + 3 个降号 (Eb 大调 -3)
        fills = [
            rect(44.0, std_ys[0] - 1.6 * s_sp, 2.6 * s_sp, 7.0 * s_sp),  # 谱号
            *vec_sharp(68.0, std_ys[0] + 2.6 * s_sp),
            *vec_sharp(74.5, std_ys[0] + 1.1 * s_sp),
            rect(110.0, std_ys[2], 1.15 * s_sp, 0.95 * s_sp),  # Bar 1 首音符
            # Bar 2 [200, 380]: x=205 紧贴 x=212 首音符的 1 个临时降号 (gap = 212 - (205+5.76) = 1.24 < 1.15*s_sp)
            *vec_flat(205.0, std_ys[0] + 1.3 * s_sp),
            rect(212.0, std_ys[2], 1.15 * s_sp, 0.95 * s_sp),
            # Bar 3 [380, 600]: x=386 还原 + 3 个降号 -> -3，后面留足间距接 x=440 首音符
            *vec_natural(386.0, std_ys[0] + 2.6 * s_sp),
            *vec_natural(392.5, std_ys[0] + 1.1 * s_sp),
            *vec_flat(399.0, std_ys[0] + 1.3 * s_sp),
            *vec_flat(405.5, std_ys[0] + 2.8 * s_sp),
            *vec_flat(412.0, std_ys[0] + 0.8 * s_sp),
            rect(440.0, std_ys[2], 1.15 * s_sp, 0.95 * s_sp),
        ]
        page_vec = {"fills": fills, "glyphs": [], "segs": []}
        res_vec = staff_key_signatures(page_vec, std_staff, [40.0, 200.0, 380.0, 600.0], space, sig_events=[(98.0, (4, 4))])
        self.assertEqual(res_vec, {0: 2, 1: 2, 2: -3})

        # 2) SMuFL 字形：高音谱号 \ue050 + 4 个降号 \ue260 -> -4
        glyphs_smufl = [
            {"ch": "\ue050", "x": 45.0, "y": std_ys[1], "size": 16.0},
            {"ch": "\ue260", "x": 65.0, "y": std_ys[2], "size": 14.0},
            {"ch": "\ue260", "x": 72.0, "y": std_ys[3], "size": 14.0},
            {"ch": "\ue260", "x": 79.0, "y": std_ys[1], "size": 14.0},
            {"ch": "\ue260", "x": 86.0, "y": std_ys[2] + 0.5 * s_sp, "size": 14.0},
            {"ch": "\ue0a4", "x": 120.0, "y": std_ys[2], "size": 14.0},
        ]
        res_smufl = staff_key_signatures({"fills": [], "glyphs": glyphs_smufl, "segs": []}, std_staff, [40.0, 300.0], space)
        self.assertEqual(res_smufl, {0: -4})

    def test_outlined_tab_frets_double_digits_parens_dead_harmonic_and_arpeggio_guard(self):
        space = 6.4
        tab_ys = [200.0 + i * space for i in range(6)]
        tab = {"ys": tab_ys, "x0": 30.0, "x1": 520.0}

        def rect_poly(x0, y0, x1, y1):
            return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

        def make_outlined_digit_polys(digit, x, y_center):
            w, h = 0.52 * space, 0.80 * space
            y0 = y_center - h / 2.0
            def sc(pts):
                return ([(x + px * w, y0 + py * h) for px, py in pts], (0, 0, 0))
            if digit == 0:
                return [
                    sc([(0.15, 0.0), (0.85, 0.0), (1.0, 0.25), (1.0, 0.75), (0.85, 1.0), (0.15, 1.0), (0.0, 0.75), (0.0, 0.25)]),
                    sc([(0.30, 0.16), (0.70, 0.16), (0.78, 0.30), (0.78, 0.70), (0.70, 0.84), (0.30, 0.84), (0.22, 0.70), (0.22, 0.30)]),
                ]
            if digit == 1:
                w1 = 0.28 * space
                return [(
                    [(x + px * w1, y0 + py * h) for px, py in [
                        (0.65, 1.0), (1.0, 1.0), (1.0, 0.0), (0.65, 0.0),
                        (0.65, 0.72), (0.15, 0.62), (0.0, 0.74),
                    ]],
                    (0, 0, 0),
                )]
            if digit == 2:
                return [sc([
                    (0.10, 0.74), (0.15, 0.92), (0.32, 1.0), (0.72, 1.0), (0.92, 0.88),
                    (0.95, 0.66), (0.78, 0.48), (0.32, 0.16), (0.98, 0.16), (0.98, 0.0),
                    (0.04, 0.0), (0.04, 0.16), (0.52, 0.50), (0.70, 0.68), (0.68, 0.82),
                    (0.32, 0.82), (0.28, 0.72),
                ])]
            if digit == 3:
                return [sc([
                    (0.10, 0.82), (0.28, 0.98), (0.75, 0.98), (0.92, 0.82), (0.92, 0.62),
                    (0.75, 0.52), (0.94, 0.40), (0.94, 0.16), (0.75, 0.0), (0.26, 0.0),
                    (0.08, 0.16), (0.26, 0.24), (0.36, 0.14), (0.66, 0.14), (0.72, 0.28),
                    (0.70, 0.42), (0.45, 0.44), (0.45, 0.58), (0.68, 0.60), (0.70, 0.76),
                    (0.62, 0.85), (0.34, 0.85), (0.24, 0.76),
                ])]
            if digit == 4:
                return [
                    sc([(0.62, 1.0), (0.86, 1.0), (0.86, 0.36), (0.98, 0.36), (0.98, 0.20),
                        (0.86, 0.20), (0.86, 0.0), (0.62, 0.0), (0.62, 0.20), (0.04, 0.20), (0.04, 0.36)]),
                    sc([(0.28, 0.36), (0.62, 0.36), (0.62, 0.74)]),
                ]
            if digit == 5:
                return [sc([
                    (0.10, 1.0), (0.92, 1.0), (0.92, 0.84), (0.30, 0.84), (0.28, 0.62),
                    (0.70, 0.64), (0.94, 0.48), (0.94, 0.18), (0.74, 0.0), (0.24, 0.0),
                    (0.08, 0.16), (0.26, 0.24), (0.36, 0.14), (0.66, 0.14), (0.72, 0.32),
                    (0.66, 0.48), (0.10, 0.46),
                ])]
            if digit == 6:
                return [
                    sc([(0.25, 0.0), (0.75, 0.0), (0.94, 0.18), (0.94, 0.44), (0.72, 0.60),
                        (0.28, 0.60), (0.30, 0.82), (0.74, 0.84), (0.84, 0.96), (0.34, 1.0),
                        (0.10, 0.82), (0.08, 0.22)]),
                    sc([(0.28, 0.16), (0.70, 0.16), (0.72, 0.44), (0.28, 0.44)]),
                ]
            if digit == 7:
                return [sc([
                    (0.06, 1.0), (0.96, 1.0), (0.96, 0.84), (0.44, 0.0), (0.20, 0.0), (0.70, 0.84), (0.06, 0.84),
                ])]
            if digit == 8:
                return [
                    sc([(0.20, 0.0), (0.80, 0.0), (0.96, 0.22), (0.84, 0.48), (0.94, 0.74),
                        (0.78, 1.0), (0.22, 1.0), (0.06, 0.74), (0.16, 0.48), (0.04, 0.22)]),
                    sc([(0.26, 0.56), (0.74, 0.56), (0.74, 0.86), (0.26, 0.86)]),
                    sc([(0.24, 0.14), (0.76, 0.14), (0.76, 0.42), (0.24, 0.42)]),
                ]
            if digit == 9:
                return [
                    sc([(0.16, 0.06), (0.68, 0.0), (0.92, 0.20), (0.94, 0.80), (0.74, 1.0),
                        (0.26, 1.0), (0.06, 0.82), (0.06, 0.54), (0.28, 0.38), (0.70, 0.40),
                        (0.68, 0.18), (0.28, 0.16)]),
                    sc([(0.26, 0.54), (0.72, 0.54), (0.72, 0.84), (0.26, 0.84)]),
                ]
            raise ValueError(digit)

        def make_paren(ch, x, y_center):
            w, h = 0.25 * space, 1.03 * space
            y0 = y_center - h / 2.0
            if ch == "(":
                pts = [(0.75, 1.0), (1.0, 1.0), (0.45, 0.65), (0.45, 0.35), (1.0, 0.0), (0.75, 0.0), (0.0, 0.35), (0.0, 0.65)]
            else:
                pts = [(0.0, 1.0), (0.25, 1.0), (1.0, 0.65), (1.0, 0.35), (0.25, 0.0), (0.0, 0.0), (0.55, 0.35), (0.55, 0.65)]
            return ([(x + px * w, y0 + py * h) for px, py in pts], (0, 0, 0))

        def make_cross(x, y_center):
            w, h = 0.52 * space, 0.80 * space
            y0 = y_center - h / 2.0
            pts = [
                (0.0, 0.12), (0.34, 0.50), (0.0, 0.88), (0.14, 1.0),
                (0.50, 0.64), (0.86, 1.0), (1.0, 0.88), (0.66, 0.50),
                (1.0, 0.12), (0.86, 0.0), (0.50, 0.36), (0.14, 0.0),
            ]
            return ([(x + px * w, y0 + py * h) for px, py in pts], (0, 0, 0))

        fills = [
            # 左端竖排 T/A/B 谱号（高度 > 1.1*space，应排除）
            (rect_poly(35.0, tab_ys[4], 41.5, tab_ys[4] + 1.26 * space), (0, 0, 0)),
            (rect_poly(35.0, tab_ys[2], 41.5, tab_ys[2] + 1.26 * space), (0, 0, 0)),
            (rect_poly(35.0, tab_ys[0], 41.5, tab_ys[0] + 1.26 * space), (0, 0, 0)),
        ]
        # 验证 0..9 全十个数字在 1 弦上的轮廓识别
        for d in range(10):
            fills.extend(make_outlined_digit_polys(d, 70.0 + d * 24.0, tab_ys[5]))
        # 2 弦：两位数品位 12、括号音 (3)、制音 X
        fills.extend(make_outlined_digit_polys(1, 320.0, tab_ys[4]))
        fills.extend(make_outlined_digit_polys(2, 322.2, tab_ys[4]))
        fills.append(make_paren("(", 350.0, tab_ys[4]))
        fills.extend(make_outlined_digit_polys(3, 352.2, tab_ys[4]))
        fills.append(make_paren(")", 356.2, tab_ys[4]))
        fills.append(make_cross(380.0, tab_ys[4]))
        # 竖直堆叠的琶音波浪碎片（含弦间偏移，绝不能误判成 '1' 或 '('）
        for k in range(5):
            ax = 410.0
            ay = tab_ys[0] + k * 0.72 * space
            fills.append(([
                (ax + 0.4, ay), (ax + 1.2, ay + 1.4), (ax + 2.0, ay + 2.8),
                (ax + 1.4, ay + 4.8), (ax + 0.6, ay + 3.2), (ax + 0.0, ay + 1.6),
            ], (0, 0, 0)))

        page = {"fills": fills, "glyphs": [], "segs": [], "rects": [], "beziers": []}
        rows = outlined_tab_line_glyphs(page, tab, space=space)
        self.assertEqual([g["ch"] for g in rows[5]], [str(d) for d in range(10)])
        self.assertEqual([g["ch"] for g in rows[4]], ["1", "2", "(", "3", ")", "X"])
        # 琶音堆叠位置 x=410 不得产生任何字符
        self.assertFalse(any(405.0 <= g["x"] <= 415.0 for row in rows for g in row))

        # 接入 collect_tab 验证两位数品位、括号延音和制音 X 契约
        collected = collect_tab(page, tab, "I")
        s2_notes = sorted((n for n in collected["notes"] if n["string"] == 2), key=lambda n: n["x"])
        self.assertEqual([(n["text"], n["ghost"], bool(n.get("dead"))) for n in s2_notes], [
            ("12", False, False),
            ("3", True, False),
            ("0", False, True),
        ])

    def test_outlined_tempos_in_band_and_staff_tempos_fallback(self):
        space = 6.4
        tab_ys = [616.0 + i * space for i in range(6)]
        std_ys = [664.8 + i * 4.26 for i in range(5)]
        tab = {"ys": tab_ys, "x0": 28.3, "x1": 566.9}
        std_staff = {"ys": std_ys, "x0": 28.3, "x1": 566.9, "space": 4.26}

        def rect_poly(x0, y0, x1, y1):
            return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

        # 在配对五线谱高处 (std_top + 55pt) 放置轮廓 ♩ = 100
        y_eq = 738.0
        fills = [
            # 音符轮廓
            (rect_poly(70.9, 734.2, 74.2, 744.1), (0, 0, 0)),
            # '=' 双横条
            (rect_poly(79.3, y_eq + 1.3, 84.6, y_eq + 1.9), (0, 0, 0)),
            (rect_poly(79.3, y_eq - 0.3, 84.6, y_eq + 0.3), (0, 0, 0)),
            # '1'
            ([(89.8, 742.3), (91.5, 742.3), (91.5, 735.6), (89.8, 735.6),
              (89.8, 740.5), (88.3, 739.7), (88.0, 740.6)], (0, 0, 0)),
            # '0' '0' (外框 + 内孔)
            ([(93.2, 735.5), (96.4, 735.5), (97.0, 737.0), (97.0, 740.8),
              (96.4, 742.3), (93.2, 742.3), (92.6, 740.8), (92.6, 737.0)], (0, 0, 0)),
            ([(94.1, 736.4), (95.4, 736.4), (95.6, 737.4), (95.6, 740.4),
              (95.4, 741.4), (94.1, 741.4), (93.9, 740.4), (93.9, 737.4)], (0, 0, 0)),
            ([(98.3, 735.5), (101.3, 735.5), (101.9, 737.0), (101.9, 740.8),
              (101.3, 742.3), (98.3, 742.3), (97.7, 740.8), (97.7, 737.0)], (0, 0, 0)),
            ([(99.1, 736.4), (100.4, 736.4), (100.6, 737.4), (100.6, 740.4),
              (100.4, 741.4), (99.1, 741.4), (98.9, 740.4), (98.9, 737.4)], (0, 0, 0)),
            # 摇摆记号中的干扰等号 (右侧为音符而非数字，不得误判)
            (rect_poly(94.2, 712.9, 98.0, 713.3), (0, 0, 0)),
            (rect_poly(94.2, 711.2, 98.0, 711.6), (0, 0, 0)),
            (rect_poly(87.0, 710.0, 91.0, 720.0), (0, 0, 0)),
            (rect_poly(104.0, 710.0, 110.0, 720.0), (0, 0, 0)),
        ]
        page = {"fills": fills, "glyphs": [], "segs": [], "rects": [], "beziers": []}
        events = outlined_tempos_in_band(page, 20.0, 570.0, 685.0, 770.0, space)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][1:], (100, 2))
        tempos = staff_tempos(page, tab, [28.3, 194.2, 350.0, 566.9], space=space, std_staff=std_staff, is_first_system=True)
        self.assertEqual(tempos, {0: (100, 2)})

    def test_outlined_swing_triplet_feel_and_gpif_serialization(self):
        space = 6.4
        tab_ys = [616.0 + i * space for i in range(6)]
        std_ys = [664.8 + i * 4.26 for i in range(5)]
        tab = {"ys": tab_ys, "x0": 28.3, "x1": 566.9}
        std_staff = {"ys": std_ys, "x0": 28.3, "x1": 566.9, "space": 4.26}

        def rect_poly(x0, y0, x1, y1):
            return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

        # 1) 16 分三连音 Swing 记号 (♬ = ♪³♬)
        fills_16 = [
            (rect_poly(94.2, 712.9, 98.0, 713.3), (0, 0, 0)),
            (rect_poly(94.2, 711.2, 98.0, 711.6), (0, 0, 0)),
            (rect_poly(76.4, 707.2, 80.9, 721.1), (0, 0, 0)),
            (rect_poly(86.6, 707.2, 91.1, 721.1), (0, 0, 0)),
            (rect_poly(80.8, 716.8, 91.0, 718.4), (0, 0, 0)),
            (rect_poly(80.8, 719.3, 91.0, 721.1), (0, 0, 0)),
            (rect_poly(101.9, 707.2, 106.4, 721.1), (0, 0, 0)),
            (rect_poly(112.1, 707.2, 116.6, 721.1), (0, 0, 0)),
            (rect_poly(111.4, 716.8, 116.4, 718.4), (0, 0, 0)),
            (rect_poly(106.2, 719.3, 116.4, 721.1), (0, 0, 0)),
            # 上方轮廓数字 '3'
            ([(110.2, 726.6), (110.9, 727.2), (112.4, 727.2), (113.0, 726.6),
              (113.0, 725.8), (112.4, 725.4), (113.0, 724.9), (113.0, 724.0),
              (112.4, 723.4), (110.8, 723.4), (110.1, 724.0), (110.8, 724.3),
              (111.1, 723.9), (112.1, 723.9), (112.3, 724.5), (112.2, 725.0),
              (111.3, 725.1), (111.3, 725.6), (112.1, 725.7), (112.2, 726.3),
              (111.9, 726.7), (111.0, 726.7), (110.7, 726.3)], (0, 0, 0)),
        ]
        page_16 = {"fills": fills_16, "glyphs": [], "segs": [], "rects": [], "beziers": []}
        self.assertEqual(outlined_triplet_feels_in_band(page_16, 20.0, 570.0, 685.0, 760.0, space), [(76.4, "Triplet16th")])
        self.assertEqual(staff_triplet_feels(page_16, tab, [28.3, 194.2, 566.9], space=space, std_staff=std_staff, is_first_system=True), {0: "Triplet16th"})

        # 2) 8 分三连音 Swing 记号 (♫ = ♪³♪)
        fills_8 = [
            (rect_poly(94.2, 712.9, 98.0, 713.3), (0, 0, 0)),
            (rect_poly(94.2, 711.2, 98.0, 711.6), (0, 0, 0)),
            (rect_poly(76.4, 707.2, 80.9, 721.1), (0, 0, 0)),
            (rect_poly(86.6, 707.2, 91.1, 721.1), (0, 0, 0)),
            (rect_poly(80.8, 719.3, 91.0, 721.1), (0, 0, 0)),
            (rect_poly(101.9, 707.2, 106.4, 721.1), (0, 0, 0)),
            (rect_poly(112.1, 707.2, 116.6, 721.1), (0, 0, 0)),
            fills_16[-1],
        ]
        page_8 = {"fills": fills_8, "glyphs": [], "segs": [], "rects": [], "beziers": []}
        self.assertEqual(outlined_triplet_feels_in_band(page_8, 20.0, 570.0, 685.0, 760.0, space), [(76.4, "Triplet8th")])

        # 3) gpif.Builder 序列化 <TripletFeel>（设置时输出，未设置时不输出）
        b1 = Builder([{"measures": [{
            "meter": (4, 4), "key_sig": 0, "triplet_feel": "Triplet16th",
            "beats": [{"dur": 4.0, "notes": []}],
        }], "tuning": [40, 45, 50, 55, 59, 64]}])
        self.assertIn("<TripletFeel>Triplet16th</TripletFeel>", b1.build()["masterbars"])
        b2 = Builder([{"measures": [{
            "meter": (4, 4), "key_sig": 0,
            "beats": [{"dur": 4.0, "notes": []}],
        }], "tuning": [40, 45, 50, 55, 59, 64]}])
        self.assertNotIn("<TripletFeel>", b2.build()["masterbars"])
