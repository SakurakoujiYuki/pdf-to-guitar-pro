import tempfile
import unittest
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from pdf2gp.gpif import Builder, beat_quarters, meter_quarters
from pdf2gp.layout import group_systems, staff_label, standard_staff_above, tab_groups
from pdf2gp.notation import (
    DOWN,
    TAB_CLEF,
    UP,
    annotate_top_staff,
    apply_bends,
    bend_amount,
    outlined_arrows,
    parse_bend_amount,
    printed_system,
    read_glyph_system,
    read_paired_standard_system,
    staff_stems,
    staff_tempos,
    staff_time_signatures,
)
from pdf2gp.rebuild import VALID_DURS, beats_for_measure, build, collect_tab, fill_durations, line_glyphs, parse_string_notes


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


class PrintedNotationTest(unittest.TestCase):
    def test_beams_and_hidden_tie_are_read_independently_of_spacing(self):
        tab = {"ys": list(range(100, 131, 6)), "x0": 10, "x1": 110,
               "notes": [{"x": x, "string": 6, "text": "5"} for x in [21, 71, 99]]}
        black = (0, 0, 0)
        segments = [((x, 85), (x, 101), 0.5, black) for x in [21, 31, 71, 99]]
        page = {"rects": [(109, 100, 1, 30, black)], "segs": segments, "fills": [
            ([(20.8, 85), (31.2, 85), (31.2, 87), (20.8, 87), (20.8, 85)], black),
            ([(23, 100), (28, 100), (23, 100)], black)]}
        # Short stem at the last chord denotes a half note.
        page["segs"][-1] = ((99, 85), (99, 91), .5, black)
        [(meter, beats)] = printed_system(page, tab, [10, 110], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual([b["dur"] for b in beats], [.5, .5, 1, 2])
        self.assertTrue(beats[0]["notes"][0]["tie_origin"])
        self.assertTrue(beats[1]["notes"][0]["tie_dest"])

    def test_short_staff_with_end_bar(self):
        black = (0, 0, 0)
        page = {"rects": [(90, 100, 1, 30, black)],
                "segs": [((20, y), (91, y), .5, black) for y in range(100, 131, 6)]}
        self.assertEqual(len(tab_groups(page)), 1)

    def test_touch_fret_is_not_a_separate_note(self):
        run = [{"ch": ch, "x": x} for ch, x in zip("7<19>", [10, 15, 18, 21, 24])]
        [note] = parse_string_notes(run)
        self.assertEqual((note["text"], note["harmonic_fret"]), ("7", 12))

    def test_scaled_staff_four_point_beam_and_double_digit_frets(self):
        # 1.5x 缩放版面 (space = 9.6): 4 顶点非闭合填充矩形符杠 + 两位数品位拼接 + 填充矩形小节线
        space = 9.6
        ys = [100.0 + i * space for i in range(6)]
        # 两位数品位 "12" 与相邻单音 "7"
        glyphs = [
            {"ch": "1", "x": 30.0, "y": ys[1] - 3.6, "size": 10.6},
            {"ch": "2", "x": 35.9, "y": ys[1] - 3.6, "size": 10.6},
            {"ch": "7", "x": 52.0, "y": ys[1] - 3.6, "size": 10.6},
        ]
        notes = parse_string_notes(glyphs, space=space)
        self.assertEqual([n["text"] for n in notes], ["12", "7"])
        notes[0]["string"] = 5
        notes[1]["string"] = 5

        black = (0, 0, 0)
        tab = {"ys": ys, "x0": 20.0, "x1": 220.0, "notes": notes}
        # 4 顶点符杠覆盖前两拍（八分音符），第 3/4 拍无符杠（四分、二分）
        stems = [
            ((33.0, ys[0] - 2.5 * space), (33.0, ys[0] + 0.3 * space), 0.77, black),
            ((52.0, ys[0] - 2.5 * space), (52.0, ys[0] + 0.3 * space), 0.77, black),
        ]
        beam_4pts = [(32.8, ys[0] - 2.5 * space), (52.2, ys[0] - 2.5 * space),
                     (52.2, ys[0] - 2.2 * space), (32.8, ys[0] - 2.2 * space)]
        # 填充矩形小节线也应能定位短谱表
        bar_rect = (219.0, ys[0], 1.0, 5 * space, black)
        h_segs = [((20.0, y), (219.5, y), 0.3, black) for y in ys]
        page = {"rects": [bar_rect], "segs": h_segs + stems, "fills": [(beam_4pts, black)]}
        self.assertEqual(len(tab_groups(page)), 1)
        [(meter, beats)] = printed_system(page, tab, [20.0, 220.0], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual([b["dur"] for b in beats], [0.5, 0.5])
        self.assertEqual([b["notes"][0]["text"] for b in beats], ["12", "7"])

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

    def test_diagonal_slide_marks_only_the_adjacent_string(self):
        tab = {"ys": list(range(100, 131, 6)), "x0": 10, "x1": 110,
               "notes": [{"x": 21, "string": string, "text": "12"} for string in (1, 2)]}
        page = {"fills": [], "segs": [((27, 126), (31, 122), .75, (0, 0, 0))]}
        [(meter, [beat])] = printed_system(page, tab, [10, 110], 4, {})
        self.assertEqual([n.get("slide") for n in beat["notes"]], [None, 4])

    def test_muted_frets_follow_the_previous_chord_until_a_rest(self):
        tab = {"ys": list(range(100, 131, 6)), "x0": 10, "x1": 310,
               "notes": [{"x": x, "string": 3, "text": "0", "dead": True} for x in (50, 250)]}
        previous = {3: {"string": 3, "text": "9"}}
        bars = printed_system({"fills": [], "segs": []}, tab, [10, 110, 210, 310], 4, previous)
        self.assertEqual([b[1][0]["notes"][0]["text"] for b in (bars[0], bars[2])], ["9", "0"])

    def test_dense_two_digit_frets_do_not_merge_across_bt_blocks(self):
        # 紧邻的两位数品位若来自不同 PDF BT 文本块，严禁粘连成 1312 / 1010
        space = 9.6
        glyphs = [
            {"ch": "1", "x": 100.0, "y": 140.0, "size": 10.6, "bt": 1},
            {"ch": "3", "x": 105.9, "y": 140.0, "size": 10.6, "bt": 1},
            {"ch": "1", "x": 113.4, "y": 140.0, "size": 10.6, "bt": 2},
            {"ch": "2", "x": 119.3, "y": 140.0, "size": 10.6, "bt": 2},
            {"ch": "1", "x": 126.2, "y": 140.0, "size": 10.6, "bt": 3},
            {"ch": "0", "x": 132.1, "y": 140.0, "size": 10.6, "bt": 3},
        ]
        notes = parse_string_notes(glyphs, space=space)
        self.assertEqual([n["text"] for n in notes], ["13", "12", "10"])

    def test_bezier_offset_arcs_reconstruct_syncopated_ties_and_hopo(self):
        space = 9.6
        ys = [100.0 + i * space for i in range(6)]
        black = (0, 0, 0)
        # Bar 1: 第1拍(40)与第2拍(60)由向上偏移弧线连成P勾弦；第2拍(60)同时以偏移弧线延音到空符干(80)
        notes = [
            {"x": 40.0, "string": 1, "text": "13"},
            {"x": 60.0, "string": 1, "text": "12"},
            {"x": 60.0, "string": 6, "text": "5"},
            {"x": 100.0, "string": 6, "text": "5"},
        ]
        tab = {"ys": ys, "x0": 20.0, "x1": 140.0, "notes": notes}
        stems = [
            ((x, ys[0] - 2.5 * space), (x, ys[0] + 0.3 * space), 0.77, black)
            for x in (40.0, 60.0, 80.0, 100.0)
        ]
        # 1弦上方 +0.4*sp 向上凸弧(13->12)、1弦上方 +0.58*sp 延音弧(60->80)、6弦下方 -0.58*sp 向下凸弧(60->80)
        beziers = [
            ((40.0, ys[5] + 0.4 * space), (50.0, ys[5] + 1.2 * space), (50.0, ys[5] + 1.2 * space), (60.0, ys[5] + 0.4 * space)),
            ((60.0, ys[5] + 0.58 * space), (70.0, ys[5] + 1.28 * space), (70.0, ys[5] + 1.28 * space), (80.0, ys[5] + 0.58 * space)),
            ((60.0, ys[0] - 0.58 * space), (70.0, ys[0] - 1.28 * space), (70.0, ys[0] - 1.28 * space), (80.0, ys[0] - 0.58 * space)),
        ]
        page = {"fills": [], "segs": stems, "beziers": beziers}
        [(meter, beats)] = printed_system(page, tab, [20.0, 140.0], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual([b["dur"] for b in beats], [1, 1, 1, 1])
        # 第1拍1弦13->第2拍1弦12 识别为勾弦
        self.assertTrue(beats[0]["notes"][0]["hopo_origin"])
        self.assertTrue(beats[1]["notes"][0]["hopo_dest"])
        # 第3拍空符干(x=80)重建出1弦12与6弦5的延音目标音符
        self.assertEqual({(n["string"], n["text"]) for n in beats[2]["notes"]}, {(1, "12"), (6, "5")})
        self.assertTrue(all(n["tie_dest"] for n in beats[2]["notes"]))

    def test_shift_slides_across_adjacent_and_barline_notes(self):
        space = 9.6
        ys = [100.0 + i * space for i in range(6)]
        notes = [
            {"x": 40.0, "string": 3, "text": "9"},
            {"x": 85.0, "string": 3, "text": "5"},
        ]
        tab = {"ys": ys, "x0": 20.0, "x1": 120.0, "notes": notes}
        # 跨越较宽间距（如跨小节）的斜线滑音，两边均有同弦音符 -> slide=1
        seg = ((46.0, ys[3] + 0.24 * space), (74.0, ys[3] - 0.24 * space), 1.0, (0, 0, 0))
        [(meter, beats)] = printed_system({"fills": [], "segs": [seg]}, tab, [20.0, 120.0], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual(beats[0]["notes"][0]["slide"], 1)
        self.assertNotIn("slide", beats[1]["notes"][0])

    def test_three_note_slur_chain_legato_slide_and_short_16th_beam(self):
        space = 9.6
        ys = [100.0 + i * space for i in range(6)]
        black = (0, 0, 0)
        # Bar: X(八分) + 0-1(短16分符杠宽0.8*space) + 0(八分, 与0-1构成三音H-P链) + 3/5(斜线+圆弧=连音滑音slide=2)
        notes = [
            {"x": 40.0, "string": 5, "text": "0", "dead": True},
            {"x": 52.0, "string": 1, "text": "0"},
            {"x": 60.0, "string": 1, "text": "1"},
            {"x": 68.0, "string": 1, "text": "0"},
            {"x": 85.0, "string": 3, "text": "3"},
            {"x": 100.0, "string": 3, "text": "5"},
        ]
        tab = {"ys": ys, "x0": 20.0, "x1": 140.0, "notes": notes}
        stems = [
            ((x, ys[0] - 2.5 * space), (x, ys[0] + 0.3 * space), 0.77, black)
            for x in (40.0, 52.0, 60.0, 68.0, 85.0, 100.0)
        ]
        # 主8分符杠(40..68) + 短16分次级符杠(52..60, 宽0.83*space) + 主8分符杠(85..100) + 较短噪音(宽0.45*space, 不应被当成符杠或附点)
        beam_main_1 = [(39.8, ys[0] - 2.5 * space), (68.2, ys[0] - 2.5 * space),
                       (68.2, ys[0] - 2.2 * space), (39.8, ys[0] - 2.2 * space)]
        beam_16th = [(51.8, ys[0] - 2.0 * space), (60.2, ys[0] - 2.0 * space),
                     (60.2, ys[0] - 1.7 * space), (51.8, ys[0] - 1.7 * space)]
        beam_main_2 = [(84.8, ys[0] - 2.5 * space), (100.2, ys[0] - 2.5 * space),
                       (100.2, ys[0] - 2.2 * space), (84.8, ys[0] - 2.2 * space)]
        short_noise = [(68.0, ys[0] - 2.0 * space), (68.0 + 0.45 * space, ys[0] - 2.0 * space),
                       (68.0 + 0.45 * space, ys[0] - 1.75 * space), (68.0, ys[0] - 1.75 * space)]
        slide_seg = ((90.0, ys[3] - 0.24 * space), (94.0, ys[3] + 0.24 * space), 1.0, black)
        beziers = [
            # 三音 H-P 圆弧覆盖 0 -> 1 -> 0
            ((52.0, ys[5] + 0.4 * space), (60.0, ys[5] + 1.2 * space), (60.0, ys[5] + 1.2 * space), (68.0, ys[5] + 0.4 * space)),
            # 3/5 滑音上的连音圆弧 -> 升级为 slide=2 且不标 hopo
            ((85.0, ys[3] + 0.4 * space), (92.5, ys[3] + 1.1 * space), (92.5, ys[3] + 1.1 * space), (100.0, ys[3] + 0.4 * space)),
        ]
        page = {
            "fills": [(beam_main_1, black), (beam_16th, black), (beam_main_2, black), (short_noise, black)],
            "segs": stems + [slide_seg],
            "beziers": beziers,
        }
        [(meter, beats)] = printed_system(page, tab, [20.0, 140.0], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual([b["dur"] for b in beats], [0.5, 0.25, 0.25, 0.5, 0.5, 0.5])
        # 三音 0-1-0 构成 H-P 链，首尾同品不标 Tie
        self.assertTrue(beats[1]["notes"][0]["hopo_origin"])
        self.assertTrue(beats[2]["notes"][0]["hopo_dest"])
        self.assertTrue(beats[2]["notes"][0]["hopo_origin"])
        self.assertTrue(beats[3]["notes"][0]["hopo_dest"])
        self.assertFalse(beats[1]["notes"][0].get("tie_origin"))
        self.assertFalse(beats[3]["notes"][0].get("tie_dest"))
        # 3/5 为连音滑音 slide=2 且无多余 hopo
        self.assertEqual(beats[4]["notes"][0]["slide"], 2)
        self.assertFalse(beats[4]["notes"][0].get("hopo_origin"))
        self.assertFalse(beats[5]["notes"][0].get("hopo_dest"))

    def test_natural_harmonic_and_dotted_quarter_rest(self):
        run = [{"ch": ch, "x": x, "size": 10.6} for ch, x in zip("<7>", [30.0, 36.0, 42.0])]
        [note] = parse_string_notes(run, space=9.6)
        self.assertEqual((note["text"], note["harmonic_type"], note["harmonic_fret"]), ("7", "Natural", 7))

        space = 9.6
        ys = [100.0 + i * space for i in range(6)]
        black = (0, 0, 0)
        note["string"] = 3
        tab = {"ys": ys, "x0": 20.0, "x1": 160.0, "notes": [note]}
        # 2拍二分休止(2.0) + 四分休止符(m.y=2.0, m.h=1.99)带上半部附点(dot.y=3.37) -> 1.5 + 8分泛音(0.5)
        rest_half = [(30.0, ys[0] + 3.0 * space), (37.0, ys[0] + 3.0 * space),
                     (37.0, ys[0] + 3.38 * space), (30.0, ys[0] + 3.38 * space)] + [(30.0, ys[0] + 3.0 * space)] * 5
        rest_quarter = [(80.0, ys[0] + 2.0 * space), (87.0, ys[0] + 2.0 * space),
                        (87.0, ys[0] + 3.99 * space), (80.0, ys[0] + 3.99 * space)] + [(80.0, ys[0] + 2.0 * space)] * 32
        dot_top = [(90.0, ys[0] + 3.37 * space), (92.4, ys[0] + 3.37 * space),
                   (92.4, ys[0] + 3.62 * space), (90.0, ys[0] + 3.62 * space), (90.0, ys[0] + 3.37 * space)]
        stems = [((note["x"], ys[0] - 2.5 * space), (note["x"], ys[0] + 0.3 * space), 0.77, black)]
        # 附八分符尾
        flag = [(note["x"], ys[0] - 2.5 * space), (note["x"] + 0.8 * space, ys[0] - 2.5 * space),
                (note["x"] + 0.8 * space, ys[0] - 0.35 * space), (note["x"], ys[0] - 0.35 * space)] + [(note["x"], ys[0] - 2.5 * space)] * 7
        page = {"fills": [(rest_half, black), (rest_quarter, black), (dot_top, black), (flag, black)], "segs": stems}
        [(meter, beats)] = printed_system(page, tab, [20.0, 160.0], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual([b["dur"] for b in beats], [2, 0.5, 1.5])
        parts = Builder([{"measures": [{"beats": beats}], "tuning": [40, 45, 50, 55, 59, 64]}]).build()
        ns = ET.fromstring("<Notes>" + parts["notes"] + "</Notes>")
        self.assertEqual(ns[0].findtext("Properties/Property[@name='HarmonicType']/HType"), "Natural")
        self.assertEqual(float(ns[0].findtext("Properties/Property[@name='HarmonicFret']/HFret")), 7.0)

    def test_triplet_brackets_pre_bend_and_let_ring_serialization(self):
        space = 9.6
        ys = [100.0 + i * space for i in range(6)]
        black = (0, 0, 0)
        # 1拍四分预推弦(100,100,100) + 3个三连音八分音符(共1拍) + 2拍二分音符(带 let_ring)
        notes = [
            {"x": 40.0, "string": 1, "text": "17"},
            {"x": 65.0, "string": 1, "text": "12"},
            {"x": 80.0, "string": 2, "text": "15"},
            {"x": 95.0, "string": 2, "text": "12"},
            {"x": 115.0, "string": 3, "text": "5", "let_ring": True},
        ]
        tab = {"ys": ys, "x0": 20.0, "x1": 150.0, "notes": notes}
        stems = [
            ((40.0, ys[0] - 2.5 * space), (40.0, ys[0] + 0.3 * space), 0.77, black),
            ((65.0, ys[0] - 2.5 * space), (65.0, ys[0] + 0.3 * space), 0.77, black),
            ((80.0, ys[0] - 2.5 * space), (80.0, ys[0] + 0.3 * space), 0.77, black),
            ((95.0, ys[0] - 2.5 * space), (95.0, ys[0] + 0.3 * space), 0.77, black),
            ((115.0, ys[0] - 2.5 * space), (115.0, ys[0] - 1.5 * space), 0.77, black),
        ]
        beam_tri = [(64.8, ys[0] - 2.5 * space), (95.2, ys[0] - 2.5 * space),
                    (95.2, ys[0] - 2.2 * space), (64.8, ys[0] - 2.2 * space)]
        # 下方分段三连音括弧 + 垂直预推弦直线 + 轮廓箭头
        tri_segs = [
            ((65.0, ys[0] - 3.57 * space), (75.0, ys[0] - 3.57 * space), 1.0, black),
            ((65.0, ys[0] - 3.57 * space), (65.0, ys[0] - 3.23 * space), 1.0, black),
            ((85.0, ys[0] - 3.57 * space), (95.0, ys[0] - 3.57 * space), 1.0, black),
            ((95.0, ys[0] - 3.57 * space), (95.0, ys[0] - 3.23 * space), 1.0, black),
        ]
        prebend_seg = ((40.0, ys[5] + 0.5 * space), (40.0, ys[5] + 1.57 * space), 0.77, black)
        arrow_y = ys[5] + 1.57 * space
        arrow = [
            (40.0, arrow_y + 0.5 * space), (38.2, arrow_y + 0.02 * space), (38.2, arrow_y),
            (38.4, arrow_y), (40.0, arrow_y + 0.08 * space), (41.6, arrow_y),
            (41.8, arrow_y), (41.8, arrow_y + 0.02 * space), (40.0, arrow_y + 0.5 * space),
        ]
        glyphs = [glyph(c, 38.0 + 3.0 * i, arrow_y + 0.9 * space) for i, c in enumerate("full")]
        page = {"fills": [(beam_tri, black), (arrow, black)], "segs": stems + tri_segs + [prebend_seg],
                "glyphs": glyphs, "beziers": []}
        [(meter, beats)] = printed_system(page, tab, [20.0, 150.0], (4, 4), {})
        self.assertEqual(meter, (4, 4))
        self.assertEqual(beats[0]["notes"][0]["bend"], (100, 100, 100))
        self.assertEqual([b.get("tuplet") for b in beats], [None, (3, 2), (3, 2), (3, 2), None])
        parts = Builder([{"measures": [{"beats": beats}], "tuning": [40, 45, 50, 55, 59, 64]}]).build()
        rhythms = ET.fromstring("<Rhythms>" + parts["rhythms"] + "</Rhythms>")
        pt = rhythms.find("Rhythm/PrimaryTuplet")
        self.assertIsNotNone(pt)
        self.assertEqual((pt.attrib["num"], pt.attrib["den"]), ("3", "2"))
        ns = ET.fromstring("<Notes>" + parts["notes"] + "</Notes>")
        self.assertIsNotNone(ns[-1].find("LetRing"))


class BendTest(unittest.TestCase):
    def test_double_stop_release_and_tie_into_next_bar(self):
        ys = [100, 106, 112, 118, 124, 130]
        notes = [{"x": x, "string": s, "text": "12", "ghost": x == 100}
                 for x in (20, 40, 60, 100, 120, 140, 160) for s in (2, 3)]
        tab = {"ys": ys, "x0": 10, "x1": 180, "notes": notes}
        stems = [((x, 85), (x, 95), .5, (0, 0, 0)) for x in (20, 40, 60, 80, 100, 120, 140, 160)]
        page = {"fills": [], "segs": stems,
                "glyphs": [glyph(TAB_CLEF, 12, 116), glyph(UP, 79, 140), glyph(DOWN, 99, 126),
                           *(glyph(c, 77 + 1.8 * i, 146) for i, c in enumerate("full"))],
                "beziers": [((64, y), (69, y), (78, y), (80, 140)) for y in (125.4, 119.4)]
                           + [((60, y), (66, y - 4), (75, y - 4), (80, y)) for y in (124, 118)]
                           + [((80, 143), (89, 143), (98, 143), (100, 129))]}
        bars = read_glyph_system(page, tab, [10, 90, 180], {})
        self.assertEqual([[b["dur"] for b in bar] for bar in bars], [[1] * 4] * 2)
        self.assertEqual([n["bend"] for n in bars[0][2]["notes"]], [(0, 50, 100)] * 2)
        held = bars[0][3]["notes"]
        self.assertEqual({(n["string"], n["bend"]) for n in held}, {(2, (100, 50, 0)), (3, (100, 50, 0))})
        self.assertTrue(all(n["tie_dest"] and n["tie_origin"] for n in held))
        self.assertTrue(all(n["tie_dest"] for n in bars[1][0]["notes"]))
        parts = Builder([{"measures": [{"beats": b} for b in bars], "tuning": [40, 45, 50, 55, 59, 64]}]).build()
        ns = ET.fromstring("<Notes>" + parts["notes"] + "</Notes>")
        bent = [n for n in ns if n.find("Properties/Property[@name='Bended']/Enable") is not None]
        self.assertEqual(len(bent), 4)
        levels = [n.findtext("Properties/Property[@name='BendDestinationValue']/Float") for n in bent]
        self.assertEqual(list(map(float, levels)), [100, 100, 0, 0])

    def test_outlined_half_bend_requires_both_arrow_and_label(self):
        ys = [100, 106, 112, 118, 124, 130]
        arrow = [(50, 143), (48.9, 140.1), (48.9, 140), (49, 140),
                 (50, 140.4), (51, 140), (51.1, 140), (51.1, 140.1), (50, 143)]
        page = {"beziers": [((43, 125.4), (46, 125.4), (49, 125.4), (50, 140))], "fills": []}
        notes = {40: [{"string": 2, "text": "17"}, {"string": 3, "text": "12"}]}
        label = [glyph("½", 48, 146)]
        apply_bends(page, label, notes, ys, 6)
        self.assertNotIn("bend", notes[40][0])
        page["fills"].append((arrow, (0, 0, 0)))
        apply_bends(page, [], notes, ys, 6)
        self.assertNotIn("bend", notes[40][0])
        apply_bends(page, label, notes, ys, 6)
        self.assertEqual(notes[40][0]["bend"], (0, 25, 50))
        self.assertNotIn("bend", notes[40][1])

    def test_slide_from_cue_size_fret_does_not_consume_a_beat(self):
        ys = [100, 106, 112, 118, 124, 130]
        notes = [{"string": 2, "text": text, "x": x} for x, text in
                 [(25, "8"), (45, "10"), (55, "12"), (70, "10"), (85, "12")]]
        tab = {"ys": ys, "x0": 10, "x1": 110, "notes": notes}
        color = (0, 0, 0)
        digits = [dict(glyph("1", n["x"], 122), size=6 if n["x"] == 45 else 7) for n in notes]
        page = {"glyphs": [glyph(TAB_CLEF, 12, 116), *digits, glyph("N", 22, 157),
                           dict(glyph("E", 52, 143), size=8), dict(glyph("\ue260", 57, 144), size=8)],
                "rects": [(20, 155, 10, 9, color)], "beziers": [],
                "segs": [((x, 85), (x, 91 if x == 25 else 95), .5, color) for x in (25, 55, 70, 85)]
                        + [((48, 122.5), (51, 125.5), .7, color)],
                "fills": [([(54.8, 85), (70.2, 85), (70.2, 87), (54.8, 87), (54.8, 85)], color)]}
        [beats] = read_glyph_system(page, tab, [10, 110], {})
        self.assertEqual([b["dur"] for b in beats if not b.get("grace")], [2, .5, .5, 1])
        self.assertTrue(beats[1]["grace"])
        self.assertEqual(beats[1]["notes"][0]["slide"], 1)
        measure = {"x0": 10, "x1": 110, "beats": beats}
        annotate_top_staff(page, tab, [measure])
        xml = Builder([{"measures": [measure], "tuning": [40, 45, 50, 55, 59, 64]}]).build()
        score_beats = ET.fromstring("<Beats>" + xml["beats"] + "</Beats>")
        self.assertEqual(score_beats[1].findtext("GraceNotes"), "BeforeBeat")
        self.assertEqual(score_beats[2].findtext("FreeText"), "E♭")
        self.assertEqual(ET.fromstring(xml["masterbars"]).findtext("Section/Letter"), "N")


class TimeSignatureAndTempoTest(unittest.TestCase):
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

    def test_smufl_16th_32nd_rests_multi_flags_double_dot_and_text_tab_clef(self):
        sp = 6.0
        ys = [100.0 + i * sp for i in range(6)]
        black = (0, 0, 0)
        # 使用竖排 T/A/B 文字谱号 + 复附点四分(1.75) + 16分休止(0.25) + 朝上双旗16分(0.25)
        # + 朝下三旗32分(0.125) + 32分休止(0.125) + 附点四分(1.5) = 4.0
        notes = [
            {"x": 40.0, "string": 1, "text": "12"},
            {"x": 110.0, "string": 2, "text": "10"},
            {"x": 135.0, "string": 3, "text": "9"},
            {"x": 180.0, "string": 4, "text": "7"},
        ]
        tab = {"ys": ys, "x0": 10.0, "x1": 240.0, "notes": notes}
        stems = [
            ((40.0, ys[0] - 2.5 * sp), (40.0, ys[0] + 0.3 * sp), 0.5, black),
            ((110.0, ys[0] - 2.5 * sp), (110.0, ys[0] + 0.3 * sp), 0.5, black),
            ((135.0, ys[0] - 2.5 * sp), (135.0, ys[0] + 0.3 * sp), 0.5, black),
            ((180.0, ys[0] - 2.5 * sp), (180.0, ys[0] + 0.3 * sp), 0.5, black),
        ]
        glyphs = [
            glyph("T", 14.0, ys[4]), glyph("A", 14.0, ys[2] + 2.0), glyph("B", 14.0, ys[0] + 2.0),
            # 复附点
            glyph("\ue1e7", 43.0, ys[0] - 2.0 * sp), glyph("\ue1e7", 46.0, ys[0] - 2.0 * sp),
            # 16分休止 \ue4e7
            glyph("\ue4e7", 80.0, ys[2]),
            # 朝上双旗 \ue242 (16th)
            glyph("\ue242", 110.0, ys[0] - 2.5 * sp),
            # 朝下三旗 \ue245 (32nd)
            glyph("\ue245", 135.0, ys[0] - 2.5 * sp),
            # 32分休止 \ue4e8
            glyph("\ue4e8", 158.0, ys[2]),
            # 附点四分
            glyph("\ue1e7", 183.0, ys[0] - 2.0 * sp),
        ]
        page = {"glyphs": glyphs, "segs": stems, "fills": [], "beziers": [], "rects": []}
        [beats] = read_glyph_system(page, tab, [10.0, 240.0], {})
        self.assertEqual([b["dur"] for b in beats], [1.75, 0.25, 0.25, 0.125, 0.125, 1.5])

        # 验证 32 分附点 (0.1875) GPIF 序列化
        xml = Builder([{"measures": [{"beats": [
            {"dur": 0.1875, "notes": [{"string": 1, "text": "5"}]},
            {"dur": 0.8125 if False else 0.3125 if False else 0.125, "notes": []},
            {"dur": 0.1875, "notes": []},
            {"dur": 0.5, "notes": []},
            {"dur": 3.0, "notes": []},
        ]}], "tuning": [40, 45, 50, 55, 59, 64]}]).build()
        rhythms = ET.fromstring("<Rhythms>" + xml["rhythms"] + "</Rhythms>")
        r0 = rhythms.find("Rhythm")
        self.assertEqual(r0.findtext("NoteValue"), "32nd")
        self.assertEqual(r0.find("AugmentationDot").attrib["count"], "1")

        # 带有矢量轮廓休止符的 T/A/B 非 SMuFL 谱表不应被 read_glyph_system 抢先拦截
        rest_quarter_fill = (
            [(75.0, ys[0] + 2.0 * sp), (79.5, ys[0] + 2.0 * sp),
             (79.5, ys[0] + 3.98 * sp), (75.0, ys[0] + 3.98 * sp), (75.0, ys[0] + 2.0 * sp)],
            black,
        )
        outlined_page = {
            "glyphs": [glyph("T", 14.0, ys[4]), glyph("A", 14.0, ys[2] + 2.0), glyph("B", 14.0, ys[0] + 2.0)],
            "segs": [],
            "fills": [rest_quarter_fill],
            "beziers": [],
        }
        self.assertIsNone(read_glyph_system(outlined_page, tab, [10.0, 240.0], {}))

    def test_bend_amount_compound_and_high_frets(self):
        for text, expected in [
            ("full", 100), ("Full", 100), ("1/2", 50), ("3/4", 75),
            ("1½", 150), ("1 1/2", 150), ("1.5", 150), ("2", 200),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse_bend_amount(text), expected)

        # 大写 "Full" 与纯数字 "1.5" 也能触发 apply_bends
        ys = [100, 106, 112, 118, 124, 130]
        for label_text, exp_amt in [("Full", 100), ("1.5", 150)]:
            page = {
                "beziers": [((43, 125.4), (46, 125.4), (49, 125.4), (50, 140))],
                "fills": [],
            }
            notes = {40: [{"string": 2, "text": "17"}]}
            glyphs = [glyph(UP, 50, 140)] + [glyph(c, 48 + idx * 1.5, 146) for idx, c in enumerate(label_text)]
            apply_bends(page, glyphs, notes, ys, 6)
            self.assertEqual(notes[40][0]["bend"], (0, exp_amt / 2, exp_amt))

        # 25..27 品两位数合并
        space = 9.6
        run = [
            {"ch": "2", "x": 30.0, "y": 140.0, "size": 10.6, "bt": 1},
            {"ch": "7", "x": 35.9, "y": 140.0, "size": 10.6, "bt": 1},
        ]
        self.assertEqual([n["text"] for n in parse_string_notes(run, space=space)], ["27"])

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

    def test_multi_track_outlined_printed_system(self):
        # 构造双轨轮廓谱（无 SMuFL、无配对五线谱）：第 1 轨全音符，第 2 轨带二分休止+附点四分+八分（总和 4 拍）
        sp = 8.0
        black = (0, 0, 0)
        y1_base, y2_base = 640.0, 520.0
        cmds = [
            f"40.0 {y2_base:.1f} m 40.0 {y1_base + 5 * sp:.1f} l S",
            f"440.0 {y2_base:.1f} m 440.0 {y1_base + 5 * sp:.1f} l S",
        ]
        for y0 in (y1_base, y2_base):
            for s in range(6):
                y = y0 + s * sp
                cmds.append(f"40.0 {y:.1f} m 440.0 {y:.1f} l S")
        # 轨 1 第 1 弦全音符 5
        cmds.append(f"BT /TT1 8 Tf 80.0 {y1_base + 5 * sp - 2.2:.1f} Td (5) Tj ET")
        # 轨 2 二分休止 (y=3.0*sp, h=0.36*sp) + 两个音符 7(1.5拍附点四分) + 9(0.5拍八分符尾)
        cmds.append(f"80.0 {y2_base + 3.0 * sp:.1f} {0.72 * sp:.2f} {0.36 * sp:.2f} re f")
        cmds.append(f"BT /TT1 8 Tf 200.0 {y2_base + 5 * sp - 2.2:.1f} Td (7) Tj ET")
        cmds.append(f"BT /TT1 8 Tf 320.0 {y2_base + 5 * sp - 2.2:.1f} Td (9) Tj ET")
        # 轨 2 符干 + 附点 + 八分符尾
        cmds.append(f"202.0 {y2_base - 2.55 * sp:.2f} m 202.0 {y2_base - 0.5 * sp:.2f} l S")
        cmds.append(f"205.0 {y2_base - 2.0 * sp:.2f} {0.24 * sp:.2f} {0.24 * sp:.2f} re f")
        cmds.append(f"322.0 {y2_base - 2.55 * sp:.2f} m 322.0 {y2_base - 0.5 * sp:.2f} l S")
        cmds.append(f"322.0 {y2_base - 2.55 * sp:.2f} {0.7 * sp:.2f} {2.1 * sp:.2f} re f")

        compressed = zlib.compress("\n".join(cmds).encode("ascii"))
        pdf_bytes = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [4 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Font /Subtype /TrueType /Encoding /WinAnsiEncoding >>\nendobj\n"
            b"4 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /TT1 3 0 R >> >> /Contents 5 0 R >>\nendobj\n"
            b"5 0 obj\n<< /Length " + str(len(compressed)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + compressed + b"\nendstream\nendobj\n"
            b"%%EOF\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "two_track_outlined.pdf"
            pdf_path.write_bytes(pdf_bytes)
            tracks, report = build(pdf_path, 2, False)
            self.assertEqual(report, [])
            self.assertEqual([b["dur"] for b in tracks["II"][0]["beats"]], [2.0, 1.5, 0.5])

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

    def test_triangle_bend_arrows_upward_stems_and_whole_16th_rests(self):
        sp = 8.0
        ys = [100.0 + i * sp for i in range(6)]
        black = (0, 0, 0)
        # 1) 3 顶点纯三角形推弦箭头（向上 & 向下）
        tri_up = [(50.0, 144.0), (48.4, 140.0), (51.6, 140.0), (50.0, 144.0)]
        tri_dn = [(70.0, 140.0), (68.4, 144.0), (71.6, 144.0), (70.0, 140.0)]
        arrows = list(outlined_arrows({"fills": [(tri_up, black), (tri_dn, black)]}, ys, sp))
        self.assertEqual([(a["ch"], round(a["x"], 1)) for a in arrows], [(UP, 50.0), (DOWN, 70.0)])

        # 2) 向上符干、轮廓全休止（6/8 展开）与十六分休止
        stems_up = staff_stems({"segs": [((40.0, ys[5]), (40.0, ys[5] + 2.2 * sp), 0.5, black)]}, ys[0], sp)
        self.assertIn(40.0, stems_up)

        # Bar 1 (6/8): 悬于第4线下方全休止 -> 展开为 [3.0]; Bar 2 (4/4): 二分休止(2.0) + 四分休止(1.0) + 16分休止(0.25) + 附点二分? 用四分+16分
        rest_whole = ([(30.0, ys[0] + 3.6 * sp), (36.0, ys[0] + 3.6 * sp), (36.0, ys[0] + 3.98 * sp), (30.0, ys[0] + 3.98 * sp)], black)
        rest_16th = ([(130.0, ys[0] + 2.0 * sp), (136.0, ys[0] + 2.0 * sp), (136.0, ys[0] + 3.55 * sp), (130.0, ys[0] + 3.55 * sp)], black)
        tab = {"ys": ys, "x0": 10.0, "x1": 210.0, "notes": []}
        bars = printed_system({"fills": [rest_whole, rest_16th], "segs": []}, tab, [10.0, 110.0, 210.0], (6, 8), {})
        self.assertEqual([b["dur"] for b in bars[0][1]], [3.0])
        self.assertEqual([b["dur"] for b in bars[1][1]], [0.25])

    def test_fill_durations_unified_across_meters(self):
        for meter, cases in [((4, 4), (1, 2, 3, 4, 5, 7, 8, 12, 16)), ((3, 4), (1, 2, 3, 4, 6, 12)), ((6, 8), (1, 2, 3, 4, 6, 12))]:
            total = float(meter_quarters(meter))
            for n in cases:
                with self.subTest(meter=meter, n=n):
                    ds = fill_durations(n, total=total)
                    self.assertEqual(len(ds), n)
                    self.assertAlmostEqual(sum(ds), total)
                    self.assertTrue(all(d in VALID_DURS for d in ds))

        # 尾部弱起和弦：靠近末尾（>85% 位置）的两音应为 0.25 拍而非写死 0.5 拍
        beats = beats_for_measure(
            [{"x": 92.0, "string": 1, "text": "5"}, {"x": 96.0, "string": 1, "text": "7"}],
            [{"x": 92.0}, {"x": 96.0}],
            0.0,
            100.0,
            meter=(4, 4),
        )
        self.assertEqual([b["dur"] for b in beats], [3.0, 0.5, 0.25, 0.25])

    def test_bend_amount_preserves_full_label_with_wide_letter_spacing(self):
        space = 6.38
        arrow = {"x": 353.09, "y": 808.41, "ch": UP}
        # 复现 EXPOSE 151 小节字号 7pt、字母间距 4.0pt (> 0.55*space) 时的 "full" 标注
        glyphs_full = [
            {"ch": "f", "x": 349.45, "y": 814.56, "size": 7.0},
            {"ch": "u", "x": 351.45, "y": 814.56, "size": 7.0},
            {"ch": "l", "x": 355.45, "y": 814.56, "size": 7.0},
            {"ch": "l", "x": 357.45, "y": 814.56, "size": 7.0},
        ]
        self.assertEqual(bend_amount(glyphs_full, arrow, space), 100)
        # 带空格混合分数 "1 1/2" 仍保留词间空格并解析为 150
        glyphs_mix = [
            {"ch": "1", "x": 347.0, "y": 814.56, "size": 7.0},
            {"ch": "1", "x": 354.5, "y": 814.56, "size": 7.0},
            {"ch": "/", "x": 358.0, "y": 814.56, "size": 7.0},
            {"ch": "2", "x": 361.5, "y": 814.56, "size": 7.0},
        ]
        self.assertEqual(bend_amount(glyphs_mix, arrow, space), 150)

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

    def test_glyph_system_opening_pickup_auto_pads_rests_and_preserves_ties(self):
        space = 6.4
        tab_ys = [600.0 + i * space for i in range(6)]
        # 构建双小节 SMuFL PDF：Bar 1 弱起 [八分休止, 八分音符 fret=5 并连音至 Bar 2 首拍]；Bar 2 四个四分音符
        cmds = [
            "40.0 600.0 m 40.0 632.0 l S",
            "180.0 600.0 m 180.0 632.0 l S",
            "360.0 600.0 m 360.0 632.0 l S",
        ]
        for s in range(6):
            y = 600.0 + s * space
            cmds.append(f"40.0 {y:.1f} m 360.0 {y:.1f} l S")
        cmds.extend([
            "140.0 584.0 m 140.0 598.0 l S",
            "210.0 584.0 m 210.0 598.0 l S",
            "250.0 584.0 m 250.0 598.0 l S",
            "290.0 584.0 m 290.0 598.0 l S",
            "330.0 584.0 m 330.0 598.0 l S",
        ])
        fy = tab_ys[0] - 2.2
        cmds.extend([
            f"BT /TT1 14 Tf 45.0 {tab_ys[2]:.1f} Td <E06D> Tj ET",
            f"BT /TT1 10 Tf 100.0 {tab_ys[2]:.1f} Td <E4E6> Tj ET",
            f"BT /F1 8 Tf 138.0 {fy:.1f} Td (5) Tj ET",
            "BT /TT1 10 Tf 140.0 583.0 Td <E241> Tj ET",
            f"BT /F1 8 Tf 248.0 {fy:.1f} Td (7) Tj ET",
            f"BT /F1 8 Tf 288.0 {fy:.1f} Td (7) Tj ET",
            f"BT /F1 8 Tf 328.0 {fy:.1f} Td (7) Tj ET",
            # 闭合填充双贝塞尔弧线（不会产生水平线段干扰 6 线识别）
            "140.0 603.0 m 160.0 606.0 190.0 606.0 210.0 603.0 c 190.0 605.0 160.0 605.0 140.0 603.0 c h f",
        ])
        compressed = zlib.compress("\n".join(cmds).encode("ascii"))
        cmap = (
            "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
            "3 beginbfchar\n<E06D> <E06D>\n<E4E6> <E4E6>\n<E241> <E241>\nendbfchar\n"
            "endcmap\n"
        ).encode("ascii")
        cmap_z = zlib.compress(cmap)
        pdf_bytes = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [6 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Font /Subtype /TrueType /Encoding /WinAnsiEncoding >>\nendobj\n"
            b"4 0 obj\n<< /Type /Font /Subtype /Type0 /ToUnicode 5 0 R >>\nendobj\n"
            b"5 0 obj\n<< /Length " + str(len(cmap_z)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + cmap_z + b"\nendstream\nendobj\n"
            b"6 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R /TT1 4 0 R >> >> /Contents 7 0 R >>\nendobj\n"
            b"7 0 obj\n<< /Length " + str(len(compressed)).encode("ascii") + b" /Filter /FlateDecode >>\nstream\n" + compressed + b"\nendstream\nendobj\n"
            b"%%EOF\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "pickup_tie.pdf"
            pdf_path.write_bytes(pdf_bytes)
            tracks, warnings = build(pdf_path, 1, False)
            self.assertEqual(warnings, [])
            b1, b2 = tracks["I"][0]["beats"], tracks["I"][1]["beats"]
            # Bar 1 前置补足 3.0 休止 + 印刷 0.5 休止 + 0.5 音符，并携带 tie_origin
            self.assertEqual([b["dur"] for b in b1], [3.0, 0.5, 0.5])
            self.assertTrue(b1[-1]["notes"][0].get("tie_origin"))
            # Bar 2 首拍继承 ghost 5 品与 tie_dest
            self.assertTrue(b2[0]["notes"][0].get("tie_dest"))
            self.assertEqual(b2[0]["notes"][0]["text"], "5")
