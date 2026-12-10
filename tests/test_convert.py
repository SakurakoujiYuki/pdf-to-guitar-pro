import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pdf2gp.__main__ import resolve_guitar_sound

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
EXAMPLE = EXAMPLES / "two-bars.pdf"


def run_cli(source, output, *options):
    return subprocess.run([sys.executable, "-m", "pdf2gp", source, output, *options],
                          cwd=ROOT, capture_output=True, text=True)


class ConversionTest(unittest.TestCase):
    def test_only_tab_in_full_score_and_each_part(self):
        for tracks in (1, 2):
            with self.subTest(tracks=tracks), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "tab.gp"
                result = run_cli(EXAMPLE, output, "--tracks", str(tracks))
                self.assertEqual(result.returncode, 0, result.stderr)
                with ZipFile(output) as archive, archive.open("Content/PartConfiguration") as part:
                    self.assertEqual(int.from_bytes(part.read(4), "big"), tracks + 1)
                    for size in [tracks] + [1] * tracks:
                        self.assertEqual(part.read(1), b"\x00")
                        self.assertEqual(int.from_bytes(part.read(4), "big"), size)
                        self.assertEqual(list(part.read(size)), [0x02] * size)
                    self.assertEqual(part.read(), b"\x00\x00\x00\x01")

    def test_played_notes_in_bar_order(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "test.gp"
            result = run_cli(EXAMPLE, output, "--title", "练习 & A]]>B", "--tempo", "95")
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                score = ET.fromstring(archive.read("Content/score.gpif"))
            self.assertEqual(score.findtext("Score/Title"), "练习 & A]]>B")
            self.assertEqual(score.findtext("MasterTrack/Automations/Automation/Value"), "95 2")
            self.assertEqual(score.findtext("MasterTrack/Tracks"), "0 1")
            def lookup(tag, id):
                return score.find(f"{tag}s/{tag}[@id='{id}']")
            events = []
            for measure in score.findall("MasterBars/MasterBar"):
                for bar_id in measure.findtext("Bars").split():
                    voice_id, *unused = lookup("Bar", bar_id).findtext("Voices").split()
                    self.assertEqual(unused, ["-1"] * 3)
                    beat = lookup("Beat", lookup("Voice", voice_id).findtext("Beats"))
                    rhythm = lookup("Rhythm", beat.find("Rhythm").get("ref"))
                    note = lookup("Note", beat.findtext("Notes"))
                    events.append((rhythm.findtext("NoteValue"), *[
                        int(note.findtext(f"Properties/Property[@name='{prop}']/{tag}"))
                        for prop, tag in [("String", "String"), ("Fret", "Fret"), ("Midi", "Number")]]))
            self.assertEqual(events, [("Whole", 5, 3, 67), ("Whole", 0, 0, 40),
                                      ("Whole", 4, 5, 64), ("Whole", 1, 2, 47)])

    def test_refuses_overwrite_and_unsupported_input(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing.gp"
            output.write_bytes(b"keep this score")
            self.assertNotEqual(run_cli(EXAMPLE, output).returncode, 0)
            self.assertEqual(output.read_bytes(), b"keep this score")
            invalid = Path(directory) / "invalid.pdf"
            invalid.write_bytes(b"%PDF-1.4\n%%EOF")
            new = Path(directory) / "new.gp"
            self.assertNotEqual(run_cli(invalid, new).returncode, 0)
            self.assertFalse(new.exists())

    def test_scaled_quartz_single_track_examples_end_to_end(self):
        cases = [
            (
                EXAMPLES / "Final Roselia - Louder 吉他.pdf",
                "195",
                "38 45 50 55 59 64",
                "dist.guit.",
                171,
                1529,
                0,
                62,
                15,
                18,
                2,
                0,
                0,
            ),
            (
                EXAMPLES / "Final 滑滑蛋  Yui主音吉他.pdf",
                "180",
                "40 45 50 55 59 64",
                "od.guit.",
                173,
                2334,
                14,
                54,
                12,
                3,
                0,
                45,
                1,
            ),
            (
                EXAMPLES / "Final春日影 吉他.pdf",
                "97",
                "40 45 50 55 59 64",
                "od.guit.",
                141,
                1189,
                0,
                0,
                137,
                12,
                0,
                119,
                0,
            ),
            (
                EXAMPLES / "Lost one的号哭 Final 吉他.pdf",
                "162",
                "40 45 50 55 59 64",
                "dist.guit.",
                144,
                1295,
                0,
                143,
                0,
                196,
                3,
                0,
                0,
            ),
            (
                EXAMPLES / "Final 花の塔 主音吉他.pdf",
                "170",
                "40 45 50 55 59 64",
                "dist.guit.",
                66,
                722,
                0,
                0,
                4,
                4,
                0,
                0,
                0,
            ),
            (
                EXAMPLES / "Final God Knows 主音吉他.pdf",
                "150",
                "40 45 50 55 59 64",
                "od.guit.",
                173,
                1701,
                20,
                219,
                14,
                246,
                0,
                0,
                1,
            ),
        ]
        missing = [c[0].name for c in cases if not c[0].is_file()]
        if missing:
            self.skipTest(f"未入库的本地样例 PDF 不存在，跳过端到端回归：{', '.join(missing)}")
        scores = {}
        for (pdf_path, tempo, tuning_pitches, track_name, exp_bars, exp_notes,
             exp_bends, exp_pms, exp_slides, exp_hopo, exp_nat_harm, exp_letring, exp_tuplets) in cases:
            with self.subTest(pdf=pdf_path.name), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "out.gp"
                tuning_args = tuning_pitches.split()
                result = run_cli(pdf_path, output, "--tracks", "1", "--tempo", tempo, "--tuning", *tuning_args)
                self.assertEqual(result.returncode, 0, result.stderr)
                with ZipFile(output) as archive:
                    self.assertIsNone(archive.testzip())
                    score = ET.fromstring(archive.read("Content/score.gpif"))
                self.assertEqual(score.findtext("Tracks/Track/Name"), track_name)
                self.assertEqual(
                    score.findtext("Tracks/Track/Staves/Staff/Properties/Property[@name='Tuning']/Pitches"),
                    tuning_pitches,
                )
                self.assertEqual(len(score.findall("MasterBars/MasterBar")), exp_bars)
                self.assertEqual(len(score.findall("Notes/Note")), exp_notes)
                self.assertEqual(len(score.findall(".//Property[@name='Bended']/Enable")), exp_bends)
                self.assertEqual(len(score.findall(".//Property[@name='PalmMuted']/Enable")), exp_pms)
                self.assertEqual(len(score.findall(".//Property[@name='Slide']/Flags")), exp_slides)
                self.assertEqual(len(score.findall(".//Property[@name='HopoOrigin']/Enable")), exp_hopo)
                self.assertEqual(
                    sum(1 for e in score.findall(".//Property[@name='HarmonicType']/HType") if e.text == "Natural"),
                    exp_nat_harm,
                )
                self.assertEqual(len(score.findall(".//LetRing")), exp_letring)
                self.assertEqual(len(score.findall(".//PrimaryTuplet")), exp_tuplets)
                scores[pdf_path.name] = score

        # 抽检关键小节：Louder Bar 22 两位数 13->12 勾弦；滑滑蛋 Bar 20 切分延音无误退化
        def bar_beat_frets(score, bar_num):
            nmap = {n.attrib["id"]: int(n.findtext("Properties/Property[@name='Fret']/Fret"))
                    for n in score.findall("Notes/Note")}
            bmap = {b.attrib["id"]: [nmap[nid] for nid in (b.findtext("Notes") or "").split()]
                    for b in score.findall("Beats/Beat")}
            vmap = {v.attrib["id"]: [bmap[bid] for bid in (v.findtext("Beats") or "").split()]
                    for v in score.findall("Voices/Voice")}
            barmap = {b.attrib["id"]: vmap[(b.findtext("Voices") or "").split()[0]]
                      for b in score.findall("Bars/Bar")}
            mb = score.findall("MasterBars/MasterBar")[bar_num - 1]
            return barmap[mb.findtext("Bars").split()[0]]

        def bar_beat_rhythms(score, bar_num):
            rmap = {
                r.attrib["id"]: (
                    r.findtext("NoteValue"),
                    (int(r.find("PrimaryTuplet").attrib["num"]), int(r.find("PrimaryTuplet").attrib["den"]))
                    if r.find("PrimaryTuplet") is not None else None,
                )
                for r in score.findall("Rhythms/Rhythm")
            }
            nmap = {n.attrib["id"]: int(n.findtext("Properties/Property[@name='Fret']/Fret"))
                    for n in score.findall("Notes/Note")}
            bmap = {b.attrib["id"]: (rmap[b.find("Rhythm").attrib["ref"]], [nmap[nid] for nid in (b.findtext("Notes") or "").split()])
                    for b in score.findall("Beats/Beat")}
            vmap = {v.attrib["id"]: [bmap[bid] for bid in (v.findtext("Beats") or "").split()]
                    for v in score.findall("Voices/Voice")}
            barmap = {b.attrib["id"]: vmap[(b.findtext("Voices") or "").split()[0]]
                      for b in score.findall("Bars/Bar")}
            mb = score.findall("MasterBars/MasterBar")[bar_num - 1]
            return barmap[mb.findtext("Bars").split()[0]]

        self.assertEqual(
            bar_beat_frets(scores["Final Roselia - Louder 吉他.pdf"], 22),
            [[10], [13], [12], [10], [13], [12], [10], [13]],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final Roselia - Louder 吉他.pdf"], 29),
            [[0], [2], [3], [2], [3], [5], [5], [5]],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final Roselia - Louder 吉他.pdf"], 33),
            [[3, 5, 5], [0], [1], [0], [1], [3], [0], [3], [2]],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final Roselia - Louder 吉他.pdf"], 65),
            [[0, 2, 2], [], []],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final Roselia - Louder 吉他.pdf"], 137),
            [[], [7, 7], [5, 5, 5]],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final 滑滑蛋  Yui主音吉他.pdf"], 20),
            [[5, 7, 7, 6, 5, 5], [5, 7, 7, 6, 5, 5], [5, 7, 7, 6, 5, 5],
             [5, 7, 7, 6, 5, 5], [5, 5, 6, 7, 7, 5], [5, 7, 7, 6, 5, 5], [5, 7, 7, 6, 5, 5]],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final 滑滑蛋  Yui主音吉他.pdf"], 113),
            [[15], [12], [15], [12], [15], [12], [15], [12]],
        )
        self.assertEqual(
            bar_beat_frets(scores["Final 滑滑蛋  Yui主音吉他.pdf"], 115),
            [[17], [], [17]],
        )
        # 滑滑蛋 Bar 169（0-based index 168）中途降速为 120 BPM
        fuwa_autos = [
            (a.findtext("Bar"), a.findtext("Value"))
            for a in scores["Final 滑滑蛋  Yui主音吉他.pdf"].findall("MasterTrack/Automations/Automation")
        ]
        self.assertEqual(fuwa_autos, [("0", "180 2"), ("168", "120 2")])

        # 春日影 141 小节全部为 6/8 拍，未把和弦指位图混入音符
        haru_times = {
            mb.findtext("Time")
            for mb in scores["Final春日影 吉他.pdf"].findall("MasterBars/MasterBar")
        }
        self.assertEqual(haru_times, {"6/8"})

        # 三首五线谱+六线谱曲谱全部为 4/4，且无误识别拍号或丢音
        for name in (
            "Lost one的号哭 Final 吉他.pdf",
            "Final 花の塔 主音吉他.pdf",
            "Final God Knows 主音吉他.pdf",
        ):
            self.assertEqual(
                {mb.findtext("Time") for mb in scores[name].findall("MasterBars/MasterBar")},
                {"4/4"},
            )

        # 验证真实轨名映射到的吉他音色（Distortion=30 / Overdrive=29）及 Lost one 排练标记
        for name, expected_prog in (
            ("Final Roselia - Louder 吉他.pdf", ("Distortion Guitar", "30")),
            ("Lost one的号哭 Final 吉他.pdf", ("Distortion Guitar", "30")),
            ("Final 花の塔 主音吉他.pdf", ("Distortion Guitar", "30")),
            ("Final 滑滑蛋  Yui主音吉他.pdf", ("Overdrive Guitar", "29")),
            ("Final春日影 吉他.pdf", ("Overdrive Guitar", "29")),
            ("Final God Knows 主音吉他.pdf", ("Overdrive Guitar", "29")),
        ):
            sc = scores[name]
            self.assertEqual(
                (sc.findtext("Tracks/Track/Sounds/Sound/Name"), sc.findtext("Tracks/Track/Sounds/Sound/MIDI/Program")),
                expected_prog,
            )
        lost_sections = [
            (idx + 1, mb.findtext("Section/Letter"))
            for idx, mb in enumerate(scores["Lost one的号哭 Final 吉他.pdf"].findall("MasterBars/MasterBar"))
            if mb.find("Section/Letter") is not None
        ]
        self.assertEqual(
            lost_sections,
            [(20, "A"), (36, "A"), (44, "B"), (52, "C"), (76, "A'"), (84, "B"), (92, "C"), (108, "C'"), (116, "C")],
        )

        # 花の塔 Bar 16-19 节奏（排除配对五线谱向下符干假拦截后精确恢复）
        hana = scores["Final 花の塔 主音吉他.pdf"]
        self.assertEqual(
            bar_beat_rhythms(hana, 16),
            [(("Eighth", None), [6]), (("Eighth", None), [5]), (("Eighth", None), [4]),
             (("Quarter", None), [6]), (("Eighth", None), [5]), (("Eighth", None), [4]), (("Eighth", None), [6])],
        )
        self.assertEqual(
            bar_beat_rhythms(hana, 17),
            [(("Eighth", None), [6]), (("Eighth", None), [5]), (("Eighth", None), [4]),
             (("Quarter", None), [6]), (("Eighth", None), [5]), (("Quarter", None), [4])],
        )
        self.assertEqual(
            bar_beat_rhythms(hana, 18),
            [(("Eighth", None), [6]), (("Eighth", None), [5]), (("Eighth", None), [4]),
             (("Quarter", None), [6]), (("Eighth", None), [5]), (("Eighth", None), [0, 0, 5]),
             (("Eighth", None), [6, 8, 8])],
        )
        self.assertEqual(
            bar_beat_rhythms(hana, 19),
            [(("Eighth", None), []), (("Eighth", None), [6, 8, 8]), (("Eighth", None), []),
             (("Eighth", None), [0, 0, 0]), (("Quarter", None), [11, 13, 13]), (("Quarter", None), [11, 13, 13])],
        )

        # God Knows Bar 8-9 高音加线 16 分三连音完整恢复
        god_knows = scores["Final God Knows 主音吉他.pdf"]
        god_b8 = bar_beat_rhythms(god_knows, 8)
        self.assertEqual(len(god_b8), 24)
        self.assertTrue(all(r == ("16th", (3, 2)) for r, _ in god_b8))
        god_b9 = bar_beat_rhythms(god_knows, 9)
        self.assertEqual(len(god_b9), 22)
        self.assertTrue(all(r == ("16th", (3, 2)) for r, _ in god_b9[:21]))
        self.assertEqual(god_b9[-1], (("Eighth", None), [0, 0]))
        # God Knows Bar 168: X 制音符头不误判为二分音符，保留第 2 拍推弦 + 第 3 拍二分延音 + 第 4 拍制音滑出
        self.assertEqual(
            bar_beat_rhythms(god_knows, 168),
            [(("Eighth", None), [21]), (("Eighth", None), [21]), (("Half", None), [21]), (("Quarter", None), [0, 0])],
        )
        # God Knows Bar 30-32: 高位置 P.M. 与延续线精确覆盖 Bar 30-31 全拍及 Bar 32 前 15 音
        god_nmap = {n.attrib["id"]: n for n in god_knows.findall("Notes/Note")}
        god_bmap = {b.attrib["id"]: (b.findtext("Notes") or "").split() for b in god_knows.findall("Beats/Beat")}
        god_vmap = {v.attrib["id"]: (v.findtext("Beats") or "").split() for v in god_knows.findall("Voices/Voice")}
        god_barmap = {b.attrib["id"]: (b.findtext("Voices") or "").split()[0] for b in god_knows.findall("Bars/Bar")}
        god_mbs = god_knows.findall("MasterBars/MasterBar")

        def bar_pm_flags(bar_num):
            v_id = god_barmap[god_mbs[bar_num - 1].findtext("Bars").split()[0]]
            return [
                god_nmap[nid].find("Properties/Property[@name='PalmMuted']/Enable") is not None
                for bid in god_vmap[v_id]
                for nid in god_bmap[bid]
            ]

        self.assertEqual(bar_pm_flags(30), [True] * 8)
        self.assertEqual(bar_pm_flags(31), [True] * 8)
        self.assertEqual(bar_pm_flags(32), [True] * 15 + [False] * 9)

        # God Knows Bar 83: 二分制音 X 自动消歧为 Half，保住前方 16 分三连音、八分音符与完整 H/P 连音链
        self.assertEqual(
            bar_beat_rhythms(god_knows, 83),
            [(("16th", (3, 2)), [14]), (("16th", (3, 2)), [12]), (("16th", (3, 2)), [11]),
             (("16th", (3, 2)), [14]), (("16th", (3, 2)), [12]), (("16th", (3, 2)), [11]),
             (("Eighth", None), [9]), (("Eighth", None), [11]), (("Half", None), [0, 0])],
        )
        b83_hopos = [
            (
                god_nmap[nid].find("Properties/Property[@name='HopoOrigin']/Enable") is not None,
                god_nmap[nid].find("Properties/Property[@name='HopoDestination']/Enable") is not None,
            )
            for bid in god_vmap[god_barmap[god_mbs[82].findtext("Bars").split()[0]]]
            for nid in god_bmap[bid]
        ]
        self.assertEqual(
            b83_hopos[:8],
            [(True, False), (True, True), (True, True), (True, True), (True, True), (False, True), (True, False), (False, True)],
        )

        # 验证三首配对五线谱曲谱的自动调号识别与中途转调输出
        lost_keys = [
            (mb.findtext("Key/AccidentalCount"), mb.findtext("Key/TransposeAs"))
            for mb in scores["Lost one的号哭 Final 吉他.pdf"].findall("MasterBars/MasterBar")
        ]
        self.assertEqual(set(lost_keys), {("1", "Sharps")})

        hana_mbs = hana.findall("MasterBars/MasterBar")
        self.assertEqual((hana_mbs[0].findtext("Key/AccidentalCount"), hana_mbs[0].findtext("Key/TransposeAs")), ("-4", "Flats"))
        self.assertEqual((hana_mbs[28].findtext("Key/AccidentalCount"), hana_mbs[28].findtext("Key/TransposeAs")), ("3", "Sharps"))

        god_mbs = god_knows.findall("MasterBars/MasterBar")
        self.assertEqual((god_mbs[0].findtext("Key/AccidentalCount"), god_mbs[0].findtext("Key/TransposeAs")), ("4", "Sharps"))
        self.assertEqual((god_mbs[134].findtext("Key/AccidentalCount"), god_mbs[134].findtext("Key/TransposeAs")), ("6", "Sharps"))
        self.assertEqual((god_mbs[170].findtext("Key/AccidentalCount"), god_mbs[170].findtext("Key/TransposeAs")), ("0", "Sharps"))

    def test_three_track_pdf_conversion_and_midi_channels(self):
        # 构造一个 3 轨吉他六线谱 PDF（全音符，各轨不同品位 3 / 5 / 7），验证 --tracks 3 端到端转换
        cmds = []
        y_bases = [660.0, 600.0, 540.0]
        frets = ["3", "5", "7"]
        # 左侧与右端贯通 3 轨的大竖线小节线
        cmds.append("40.0 540.0 m 40.0 692.0 l S")
        cmds.append("540.0 540.0 m 540.0 692.0 l S")
        for y0, fret in zip(y_bases, frets):
            for s in range(6):
                y = y0 + s * 6.4
                cmds.append(f"40.0 {y:.1f} m 540.0 {y:.1f} l S")
            # 第 1 弦 (y0 + 5*6.4) 上印品位数字
            fy = y0 + 5 * 6.4 - 2.2
            cmds.append(f"BT /TT1 8 Tf 120.0 {fy:.1f} Td ({fret}) Tj ET")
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
            src = Path(directory) / "three_tracks.pdf"
            dst = Path(directory) / "three_tracks.gp"
            src.write_bytes(pdf_bytes)
            result = run_cli(src, dst, "--tracks", "3", "--tempo", "128")
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(dst) as archive:
                self.assertIsNone(archive.testzip())
                with archive.open("Content/PartConfiguration") as part:
                    self.assertEqual(int.from_bytes(part.read(4), "big"), 4)
                    for size in (3, 1, 1, 1):
                        self.assertEqual(part.read(1), b"\x00")
                        self.assertEqual(int.from_bytes(part.read(4), "big"), size)
                        self.assertEqual(list(part.read(size)), [0x02] * size)
                score = ET.fromstring(archive.read("Content/score.gpif"))
            self.assertEqual(score.findtext("MasterTrack/Tracks"), "0 1 2")
            midi_conns = [
                (
                    t.findtext("MidiConnection/Port"),
                    t.findtext("MidiConnection/PrimaryChannel"),
                    t.findtext("MidiConnection/SecondaryChannel"),
                )
                for t in score.findall("Tracks/Track")
            ]
            self.assertEqual(midi_conns, [("0", "0", "1"), ("0", "2", "3"), ("0", "4", "5")])
            note_frets = [int(n.findtext("Properties/Property[@name='Fret']/Fret")) for n in score.findall("Notes/Note")]
            self.assertEqual(note_frets, [3, 5, 7])

    def test_mid_score_time_signature_change_in_real_example(self):
        pdf_path = EXAMPLES / "Final 轻音少女(K-ON) - Don't say lazy.pdf"
        if not pdf_path.is_file():
            self.skipTest(f"本地样例不存在：{pdf_path.name}")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "lazy.gp"
            result = run_cli(pdf_path, output, "--tracks", "1", "--tempo", "181")
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                score = ET.fromstring(archive.read("Content/score.gpif"))
            self.assertEqual(len(score.findall("Notes/Note")), 2831)
            times = [mb.findtext("Time") for mb in score.findall("MasterBars/MasterBar")]
            self.assertEqual(len(times), 193)
            self.assertEqual(times[166], "4/4")
            self.assertEqual(times[167], "2/4")
            self.assertEqual(times[168], "4/4")
            autos = [
                (a.findtext("Bar"), a.findtext("Value"))
                for a in score.findall("MasterTrack/Automations/Automation")
            ]
            self.assertEqual(autos, [("0", "181 2")])

    def test_dual_track_expose_and_track2_palm_mute(self):
        pdf_path = EXAMPLES / "EXPOSE 'Burn Out!!!'[Gt1_2].pdf"
        if not pdf_path.is_file():
            self.skipTest(f"本地样例不存在：{pdf_path.name}")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "expose.gp"
            result = run_cli(
                pdf_path, output, "--tracks", "2", "--tempo", "190",
                "--tuning", "36", "43", "48", "53", "57", "62",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                score = ET.fromstring(archive.read("Content/score.gpif"))
            self.assertEqual([t.findtext("Name") for t in score.findall("Tracks/Track")], ["GtⅠ", "GtⅡ"])
            self.assertEqual(len(score.findall("MasterBars/MasterBar")), 223)
            self.assertEqual(len(score.findall("Notes/Note")), 4771)

            nmap = {n.attrib["id"]: n for n in score.findall("Notes/Note")}
            bmap = {b.attrib["id"]: (b.findtext("Notes") or "").split() for b in score.findall("Beats/Beat")}
            vmap = {v.attrib["id"]: (v.findtext("Beats") or "").split() for v in score.findall("Voices/Voice")}
            barmap = {b.attrib["id"]: (b.findtext("Voices") or "").split()[0] for b in score.findall("Bars/Bar")}
            pm_by_track = [0, 0]
            for mb in score.findall("MasterBars/MasterBar"):
                for ti, bar_id in enumerate(mb.findtext("Bars").split()):
                    for bid in vmap[barmap[bar_id]]:
                        for nid in bmap[bid]:
                            if nmap[nid].find("Properties/Property[@name='PalmMuted']/Enable") is not None:
                                pm_by_track[ti] += 1
            self.assertEqual(pm_by_track, [384, 93])

            # EXPOSE Gt1 MasterBar 152（原谱 151 小节）应包含 full (100) 与 1/2 (50) 两处推弦
            mb152 = score.findall("MasterBars/MasterBar")[151]
            gt1_bar152 = mb152.findtext("Bars").split()[0]
            bends_152 = []
            for bid in vmap[barmap[gt1_bar152]]:
                for nid in bmap[bid]:
                    nt = nmap[nid]
                    if nt.find("Properties/Property[@name='Bended']/Enable") is not None:
                        bends_152.append((
                            int(nt.findtext("Properties/Property[@name='Fret']/Fret")),
                            float(nt.findtext("Properties/Property[@name='BendDestinationValue']/Float")),
                        ))
            self.assertEqual(bends_152, [(15, 100.0), (17, 50.0)])
            self.assertEqual(len(score.findall(".//Property[@name='Bended']/Enable")), 8)

            # EXPOSE 开头 Bar 1 弱起八分和弦 0/5/7 应保留并携带跨小节连音至 Bar 2 首拍
            rmap = {r.attrib["id"]: r.findtext("NoteValue") for r in score.findall("Rhythms/Rhythm")}
            b_rhy = {b.attrib["id"]: rmap[b.find("Rhythm").attrib["ref"]] for b in score.findall("Beats/Beat")}
            mbs = score.findall("MasterBars/MasterBar")
            gt1_b1_beats = vmap[barmap[mbs[0].findtext("Bars").split()[0]]]
            gt1_b2_beats = vmap[barmap[mbs[1].findtext("Bars").split()[0]]]
            self.assertEqual([b_rhy[bid] for bid in gt1_b1_beats], ["Half", "Eighth", "Eighth"])
            b1_last_notes = [nmap[nid] for nid in bmap[gt1_b1_beats[-1]]]
            b2_first_notes = [nmap[nid] for nid in bmap[gt1_b2_beats[0]]]
            self.assertEqual([int(nt.findtext("Properties/Property[@name='Fret']/Fret")) for nt in b1_last_notes], [0, 5, 7])
            self.assertTrue(all(
                nt.find("Tie") is not None and nt.find("Tie").attrib == {"origin": "true", "destination": "false"}
                for nt in b1_last_notes
            ))
            self.assertTrue(all(
                nt.find("Tie") is not None and nt.find("Tie").attrib == {"origin": "false", "destination": "true"}
                for nt in b2_first_notes
            ))

    def test_resolve_guitar_sound_and_27_fret_count(self):
        self.assertEqual(resolve_guitar_sound("Dist. Guit.")[2], 30)
        self.assertEqual(resolve_guitar_sound("dis")[2], 30)
        self.assertEqual(resolve_guitar_sound("Lead Guitar")[2], 30)
        self.assertEqual(resolve_guitar_sound("od.gu")[2], 29)
        self.assertEqual(resolve_guitar_sound("Overdrive")[2], 29)
        self.assertEqual(resolve_guitar_sound("Acoustic Steel")[2], 25)
        self.assertEqual(resolve_guitar_sound("Nylon Classical")[2], 24)
        self.assertEqual(resolve_guitar_sound("Jazz Hollow")[2], 26)
        self.assertEqual(resolve_guitar_sound("GtⅠ")[2], 27)
        self.assertEqual(resolve_guitar_sound("")[2], 27)

        # 构造含 27 品与左侧横向轨名 "Lead Guitar" 的合成单轨 PDF
        cmds = [
            "100.0 600.0 m 100.0 632.0 l S",
            "540.0 600.0 m 540.0 632.0 l S",
        ]
        for s in range(6):
            y = 600.0 + s * 6.4
            cmds.append(f"100.0 {y:.1f} m 540.0 {y:.1f} l S")
        cmds.append("BT /TT1 8 Tf 36.0 614.0 Td (Lead Guitar) Tj ET")
        cmds.append("BT /TT1 8 Tf 150.0 629.8 Td (27) Tj ET")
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
            src = Path(directory) / "fret27.pdf"
            dst = Path(directory) / "fret27.gp"
            src.write_bytes(pdf_bytes)
            result = run_cli(src, dst, "--tracks", "1", "--tempo", "120")
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(dst) as archive:
                score = ET.fromstring(archive.read("Content/score.gpif"))
            self.assertEqual(score.findtext("Tracks/Track/Name"), "Lead Guitar")
            self.assertEqual(score.findtext("Tracks/Track/Sounds/Sound/Name"), "Distortion Guitar")
            self.assertEqual(score.findtext("Tracks/Track/Staves/Staff/Properties/Property[@name='FretCount']/Number"), "27")
            self.assertEqual(score.findtext("Notes/Note/Properties/Property[@name='Fret']/Fret"), "27")

    def test_mixed_guitar_and_bass_per_track_tuning_cli(self):
        # 构造 6 弦吉他 (Drop D: 38 45 50 55 59 64) + 4 弦贝斯 (标准 E: 28 33 38 43) 双轨合成 PDF
        cmds = [
            "60.0 540.0 m 60.0 692.0 l S",
            "540.0 540.0 m 540.0 692.0 l S",
        ]
        # 顶轨 6 弦吉他 (y0=660) + 品位 2 在 6 弦 -> MIDI 38+2=40 (E2), GP String=0
        for s in range(6):
            y = 660.0 + s * 6.4
            cmds.append(f"60.0 {y:.1f} m 540.0 {y:.1f} l S")
        cmds.append("BT /TT1 8 Tf 35.0 672.0 Td (Dist. Guit.) Tj ET")
        cmds.append("BT /TT1 8 Tf 150.0 657.8 Td (2) Tj ET")

        # 底轨 4 弦贝斯 (y0=540) + 品位 5 在 4 弦 -> MIDI 28+5=33 (A1), GP String=0
        for s in range(4):
            y = 540.0 + s * 8.0
            cmds.append(f"60.0 {y:.1f} m 540.0 {y:.1f} l S")
        cmds.append("BT /TT1 8 Tf 35.0 550.0 Td (Picked Bass) Tj ET")
        cmds.append("BT /TT1 8 Tf 150.0 537.8 Td (5) Tj ET")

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
            src = Path(directory) / "guitar_bass.pdf"
            dst = Path(directory) / "guitar_bass.gp"
            src.write_bytes(pdf_bytes)
            result = run_cli(
                src,
                dst,
                "--tracks", "2",
                "--tempo", "120",
                "--track-tuning", "38,45,50,55,59,64",
                "--track-tuning", "28,33,38,43",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(dst) as archive:
                self.assertIsNone(archive.testzip())
                score = ET.fromstring(archive.read("Content/score.gpif"))
            tracks = score.findall("Tracks/Track")
            self.assertEqual(len(tracks), 2)
            self.assertEqual(
                tracks[0].findtext("Staves/Staff/Properties/Property[@name='Tuning']/Pitches"),
                "38 45 50 55 59 64",
            )
            self.assertEqual(
                tracks[1].findtext("Staves/Staff/Properties/Property[@name='Tuning']/Pitches"),
                "28 33 38 43",
            )
            self.assertEqual(
                tracks[1].findtext("Staves/Staff/Properties/Property[@name='Tuning']/Instrument"),
                "Bass",
            )
            self.assertEqual(tracks[1].findtext("Sounds/Sound/Name"), "Picked Bass")
            self.assertEqual([b.findtext("Clef") for b in score.findall("Bars/Bar")], ["G2", "F4"])
            midis = [int(n.findtext("Properties/Property[@name='Midi']/Number")) for n in score.findall("Notes/Note")]
            self.assertEqual(midis, [40, 33])

    def test_outlined_vector_pdf_tst1_end_to_end(self):
        source = EXAMPLES / "tst(1).pdf"
        if not source.is_file():
            self.skipTest("optional local score missing in CI")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tst1.gp"
            result = run_cli(source, output, "--tracks", "1", "--tempo", "100")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("warnings", result.stdout)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                score = ET.fromstring(archive.read("Content/score.gpif"))
            master_bars = score.findall("MasterBars/MasterBar")
            self.assertEqual(len(master_bars), 99)
            self.assertEqual(master_bars[0].findtext("Key/AccidentalCount"), "-3")
            self.assertTrue(all(mb.findtext("TripletFeel") == "Triplet16th" for mb in master_bars))
            self.assertEqual(score.findtext("MasterTrack/Automations/Automation/Value"), "100 2")
            notes = score.findall("Notes/Note")
            self.assertEqual(len(notes), 3680)
            self.assertEqual(sum(1 for n in notes if n.find("Vibrato") is not None), 0)
            frets = {n.findtext("Properties/Property[@name='Fret']/Fret") for n in notes}
            self.assertEqual(frets, {"0", "1", "2", "3"})
            tie_origins = sum(1 for n in notes if n.find("Tie") is not None and n.find("Tie").get("origin") == "true")
            tie_dests = sum(1 for n in notes if n.find("Tie") is not None and n.find("Tie").get("destination") == "true")
            self.assertEqual(tie_origins, 89)
            self.assertEqual(tie_dests, 89)

            # 抽检第 3 页 Solo (Bar 53..60) 每拍时值与原谱严格一致
            rhythms = {r.get("id"): (r.findtext("NoteValue"), int(r.find("AugmentationDot").get("count", "0")) if r.find("AugmentationDot") is not None else 0)
                       for r in score.findall("Rhythms/Rhythm")}
            bars_by_id = {b.get("id"): b for b in score.findall("Bars/Bar")}
            voices_by_id = {v.get("id"): v for v in score.findall("Voices/Voice")}
            beats_by_id = {b.get("id"): b for b in score.findall("Beats/Beat")}
            solo_rhythms = []
            for mb in master_bars[52:60]:
                bar_id = mb.findtext("Bars").split()[0]
                voice_id = bars_by_id[bar_id].findtext("Voices").split()[0]
                b_ids = voices_by_id[voice_id].findtext("Beats").split()
                solo_rhythms.append([rhythms[beats_by_id[bid].find("Rhythm").get("ref")] for bid in b_ids])
            self.assertEqual(solo_rhythms, [
                [("Half", 1), ("Eighth", 1), ("32nd", 0), ("32nd", 0)],
                [("Half", 1), ("Eighth", 1), ("32nd", 0), ("32nd", 0)],
                [("Half", 1), ("Eighth", 1), ("16th", 0)],
                [("Half", 1), ("Eighth", 1), ("32nd", 0), ("32nd", 0)],
                [("Half", 1), ("Eighth", 1), ("32nd", 0), ("32nd", 0)],
                [("Half", 1), ("Eighth", 1), ("32nd", 0), ("32nd", 0)],
                [("Whole", 0)],
                [("Half", 0), ("Quarter", 0), ("Quarter", 0)],
            ])
