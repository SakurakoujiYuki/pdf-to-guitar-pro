"""五线谱+六线谱同显配对解码、可变弦数与版式聚类单元测试。"""
import tempfile
import unittest
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from pdf2gp.gpif import Builder, beat_quarters
from pdf2gp.layout import (
    group_systems,
    staff_label,
    standard_staff_above,
    tab_groups,
)
from pdf2gp.notation import TAB_CLEF, read_paired_standard_system
from pdf2gp.pdfparse import Pdf
from pdf2gp.rebuild import collect_tab


def glyph(ch, x, y):
    return {"ch": ch, "x": x, "y": y, "size": 7}


class PairedStaffNotationTest(unittest.TestCase):
    def test_chord_diagram_grid_is_ignored_by_tab_groups(self):
        space = 8.0
        black = (0, 0, 0)
        # 一排 4 个并列和弦指位图的 6 条短横线（每段宽 3*space，间隙 6*space）
        diag_segs = []
        for s in range(6):
            y = 500.0 + s * space
            for k in range(4):
                x = 40.0 + k * 9.0 * space
                diag_segs.append(((x, y), (x + 3.0 * space, y), 0.5, black))
        # 下方真正的一条 6 线 TAB 谱表
        tab_segs = [((40.0, 100.0 + s * space), (540.0, 100.0 + s * space), 0.5, black) for s in range(6)]
        groups = tab_groups({"segs": diag_segs + tab_segs, "rects": []})
        self.assertEqual(len(groups), 1)
        self.assertAlmostEqual(groups[0]["ys"][0], 100.0)

    def test_standard_staff_with_ledger_line_is_not_mistaken_for_tab(self):
        tab_sp = 10.0
        std_sp = 6.7
        black = (0, 0, 0)
        # 6 线 TAB + 上方 5 线五线谱 + 1 条等距加线（6 条间距 6.7 的线不应被当成第二条 TAB）
        tab_segs = [((40.0, 100.0 + s * tab_sp), (540.0, 100.0 + s * tab_sp), 0.5, black) for s in range(6)]
        std_segs = [((40.0, 180.0 + s * std_sp), (540.0, 180.0 + s * std_sp), 0.5, black) for s in range(6)]
        page = {"segs": tab_segs + std_segs, "rects": []}
        groups = tab_groups(page)
        self.assertEqual(len(groups), 1)
        self.assertAlmostEqual(groups[0]["ys"][0], 100.0)
        std = standard_staff_above(page, groups[0])
        self.assertIsNotNone(std)
        self.assertAlmostEqual(std["ys"][0], 180.0)

    def test_group_systems_three_tracks_and_two_systems_per_page(self):
        sp = 6.0
        black = (0, 0, 0)
        # 两个 3 轨系统（每系统内 3 轨以贯穿竖线相连，系统之间无贯穿竖线）
        sys1_ys = [700.0, 640.0, 580.0]
        sys2_ys = [420.0, 360.0, 300.0]
        segs = []
        for ys_list in (sys1_ys, sys2_ys):
            for y0 in ys_list:
                for s in range(6):
                    segs.append(((40.0, y0 + s * sp), (540.0, y0 + s * sp), 0.5, black))
            # 贯穿该 3 轨系统的左右竖线
            top_y = ys_list[0] + 5 * sp
            bot_y = ys_list[-1]
            segs.append(((40.0, bot_y), (40.0, top_y), 1.0, black))
            segs.append(((540.0, bot_y), (540.0, top_y), 1.0, black))
        systems = group_systems({"segs": segs, "rects": []})
        self.assertEqual(len(systems), 2)
        self.assertEqual([len(s) for s in systems], [3, 3])
        self.assertAlmostEqual(systems[0][0]["ys"][0], 700.0)
        self.assertAlmostEqual(systems[1][2]["ys"][0], 300.0)

    def test_read_paired_standard_system_double_dot_half_tuplet_and_hidden_tie(self):
        sp = 10.0
        s_sp = 6.8
        black = (0, 0, 0)
        tab_ys = [100.0 + i * sp for i in range(6)]
        std_ys = [180.0 + i * s_sp for i in range(5)]
        tab = {
            "ys": tab_ys,
            "x0": 40.0,
            "x1": 340.0,
            "notes": [
                {"x": 70.0, "string": 2, "text": "5"},
                # Bar 1 第 2 拍处 TAB 留白（隐藏品位延音）；Bar 1 末尾八分音符（复附点二分 3.5 + 八分 0.5 = 4）
                {"x": 160.0, "string": 2, "text": "7"},
                # Bar 2：1 拍空心二分(假定改在后面)、三个 16 分三连音 + 16 分休止等 -> 用八分三连音(共1拍)+二分+四分=4
                {"x": 200.0, "string": 1, "text": "8"},
                {"x": 220.0, "string": 1, "text": "10"},
                {"x": 240.0, "string": 1, "text": "8"},
                {"x": 270.0, "string": 1, "text": "12"},
            ],
        }
        std_staff = {"ys": std_ys, "x0": 40.0, "x1": 340.0, "space": s_sp}

        def rect_fill(x, y, w, h):
            return ([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], black)

        fills = []
        segs = []
        # Bar 1 [40, 185]: 复附点二分音符 (x=66..74, hole) + 八分音符 (x=156..164, 1 级符尾)
        # 注意 Bar 1 简测：复附点二分 (3.5) + 八分 (0.5) = 4.0
        fills.append(rect_fill(66.0, std_ys[1], 1.18 * s_sp, 1.0 * s_sp))
        fills.append(rect_fill(67.5, std_ys[1] + 0.15 * s_sp, 0.75 * s_sp, 0.7 * s_sp))  # hole
        segs.append(((66.0 + 1.18 * s_sp, std_ys[1] + 0.5 * s_sp), (66.0 + 1.18 * s_sp, std_ys[1] + 4.0 * s_sp), 0.5, black))
        fills.append(rect_fill(77.0, std_ys[1] + 0.3 * s_sp, 0.35 * s_sp, 0.35 * s_sp))
        fills.append(rect_fill(82.0, std_ys[1] + 0.3 * s_sp, 0.35 * s_sp, 0.35 * s_sp))

        fills.append(rect_fill(156.0, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
        sx_156 = 156.0 + 1.18 * s_sp
        segs.append(((sx_156, std_ys[2] + 0.5 * s_sp), (sx_156, std_ys[2] + 3.8 * s_sp), 0.5, black))
        fills.append(([(sx_156, std_ys[2] + 0.8 * s_sp + 0.1 * i) for i in range(10)] + [(sx_156 + 1.0 * s_sp, std_ys[2] + 3.8 * s_sp)], black))

        # Bar 2 [185, 340]: 3 个八分音符三连音 (x=200, 220, 240, 主符杠 + '3') + 空心二分 (x=270, 2.0) + 隐藏延音四分 (x=310, 1.0)
        for bx in (196.0, 216.0, 236.0):
            fills.append(rect_fill(bx, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
            segs.append(((bx + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (bx + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))
        beam_tri = [
            (203.5, std_ys[2] + 3.6 * s_sp), (203.5, std_ys[2] + 4.05 * s_sp),
            (244.5, std_ys[2] + 4.05 * s_sp), (244.5, std_ys[2] + 3.6 * s_sp),
        ]
        fills.append((beam_tri, black))
        # 二分音符 x=266..274 + 四分音符 x=306..314 (TAB 留白 -> 继承 1弦12品 ghost=True)
        fills.append(rect_fill(266.0, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
        fills.append(rect_fill(267.5, std_ys[2] + 0.15 * s_sp, 0.75 * s_sp, 0.7 * s_sp))
        segs.append(((266.0 + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (266.0 + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))

        fills.append(rect_fill(306.0, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
        segs.append(((306.0 + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (306.0 + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))

        glyphs = [{"ch": "3", "x": 222.0, "y": std_ys[4] + 1.5 * s_sp, "size": 1.3 * sp}]
        page = {"fills": fills, "segs": segs, "glyphs": glyphs, "beziers": []}
        bars = read_paired_standard_system(page, tab, std_staff, [40.0, 185.0, 340.0], (4, 4), {})
        self.assertEqual([b["dur"] for b in bars[0][1]], [3.5, 0.5])
        self.assertEqual([b["dur"] for b in bars[1][1]], [0.5, 0.5, 0.5, 2.0, 1.0])
        self.assertEqual([b.get("tuplet") for b in bars[1][1]], [(3, 2), (3, 2), (3, 2), None, None])
        # 第 5 拍无 TAB 品位，自动重建出 1 弦 12 品延音
        self.assertTrue(bars[1][1][3]["notes"][0]["tie_origin"])
        self.assertTrue(bars[1][1][4]["notes"][0]["tie_dest"])
        self.assertEqual(bars[1][1][4]["notes"][0]["text"], "12")

    def test_staff_label_std_staff_and_horizontal_fallback(self):
        sp = 8.0
        tab = {"ys": [100.0 + i * sp for i in range(6)], "x0": 60.0, "x1": 500.0}
        std = {"ys": [180.0 + i * 5.6 for i in range(5)], "x0": 60.0, "x1": 500.0}
        # 1) 跨越 TAB 与五线谱的竖排轨名 "dist.guit."
        vert_glyphs = [
            {"ch": ch, "x": 42.0, "y": 115.0 + idx * 9.5, "size": 9.0}
            for idx, ch in enumerate("dist.guit.")
        ]
        self.assertEqual(staff_label({"glyphs": vert_glyphs}, tab, std_staff=std), "dist.guit.")

        # 2) 左侧含 6 弦调弦音名列 + 横向轨名 "Lead Guitar"
        horiz_glyphs = [
            {"ch": ch, "x": 50.0, "y": tab["ys"][i], "size": 7.0}
            for i, ch in enumerate(["E", "A", "D", "G", "B", "E"])
        ] + [
            {"ch": ch, "x": 4.0 + i * 3.5, "y": 122.0, "size": 8.0}
            for i, ch in enumerate("Lead")
        ] + [
            {"ch": ch, "x": 22.0 + i * 3.5, "y": 122.0, "size": 8.0}
            for i, ch in enumerate("Guitar")
        ]
        self.assertEqual(staff_label({"glyphs": horiz_glyphs}, tab), "Lead Guitar")

    def test_paired_standard_staff_ellipse_heads_accidental_exclusion_and_smufl(self):
        import math
        sp = 10.0
        s_sp = 6.8
        black = (0, 0, 0)
        tab_ys = [100.0 + i * sp for i in range(6)]
        std_ys = [180.0 + i * s_sp for i in range(5)]
        std_staff = {"ys": std_ys, "x0": 40.0, "x1": 380.0, "space": s_sp}

        def ellipse_poly(cx, cy, rx, ry, n=32):
            return (
                [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n)],
                black,
            )

        # Bar 1: 32 顶点实心椭圆四分(1.0) + 空心内孔二分(2.0) + 16 顶点圆形附点四分(1.0? 不，附点二分=3，凑四分+单附点二分=4)
        # 实际：Bar 1 放 32 顶点实心四分(1.0) + 含内孔空心二分(2.0) + 带内孔升号#(不得误作休止) + 32 顶点实心四分(1.0)
        tab = {
            "ys": tab_ys,
            "x0": 40.0,
            "x1": 380.0,
            "notes": [
                {"x": 70.0, "string": 1, "text": "5"},
                {"x": 110.0, "string": 1, "text": "7"},
                {"x": 160.0, "string": 1, "text": "9"},
                {"x": 220.0, "string": 2, "text": "10"},
                {"x": 270.0, "string": 2, "text": "12"},
                {"x": 310.0, "string": 2, "text": "14"},
            ],
        }
        fills = []
        segs = []
        # x=70: 32 顶点椭圆实心四分 (w=1.18*s_sp, h=1.0*s_sp)
        fills.append(ellipse_poly(70.0, std_ys[1], 0.59 * s_sp, 0.50 * s_sp, n=32))
        segs.append(((70.0 + 0.59 * s_sp, std_ys[1]), (70.0 + 0.59 * s_sp, std_ys[1] + 3.5 * s_sp), 0.5, black))
        # x=110: 28 顶点椭圆二分外圈 + 20 顶点椭圆内孔
        fills.append(ellipse_poly(110.0, std_ys[2], 0.60 * s_sp, 0.50 * s_sp, n=28))
        fills.append(ellipse_poly(110.0, std_ys[2], 0.32 * s_sp, 0.24 * s_sp, n=20))
        segs.append(((110.0 + 0.60 * s_sp, std_ys[2]), (110.0 + 0.60 * s_sp, std_ys[2] + 3.5 * s_sp), 0.5, black))
        # x=145: 升号 #（w=1.0, h=2.7, 带小内孔 w=0.35, h=0.35 -> 应被 holes 排除出休止符）
        fills.append(([(142.0, std_ys[1]), (142.0 + s_sp, std_ys[1]), (142.0 + s_sp, std_ys[1] + 2.7 * s_sp), (142.0, std_ys[1] + 2.7 * s_sp)], black))
        fills.append(([(144.0, std_ys[1] + s_sp), (144.0 + 0.35 * s_sp, std_ys[1] + s_sp), (144.0 + 0.35 * s_sp, std_ys[1] + 1.35 * s_sp), (144.0, std_ys[1] + 1.35 * s_sp)], black))
        # x=160: 32 顶点椭圆实心四分
        fills.append(ellipse_poly(160.0, std_ys[1], 0.59 * s_sp, 0.50 * s_sp, n=32))
        segs.append(((160.0 + 0.59 * s_sp, std_ys[1]), (160.0 + 0.59 * s_sp, std_ys[1] + 3.5 * s_sp), 0.5, black))

        # Bar 2 [190, 380]: 纯 SMuFL 五线谱符号（实心四分\ue0a4 + 16分休止\ue4e7 + 朝上双旗16分\ue0a4/\ue242 + 附点二分\ue0a3/\ue1e7 + 八分休止\ue4e6 = 1 + 0.25 + 0.25 + 2.0? 用四分\ue0a4+附点=1.5 + 八分休止=0.5 + 四分+16分+16分休止+... -> 1.5 + 0.25 + 0.25 + 2.0 = 4.0）
        glyphs = [
            # x=220: SMuFL 实心符头 + 附点 = 1.5
            {"ch": "\ue0a4", "x": 216.0, "y": std_ys[2], "size": 12.0},
            {"ch": "\ue1e7", "x": 226.0, "y": std_ys[2], "size": 12.0},
            # x=250: SMuFL 16分休止 \ue4e7 = 0.25
            {"ch": "\ue4e7", "x": 250.0, "y": std_ys[2], "size": 12.0},
            # x=270: SMuFL 实心符头 + 朝上双旗 \ue242 = 0.25
            {"ch": "\ue0a4", "x": 266.0, "y": std_ys[2], "size": 12.0},
            {"ch": "\ue242", "x": 274.0, "y": std_ys[2] + 3.0 * s_sp, "size": 12.0},
            # x=310: SMuFL 空心二分 \ue0a3 = 2.0
            {"ch": "\ue0a3", "x": 306.0, "y": std_ys[2], "size": 12.0},
        ]
        for bx in (216.0, 266.0, 306.0):
            sx = bx + 1.18 * s_sp
            segs.append(((sx, std_ys[2]), (sx, std_ys[2] + 3.5 * s_sp), 0.5, black))

        page = {"fills": fills, "segs": segs, "glyphs": glyphs, "beziers": []}
        bars = read_paired_standard_system(page, tab, std_staff, [40.0, 190.0, 380.0], (4, 4), {})
        self.assertEqual([b["dur"] for b in bars[0][1]], [1.0, 2.0, 1.0])
        self.assertEqual([b["dur"] for b in bars[1][1]], [1.5, 0.25, 0.25, 2.0])

    def test_generalized_tuplets_quintuplet_sextuplet_and_volta_guard(self):
        sp = 10.0
        s_sp = 6.8
        black = (0, 0, 0)
        tab_ys = [100.0 + i * sp for i in range(6)]
        std_ys = [180.0 + i * s_sp for i in range(5)]
        std_staff = {"ys": std_ys, "x0": 20.0, "x1": 360.0, "space": s_sp}

        def rect_fill(x, y, w, h):
            return ([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], black)

        # Bar 1 [20, 200]: 五连音 (5 个 16 分音符, tuplet=(5, 4) -> 总和 0.25*5*(4/5)=1.0) + 附点二分 (3.0) = 4.0
        notes = [{"x": 40.0 + i * 20.0, "string": 1, "text": str(5 + i)} for i in range(5)]
        notes.append({"x": 160.0, "string": 1, "text": "12"})
        # Bar 2 [200, 360]: 6 个八分音符六连音用 TAB 下方括弧 + 数字 '6' 标出，且上方跳房子 '2.' 不得误判为二连音
        for i in range(6):
            notes.append({"x": 215.0 + i * 20.0, "string": 2, "text": str(i + 1)})
        tab = {"ys": tab_ys, "x0": 20.0, "x1": 360.0, "notes": notes}

        fills = []
        segs = []
        # Bar 1 五连音符头 + 符干 + 两层符杠 (16 分)
        for i in range(5):
            bx = 36.0 + i * 20.0
            fills.append(rect_fill(bx, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
            segs.append(((bx + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (bx + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))
        fills.append(([(44.0, std_ys[2] + 3.6 * s_sp), (44.0, std_ys[2] + 4.05 * s_sp), (125.0, std_ys[2] + 4.05 * s_sp), (125.0, std_ys[2] + 3.6 * s_sp)], black))
        fills.append(([(44.0, std_ys[2] + 3.0 * s_sp), (44.0, std_ys[2] + 3.45 * s_sp), (125.0, std_ys[2] + 3.45 * s_sp), (125.0, std_ys[2] + 3.0 * s_sp)], black))
        # Bar 1 附点二分
        fills.append(rect_fill(156.0, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
        fills.append(rect_fill(157.5, std_ys[2] + 0.15 * s_sp, 0.75 * s_sp, 0.7 * s_sp))
        segs.append(((156.0 + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (156.0 + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))
        fills.append(rect_fill(168.0, std_ys[2] + 0.3 * s_sp, 0.35 * s_sp, 0.35 * s_sp))

        # Bar 2 六连音符头 + 符干 + 一层符杠 (八分 -> 6 * 0.5 * 4/6 = 2.0 拍? 改为 16 分六连音或两个四分, 这里用 1 拍四分+3 拍? 用 2 层符杠=16 分六连音 1.5 拍? 简化：1 拍+3 拍，用 1 层符杠八分六连音=6*0.5*(4/6)=2.0 拍 + 空心二分 2.0 拍)
        notes.append({"x": 340.0, "string": 2, "text": "0"})
        for i in range(6):
            bx = 211.0 + i * 20.0
            fills.append(rect_fill(bx, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
            segs.append(((bx + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (bx + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))
        fills.append(([(219.0, std_ys[2] + 3.6 * s_sp), (219.0, std_ys[2] + 4.05 * s_sp), (320.0, std_ys[2] + 4.05 * s_sp), (320.0, std_ys[2] + 3.6 * s_sp)], black))
        # Bar 2 末尾二分
        fills.append(rect_fill(336.0, std_ys[2], 1.18 * s_sp, 1.0 * s_sp))
        fills.append(rect_fill(337.5, std_ys[2] + 0.15 * s_sp, 0.75 * s_sp, 0.7 * s_sp))
        segs.append(((336.0 + 1.18 * s_sp, std_ys[2] + 0.5 * s_sp), (336.0 + 1.18 * s_sp, std_ys[2] + 4.0 * s_sp), 0.5, black))

        # TAB 下方分段六连音括弧 + 数字 '6'
        segs.extend([
            ((215.0, tab_ys[0] - 3.6 * sp), (255.0, tab_ys[0] - 3.6 * sp), 1.0, black),
            ((215.0, tab_ys[0] - 3.6 * sp), (215.0, tab_ys[0] - 3.2 * sp), 1.0, black),
            ((275.0, tab_ys[0] - 3.6 * sp), (315.0, tab_ys[0] - 3.6 * sp), 1.0, black),
            ((315.0, tab_ys[0] - 3.6 * sp), (315.0, tab_ys[0] - 3.2 * sp), 1.0, black),
        ])
        glyphs = [
            {"ch": "5", "x": 82.0, "y": std_ys[4] + 1.2 * s_sp, "size": 1.3 * sp},
            {"ch": "6", "x": 265.0, "y": tab_ys[0] - 3.7 * sp, "size": 1.2 * sp},
            # 跳房子 "2." 不得被误判为二连音
            {"ch": "2", "x": 240.0, "y": std_ys[4] + 1.2 * s_sp, "size": 1.3 * sp},
            {"ch": ".", "x": 244.0, "y": std_ys[4] + 1.2 * sp, "size": 1.3 * sp},
        ]
        page = {"fills": fills, "segs": segs, "glyphs": glyphs, "beziers": []}
        bars = read_paired_standard_system(page, tab, std_staff, [20.0, 200.0, 360.0], (4, 4), {})
        self.assertEqual([b.get("tuplet") for b in bars[0][1]], [(5, 4)] * 5 + [None])
        self.assertEqual([b.get("tuplet") for b in bars[1][1]], [(6, 4)] * 6 + [None])
        self.assertEqual(sum(beat_quarters(b) for b in bars[0][1]), 4)
        self.assertEqual(sum(beat_quarters(b) for b in bars[1][1]), 4)

    def test_paired_standard_system_bracketed_high_tuplet_and_chorus_digit_guard(self):
        space = 9.66
        s_sp = 6.44
        tab_ys = [556.0 + i * space for i in range(6)]
        std_ys = [643.3 + i * s_sp for i in range(5)]
        s_lo, s_hi = std_ys[0], std_ys[-1]
        fills = []
        segs = []
        glyphs = []
        notes = []

        # 4 组每组 6 个 16 分三连音音符 + 高位上方符杠 + 五线谱下方括弧 "└── 3 ──┘"（距符杠 > 5*s_sp）
        bar_x0, bar_x1 = 42.9, 560.0
        for gi in range(4):
            gx0 = 70.0 + gi * 115.0
            for ti in range(2):
                tx0 = gx0 + ti * 54.0
                for ni in range(3):
                    nx = tx0 + ni * 16.0
                    cy = s_hi + 2.5 * s_sp
                    fills.append(([(nx, cy), (nx + 3.8, cy + 3.2), (nx + 7.6, cy), (nx + 3.8, cy - 3.2)], (0, 0, 0)))
                    segs.append(((nx, s_hi - 0.5 * s_sp), (nx, cy), 0.7, (0, 0, 0)))
                    notes.append({"x": nx + 1.0, "string": 1, "text": str(16 - ni * 2), "ghost": False})
                # 双层上方符杠
                by = s_hi - 0.8 * s_sp
                segs_bx0, segs_bx1 = tx0, tx0 + 32.0
                fills.append(([(segs_bx0, by), (segs_bx0, by + 3.2), (segs_bx1, by + 3.2), (segs_bx1, by)], (0, 0, 0)))
                fills.append(([(segs_bx0, by + 4.8), (segs_bx0, by + 8.0), (segs_bx1, by + 8.0), (segs_bx1, by + 4.8)], (0, 0, 0)))
                # 下方括弧：数字 '3' 在 s_lo - 1.8*s_sp，距符杠 > 5.0 * s_sp
                bracket_y = s_lo - 1.1 * s_sp
                mid_x = (segs_bx0 + segs_bx1) / 2.0
                segs.append(((segs_bx0, bracket_y), (mid_x - 3.5, bracket_y), 1.0, (0, 0, 0)))
                segs.append(((mid_x + 3.5, bracket_y), (segs_bx1, bracket_y), 1.0, (0, 0, 0)))
                glyphs.append({"ch": "3", "x": mid_x - 1.0, "y": bracket_y - 4.5, "size": 13.6})

        # 混合一个普通文字 "Chorus 2" 的 '2'，绝不能把末尾半拍误标成二连音
        chorus_y = s_hi + 3.2 * s_sp
        for ci, ch in enumerate("Chorus 2"):
            glyphs.append({"ch": ch, "x": 110.0 + ci * 5.8, "y": chorus_y, "size": 14.0})

        tab = {"ys": tab_ys, "x0": bar_x0, "x1": bar_x1, "notes": notes, "stems": []}
        std_staff = {"ys": std_ys, "x0": bar_x0, "x1": bar_x1, "space": s_sp}
        page = {"fills": fills, "segs": segs, "glyphs": glyphs, "beziers": [], "rects": []}
        res = read_paired_standard_system(page, tab, std_staff, [bar_x0, bar_x1], (4, 4), {})
        self.assertEqual(len(res), 1)
        _, beats = res[0]
        self.assertEqual(len(beats), 24)
        self.assertTrue(all(b["dur"] == 0.25 and b.get("tuplet") == (3, 2) for b in beats))

    def test_collect_tab_excludes_paired_standard_staff_downward_stems(self):
        space = 9.66
        s_sp = 6.44
        tab_ys = [446.85 + i * space for i in range(6)]
        std_ys = [520.90 + i * s_sp for i in range(5)]
        tab_hi = tab_ys[-1]
        std_lo = std_ys[0]
        # 配对五线谱的低音向下符干底端 lo=tab_hi + 0.92*space（处于 <1*space 窗口内），应被隔离
        page = {
            "glyphs": [{"ch": "6", "x": 200.0, "y": tab_ys[2] - 2.0, "size": 10.6, "bt": 1}],
            "segs": [((201.24, tab_hi + 0.92 * space), (201.24, std_lo + 1.3 * s_sp), 0.7, (0, 0, 0))],
        }
        raw_tab = {"ys": tab_ys, "x0": 42.9, "x1": 858.3}
        std_staff = {"ys": std_ys, "x0": 42.9, "x1": 858.3, "space": s_sp}
        self.assertEqual(collect_tab(page, raw_tab, "I", std_staff=std_staff)["stems"], [])
        # 无配对五线谱且贴近 TAB 顶线的真正 TAB 向上符干仍正常提取
        page_up = {
            "glyphs": [{"ch": "6", "x": 200.0, "y": tab_ys[2] - 2.0, "size": 10.6, "bt": 1}],
            "segs": [((201.24, tab_hi + 0.05 * space), (201.24, tab_hi + 2.2 * space), 0.7, (0, 0, 0))],
        }
        self.assertEqual(len(collect_tab(page_up, raw_tab, "I", std_staff=None)["stems"]), 1)

    def test_paired_standard_system_x_dead_notehead_is_not_mistaken_for_half(self):
        space = 9.66
        s_sp = 6.44
        tab_ys = [210.0 + i * space for i in range(6)]
        std_ys = [296.3 + i * s_sp for i in range(5)]
        s_lo = std_ys[0]
        bar_x0, bar_x1 = 750.0, 884.0

        # 拍 1..2: 八分音符 21, 21；拍 3: 带嵌套内孔的二分延音符头；拍 4: 十字交叉实心中心 X 制音四分音符头（solid < 0.36 但中心在多边形内）
        def diamond(x, y):
            return ([(x, y + 0.5 * s_sp), (x + 0.59 * s_sp, y + s_sp),
                     (x + 1.18 * s_sp, y + 0.5 * s_sp), (x + 0.59 * s_sp, y)], (0, 0, 0))

        def cross_x(x, y):
            # 标准十字 X 形多边形（solid < 0.36 且无内孔，但中心点 (cx, cy) 位于多边形实心内部）
            w, h, t = 1.16 * s_sp, 1.0 * s_sp, 0.18 * s_sp
            cx, cy = x + w / 2.0, y + h / 2.0
            return ([
                (x, y + t), (cx - t, cy), (x, y + h - t), (x + t, y + h),
                (cx, cy + t), (x + w - t, y + h), (x + w, y + h - t), (cx + t, cy),
                (x + w, y + t), (x + w - t, y), (cx, cy - t), (x + t, y),
            ], (0, 0, 0))

        fills = [
            # 八分双连音符杠与两个实心符头
            ([(766.0, 346.0), (766.0, 349.2), (787.2, 349.2), (787.2, 346.0)], (0, 0, 0)),
            diamond(766.0, s_lo + 4.0 * s_sp),
            diamond(786.4, s_lo + 4.0 * s_sp),
            # 二分空心符头（带内孔）
            diamond(806.8, s_lo + 4.0 * s_sp),
            ([(808.5, s_lo + 4.2 * s_sp), (810.5, s_lo + 4.75 * s_sp),
              (812.7, s_lo + 4.2 * s_sp), (810.5, s_lo + 4.25 * s_sp)], (0, 0, 0)),
            # X 制音四分音符头
            cross_x(848.6, s_lo - 1.5 * s_sp),
        ]
        segs = [
            ((766.0, s_lo + 4.5 * s_sp), (766.0, 346.0), 0.7, (0, 0, 0)),
            ((786.4, s_lo + 4.5 * s_sp), (786.4, 346.0), 0.7, (0, 0, 0)),
            ((806.8, s_lo + 1.0 * s_sp), (806.8, s_lo + 4.5 * s_sp), 0.7, (0, 0, 0)),
            ((856.0, s_lo - 1.0 * s_sp), (856.0, s_lo + 2.5 * s_sp), 0.7, (0, 0, 0)),
        ]
        notes = [
            {"x": 770.0, "string": 1, "text": "21", "ghost": False},
            {"x": 790.4, "string": 1, "text": "21", "ghost": False},
            {"x": 851.5, "string": 6, "text": "0", "ghost": False, "dead": True},
        ]
        tab = {"ys": tab_ys, "x0": bar_x0, "x1": bar_x1, "notes": notes, "stems": []}
        std_staff = {"ys": std_ys, "x0": bar_x0, "x1": bar_x1, "space": s_sp}
        page = {"fills": fills, "segs": segs, "glyphs": [], "beziers": [], "rects": []}
        res = read_paired_standard_system(page, tab, std_staff, [bar_x0, bar_x1], (4, 4), {})
        self.assertEqual(len(res), 1)
        _, beats = res[0]
        self.assertEqual([b["dur"] for b in beats], [0.5, 0.5, 2.0, 1.0])
        self.assertEqual([n["text"] for n in beats[2]["notes"]], ["21"])
        self.assertTrue(beats[2]["notes"][0]["ghost"])

    def test_pdfparse_form_xobject_one_byte_cmap_and_nonzero_generation(self):
        # 1) 非零代号对象 (N 2 obj / N 2 R) + Type0 1 字节 CMap (<E0> -> '\ue06d', <35> -> '5')
        # 2) Form XObject (/Subtype /Form, /Matrix 平移, 独立子 /Resources) 绘制 6 线谱表与品位数字
        form_cmds = []
        for s in range(6):
            y = s * 6.4
            form_cmds.append(f"0.0 {y:.1f} m 300.0 {y:.1f} l S")
        form_cmds.extend([
            "0.0 0.0 m 0.0 32.0 l S",
            "300.0 0.0 m 300.0 32.0 l S",
            "BT /FX1 12 Tf 10.0 12.8 Td <E0> Tj ET",
            "BT /FX1 8 Tf 90.0 29.8 Td <35> Tj ET",
        ])
        form_z = zlib.compress("\n".join(form_cmds).encode("ascii"))
        cmap = (
            "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
            "2 beginbfchar\n<E0> <E06D>\n<35> <0035>\nendbfchar\n"
            "endcmap\n"
        ).encode("ascii")
        cmap_z = zlib.compress(cmap)
        page_z = zlib.compress(b"q /Fm1 Do Q\n")
        pdf_bytes = (
            b"%PDF-1.4\n"
            b"1 2 obj\n<< /Type /Catalog /Pages 2 2 R >>\nendobj\n"
            b"2 2 obj\n<< /Type /Pages /Kids [3 2 R] /Count 1 >>\nendobj\n"
            b"4 2 obj\n<< /Type /Font /Subtype /Type0 /ToUnicode 5 2 R >>\nendobj\n"
            b"5 2 obj\n<< /Length " + str(len(cmap_z)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + cmap_z + b"\nendstream\nendobj\n"
            b"6 2 obj\n<< /Type /XObject /Subtype /Form /Matrix [1 0 0 1 40 600] /Resources << /Font << /FX1 4 2 R >> >> /Length "
            + str(len(form_z)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + form_z + b"\nendstream\nendobj\n"
            b"3 2 obj\n<< /Type /Page /Parent 2 2 R /Resources << /XObject << /Fm1 6 2 R >> >> /Contents 7 2 R >>\nendobj\n"
            b"7 2 obj\n<< /Length " + str(len(page_z)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + page_z + b"\nendstream\nendobj\n"
            b"%%EOF\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "xobj_cmap.pdf"
            pdf_path.write_bytes(pdf_bytes)
            pdf = Pdf(str(pdf_path))
            d = pdf.parse_page(0)
            gs = tab_groups(d)
            self.assertEqual(len(gs), 1)
            self.assertAlmostEqual(gs[0]["x0"], 40.0, places=1)
            self.assertAlmostEqual(gs[0]["ys"][0], 600.0, places=1)
            chars = [(g["ch"], round(g["x"], 1)) for g in d["glyphs"]]
            self.assertIn((TAB_CLEF, 50.0), chars)
            self.assertIn(("5", 130.0), chars)

    def test_gpif_harmonic_semitone_offsets_and_variable_strings(self):
        # 验证标准泛音节点 (+12 / +7 / +5 / +4 / +3 人工泛音及自然泛音) 与 4 弦弦号映射
        tuning_4 = [28, 33, 38, 43]  # 4 弦贝斯 E1 A1 D2 G2
        notes = [
            {"x": 10, "string": 1, "text": "2", "harmonic_fret": 12},                     # G2+2+12=57 (A3)
            {"x": 20, "string": 1, "text": "2", "harmonic_fret": 7},                      # G2+2+19=64 (E4)
            {"x": 30, "string": 2, "text": "0", "harmonic_fret": 5},                      # D2+24=62 (D4)
            {"x": 40, "string": 3, "text": "3", "harmonic_fret": 4},                      # A1+3+28=64 (E4)
            {"x": 50, "string": 4, "text": "12", "harmonic_type": "Natural", "harmonic_fret": 12},  # E1+12=40 (E2)
        ]
        beats = [{"dur": 1.0 if i < 3 else 0.5, "notes": [notes[i]]} for i in range(5)]
        track = {
            "tuning": tuning_4,
            "clef": "F4",
            "measures": [{"meter": (4, 4), "key_sig": -2, "beats": beats}],
        }
        parts = Builder([track]).build()
        score_root = ET.fromstring(
            f"<GPIF><MasterBars>{parts['masterbars']}</MasterBars>"
            f"<Bars>{parts['bars']}</Bars><Notes>{parts['notes']}</Notes></GPIF>"
        )
        self.assertEqual(score_root.findtext("MasterBars/MasterBar/Key/AccidentalCount"), "-2")
        self.assertEqual(score_root.findtext("MasterBars/MasterBar/Key/TransposeAs"), "Flats")
        self.assertEqual(score_root.findtext("Bars/Bar/Clef"), "F4")
        pitches = []
        gp_strings = []
        for nt in score_root.findall("Notes/Note"):
            step = nt.findtext("Properties/Property[@name='ConcertPitch']/Pitch/Step")
            acc = nt.findtext("Properties/Property[@name='ConcertPitch']/Pitch/Accidental") or ""
            octv = int(nt.findtext("Properties/Property[@name='ConcertPitch']/Pitch/Octave"))
            pitches.append((step + acc, octv))
            gp_strings.append(int(nt.findtext("Properties/Property[@name='String']/String")))
        self.assertEqual(pitches, [("A", 3), ("E", 4), ("D", 4), ("E", 4), ("E", 2)])
        self.assertEqual(gp_strings, [3, 3, 2, 1, 0])

    def test_variable_string_tabs_4_5_7_and_standard_staff_disambiguation(self):
        # 1) 独立 5 线标准五线谱（含高音谱号与音符符头，无 TAB 谱号也无品位数字）不得被误判为 5 弦贝斯 TAB
        segs_5_std = [((40.0, 400.0 + i * 7.0), (500.0, 400.0 + i * 7.0), 0.5, (0, 0, 0)) for i in range(5)]
        d_std_only = {
            "segs": segs_5_std,
            "rects": [],
            "fills": [([(120.0, 407.0), (128.0, 407.0), (128.0, 414.0), (120.0, 414.0)], (0, 0, 0))],
            "glyphs": [{"ch": "\ue050", "x": 45.0, "y": 407.0, "size": 14.0}],
        }
        self.assertEqual(tab_groups(d_std_only), [])

        # 2) 5 弦贝斯 TAB（带 TAB 谱号与数字）+ 上方紧邻 5 线标准五线谱：仅识别下方 5 弦 TAB 且正确配对 std_staff
        segs_bass5 = [((40.0, 300.0 + i * 10.0), (500.0, 300.0 + i * 10.0), 0.5, (0, 0, 0)) for i in range(5)]
        segs_bass5_std = [((40.0, 390.0 + i * 6.5), (500.0, 390.0 + i * 6.5), 0.5, (0, 0, 0)) for i in range(5)]
        d_bass5 = {
            "segs": segs_bass5 + segs_bass5_std,
            "rects": [],
            "fills": [],
            "glyphs": [
                {"ch": TAB_CLEF, "x": 45.0, "y": 320.0, "size": 14.0},
                {"ch": "5", "x": 120.0, "y": 298.0, "size": 8.0, "bt": 1},  # 第 5 弦（最底线）
                {"ch": "7", "x": 200.0, "y": 338.0, "size": 8.0, "bt": 2},  # 第 1 弦（最顶线）
            ],
        }
        gs5 = tab_groups(d_bass5)
        self.assertEqual(len(gs5), 1)
        self.assertEqual(len(gs5[0]["ys"]), 5)
        self.assertIsNotNone(standard_staff_above(d_bass5, gs5[0]))
        t5 = collect_tab(d_bass5, gs5[0], "I")
        self.assertEqual([(n["string"], n["text"]) for n in sorted(t5["notes"], key=lambda x: x["x"])], [(5, "5"), (1, "7")])

        # 3) 4 弦贝斯 + 7 弦吉他同系统两轨检测与弦号映射
        segs_4 = [((40.0, 500.0 + i * 9.0), (500.0, 500.0 + i * 9.0), 0.5, (0, 0, 0)) for i in range(4)]
        segs_7 = [((40.0, 580.0 + i * 9.0), (500.0, 580.0 + i * 9.0), 0.5, (0, 0, 0)) for i in range(7)]
        d_mix = {
            "segs": segs_4 + segs_7 + [((40.0, 500.0), (40.0, 634.0), 0.8, (0, 0, 0)), ((500.0, 500.0), (500.0, 634.0), 0.8, (0, 0, 0))],
            "rects": [],
            "fills": [],
            "glyphs": [
                {"ch": "3", "x": 120.0, "y": 498.0, "size": 8.0, "bt": 1},  # 4 弦最底线 -> string 4
                {"ch": "0", "x": 120.0, "y": 578.0, "size": 8.0, "bt": 2},  # 7 弦最底线 -> string 7
                {"ch": "1", "x": 200.0, "y": 632.0, "size": 8.0, "bt": 3},  # 7 弦最顶线 -> string 1
                {"ch": "2", "x": 201.0, "y": 632.0, "size": 8.0, "bt": 3},
            ],
        }
        sys_mix = group_systems(d_mix, track_count=2)
        self.assertEqual(len(sys_mix), 1)
        self.assertEqual([len(t["ys"]) for t in sys_mix[0]], [7, 4])
        t_g7 = collect_tab(d_mix, sys_mix[0][0], "I")
        t_b4 = collect_tab(d_mix, sys_mix[0][1], "II")
        self.assertEqual([(n["string"], n["text"]) for n in sorted(t_g7["notes"], key=lambda x: x["x"])], [(7, "0"), (1, "12")])
        self.assertEqual([(n["string"], n["text"]) for n in t_b4["notes"]], [(4, "3")])

    def test_paired_standard_system_disambiguates_half_dead_x_vs_quarter_dead_x(self):
        space = 9.66
        s_sp = 6.44
        tab_ys = [210.0 + i * space for i in range(6)]
        std_ys = [296.3 + i * s_sp for i in range(5)]
        s_lo = std_ys[0]

        def cross_x(x, y):
            w, h, t = 1.16 * s_sp, 1.0 * s_sp, 0.18 * s_sp
            cx, cy = x + w / 2.0, y + h / 2.0
            return ([
                (x, y + t), (cx - t, cy), (x, y + h - t), (x + t, y + h),
                (cx, cy + t), (x + w - t, y + h), (x + w, y + h - t), (cx + t, cy),
                (x + w, y + t), (x + w - t, y), (cx, cy - t), (x + t, y),
            ], (0, 0, 0))

        def diamond(x, y):
            return ([(x, y + 0.5 * s_sp), (x + 0.59 * s_sp, y + s_sp),
                     (x + 1.18 * s_sp, y + 0.5 * s_sp), (x + 0.59 * s_sp, y)], (0, 0, 0))

        # Bar 1 [40, 260]: 二分实音 (2.0) + 无符杠双 X 制音（应升格为 2.0 补满 4.0）
        # Bar 2 [260, 480]: 附点二分实音 (3.0) + 无符杠双 X 制音（已满 4.0，保持 1.0）
        fills = [
            # Bar 1: 空心二分符头 + X 制音
            diamond(60.0, s_lo + 2.0 * s_sp),
            ([(62.0, s_lo + 2.2 * s_sp), (64.0, s_lo + 2.75 * s_sp),
              (66.0, s_lo + 2.2 * s_sp), (64.0, s_lo + 2.25 * s_sp)], (0, 0, 0)),
            cross_x(160.0, s_lo - 1.5 * s_sp),
            cross_x(160.0, s_lo - 2.5 * s_sp),
            # Bar 2: 空心附点二分符头 + X 制音
            diamond(280.0, s_lo + 2.0 * s_sp),
            ([(282.0, s_lo + 2.2 * s_sp), (284.0, s_lo + 2.75 * s_sp),
              (286.0, s_lo + 2.2 * s_sp), (284.0, s_lo + 2.25 * s_sp)], (0, 0, 0)),
            ([(290.0, s_lo + 2.35 * s_sp), (292.0, s_lo + 2.35 * s_sp),
              (292.0, s_lo + 2.65 * s_sp), (290.0, s_lo + 2.65 * s_sp)], (0, 0, 0)),
            cross_x(400.0, s_lo - 1.5 * s_sp),
        ]
        segs = [
            ((60.0, s_lo - 0.5 * s_sp), (60.0, s_lo + 2.5 * s_sp), 0.7, (0, 0, 0)),
            ((167.4, s_lo - 2.0 * s_sp), (167.4, s_lo + 1.5 * s_sp), 0.7, (0, 0, 0)),
            ((280.0, s_lo - 0.5 * s_sp), (280.0, s_lo + 2.5 * s_sp), 0.7, (0, 0, 0)),
            ((407.4, s_lo - 1.0 * s_sp), (407.4, s_lo + 2.5 * s_sp), 0.7, (0, 0, 0)),
        ]
        notes = [
            {"x": 63.0, "string": 2, "text": "9", "ghost": False},
            {"x": 163.0, "string": 5, "text": "0", "ghost": False, "dead": True},
            {"x": 163.0, "string": 6, "text": "0", "ghost": False, "dead": True},
            {"x": 283.0, "string": 2, "text": "11", "ghost": False},
            {"x": 403.0, "string": 6, "text": "0", "ghost": False, "dead": True},
        ]
        tab = {"ys": tab_ys, "x0": 40.0, "x1": 480.0, "notes": notes, "stems": []}
        std_staff = {"ys": std_ys, "x0": 40.0, "x1": 480.0, "space": s_sp}
        page = {"fills": fills, "segs": segs, "glyphs": [], "beziers": [], "rects": []}
        res = read_paired_standard_system(page, tab, std_staff, [40.0, 260.0, 480.0], (4, 4), {})
        self.assertEqual([b["dur"] for b in res[0][1]], [2.0, 2.0])
        self.assertEqual([b["dur"] for b in res[1][1]], [3.0, 1.0])

    def test_paired_standard_system_closed_32nd_flags_arpeggio_arrows_and_no_false_vibrato(self):
        space = 6.38
        s_sp = 4.26
        tab_ys = [266.5 + i * space for i in range(6)]
        std_ys = [325.1 + i * s_sp for i in range(5)]
        s_lo = std_ys[0]

        def box(x0, y0, x1, y1):
            return ([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], (0, 0, 0))

        def diamond(x0, y0, w_sp, h_sp):
            w, h = w_sp * s_sp, h_sp * s_sp
            return ([(x0, y0 + 0.5 * h), (x0 + 0.5 * w, y0 + h), (x0 + w, y0 + 0.5 * h), (x0 + 0.5 * w, y0)], (0, 0, 0))

        # 构造附点二分空心和弦 + 下加线空心内孔（落在 TAB 顶线正上方区间，但属于符头而非颤音）
        # + 附点八分休止 + 32 分休止 + 带 2 个内孔的 32 分三旗符尾 + 左侧竖直扫弦波浪线与向下箭头
        fills = [
            # 附点二分空心符头（高音与低音，低音位于 TAB 顶线正上方）
            diamond(70.0, s_lo + 2.0 * s_sp, 1.18, 1.0),
            diamond(70.5, s_lo + 2.15 * s_sp, 0.93, 0.68),
            diamond(70.0, tab_ys[-1] + 5.0 * space / 6.0, 1.18, 1.0),
            diamond(70.5, tab_ys[-1] + 5.0 * space / 6.0 + 0.15 * s_sp, 0.93, 0.68),
            box(76.2, s_lo + 2.3 * s_sp, 76.2 + 0.39 * s_sp, s_lo + 2.3 * s_sp + 0.39 * s_sp),
            # 附点八分休止 + 32 分休止
            box(137.6, s_lo + 1.0 * s_sp, 137.6 + 0.99 * s_sp, s_lo + 2.69 * s_sp),
            box(142.9, s_lo + 2.3 * s_sp, 142.9 + 0.39 * s_sp, s_lo + 2.69 * s_sp),
            box(170.3, s_lo, 170.3 + 1.44 * s_sp, s_lo + 3.72 * s_sp),
            # 末尾十六分音符位置 x=186 的实心符头 + 右侧带 2 个内孔的 32 分三旗符尾（h=3.86*s_sp）
            box(185.5, s_lo + 2.0 * s_sp, 185.5 + 1.18 * s_sp, s_lo + 3.0 * s_sp),
            (
                [
                    (190.3, s_lo + 4.48 * s_sp),
                    (190.3 + 1.04 * s_sp, s_lo + 4.65 * s_sp),
                    (190.3 + 0.50 * s_sp, s_lo + 6.40 * s_sp),
                    (190.3 + 1.04 * s_sp, s_lo + 8.34 * s_sp),
                    (190.3, s_lo + 8.34 * s_sp),
                ],
                (0, 0, 0),
            ),
            # 两个闭合旗孔（高度 ~0.9*s_sp，使外轮廓扣除内孔后净实心率 < 0.52）
            box(190.4, s_lo + 4.70 * s_sp, 190.4 + 0.72 * s_sp, s_lo + 5.60 * s_sp),
            box(190.4, s_lo + 6.90 * s_sp, 190.4 + 0.72 * s_sp, s_lo + 7.80 * s_sp),
            # 扫弦波浪线链（5 段）+ 下方箭头（不得被误识别为休止符/符头/颤音）
            *[
                box(180.2, s_lo + (k * 1.0 - 2.3) * s_sp, 180.2 + 0.48 * s_sp, s_lo + (k * 1.0 - 1.0) * s_sp)
                for k in range(5)
            ],
            ([(178.8, s_lo - 2.3 * s_sp), (182.9, s_lo - 2.3 * s_sp), (180.8, s_lo - 4.5 * s_sp)], (0, 0, 0)),
        ]
        segs = [
            ((74.9, s_lo - 0.5 * s_sp), (74.9, s_lo + 3.0 * s_sp), 0.7, (0, 0, 0)),
            ((190.3, s_lo + 2.5 * s_sp), (190.3, s_lo + 8.34 * s_sp), 0.7, (0, 0, 0)),
        ]
        notes = [
            {"x": 72.0, "string": 2, "text": "1", "ghost": False},
            {"x": 188.0, "string": 1, "text": "0", "ghost": False},
        ]
        tab = {"ys": tab_ys, "x0": 28.3, "x1": 210.0, "notes": notes, "stems": []}
        std_staff = {"ys": std_ys, "x0": 28.3, "x1": 210.0, "space": s_sp}
        page = {"fills": fills, "segs": segs, "glyphs": [], "beziers": [], "rects": []}
        res = read_paired_standard_system(page, tab, std_staff, [28.3, 210.0], (4, 4), {})
        self.assertEqual([b["dur"] for b in res[0][1]], [3.0, 0.75, 0.125, 0.125])
        self.assertFalse(any(n.get("vibrato") for b in res[0][1] for n in b["notes"]))
