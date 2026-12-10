"""SMuFL 字形 TAB、纯轮廓 TAB、推弦与节奏/奏法单元测试。"""
import tempfile
import unittest
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from pdf2gp.gpif import Builder, meter_quarters
from pdf2gp.layout import tab_groups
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
    staff_stems,
)
from pdf2gp.rebuild import (
    VALID_DURS,
    beats_for_measure,
    build,
    fill_durations,
    parse_string_notes,
    pm_notes,
)


def glyph(ch, x, y):
    return {"ch": ch, "x": x, "y": y, "size": 7}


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

    def test_pm_notes_high_vertical_offset_and_ceiling_guard(self):
        space = 9.66
        ys = [266.5 + i * space for i in range(6)]
        top = ys[-1]
        # 1) 被高音 P P 推升至 top + 2.83*space 的 P.M. 及其延续线应覆盖全部左段音符
        pm_y = top + 2.83 * space
        line_y = pm_y + 0.36 * space
        t = {
            "ys": ys, "x0": 42.9, "x1": 884.0,
            "notes": [
                {"x": 115.0, "string": 2, "text": "5"},
                {"x": 490.0, "string": 1, "text": "7"},
                {"x": 730.0, "string": 1, "text": "5"},
            ],
        }
        d = {
            "glyphs": [
                {"ch": "P", "x": 105.0, "y": pm_y, "size": 10.0},
                {"ch": "M", "x": 114.3, "y": pm_y, "size": 10.0},
                # 高于 y_ceiling (配对五线谱或上轨底线) 的 P.M. 不得串扰当前轨
                {"ch": "P", "x": 715.0, "y": top + 5.2 * space, "size": 10.0},
                {"ch": "M", "x": 724.0, "y": top + 5.2 * space, "size": 10.0},
            ],
            "segs": [((131.4, line_y), (719.4, line_y), 0.7, (0, 0, 0))],
        }
        pm_notes(d, t, y_ceiling=top + 5.0 * space)
        self.assertEqual([bool(n.get("pm")) for n in t["notes"]], [True, True, False])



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
