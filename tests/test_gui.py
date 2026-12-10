"""针对 pdf2gp.gui 纯函数的单元测试（不创建 Tk 窗口）。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pdf2gp.gui import (
    CUSTOM_TUNING_LABEL,
    DEFAULT_TUNING_NAME,
    TUNING_PRESETS,
    BatchItem,
    _WindowsFileDrop,
    apply_probe_to_item,
    create_batch_item,
    format_batch_status,
    format_item_summary,
    format_probe_status,
    format_time_signature_display,
    friendly_error,
    match_tuning_preset,
    merge_batch_paths,
    next_free_output,
    parse_tuning,
    pick_dropped_pdfs,
    plan_batch_output_path,
    resolve_item_output_dir,
    shorten_path,
    validate_item_for_convert,
)
from pdf2gp.probe import ScoreInfo


class GuiHelpersTest(unittest.TestCase):
    def test_next_free_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "song.gp"
            self.assertEqual(next_free_output(target), target)

            target.write_bytes(b"existing")
            first_free = next_free_output(target)
            self.assertEqual(first_free, root / "song (1).gp")

            first_free.write_bytes(b"existing-1")
            # 已存在 "song (1).gp" 时应返回 "song (2).gp"，而非 "song (1) (1).gp"
            self.assertEqual(next_free_output(first_free), root / "song (2).gp")

    def test_tuning_presets_and_parse_tuning(self):
        self.assertEqual(TUNING_PRESETS["标准 E"], (40, 45, 50, 55, 59, 64))
        self.assertEqual(TUNING_PRESETS["Drop C"], (36, 43, 48, 53, 57, 62))
        for name, pitches in TUNING_PRESETS.items():
            with self.subTest(preset=name):
                self.assertEqual(len(pitches), 6)
                self.assertEqual(parse_tuning(" ".join(map(str, pitches))), list(pitches))

        self.assertEqual(parse_tuning("0, 127, 40, 45, 50, 64"), [0, 127, 40, 45, 50, 64])
        for bad in ("", "40 45 50 55 59", "40 45 50 55 59 64 69", "-1 45 50 55 59 64", "40 45 50 55 59 128", "40 a 50 55 59 64"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_tuning(bad)

    def test_shorten_path_middle_ellipsis(self):
        short = r"C:\tab\song.pdf"
        self.assertEqual(shorten_path(short, max_chars=40), short)

        long_path = r"C:\Users\Guitarist\Documents\Scores\Rock\Classic\Favorites\test_song_final.pdf"
        shortened = shorten_path(long_path, max_chars=32)
        self.assertEqual(len(shortened), 32)
        self.assertIn("...", shortened)
        self.assertTrue(shortened.startswith(r"C:\Users"))
        self.assertTrue(shortened.endswith("final.pdf"))

    def test_friendly_error_mappings(self):
        msg, raw = friendly_error(FileExistsError("Output already exists: out.gp"))
        self.assertIn("已存在", msg)
        self.assertIn("FileExistsError", raw)

        msg, _ = friendly_error(ValueError("No fret numbers recognized. Check the PDF layout and font encoding."))
        self.assertIn("品位数字", msg)

        msg, _ = friendly_error(ValueError("Unresolved rhythm: p2 sys500 I m4 total=3.50 beats=4"))
        self.assertIn("第 2 页", msg)
        self.assertIn("I", msg)
        self.assertIn("第 4 小节", msg)
        self.assertIn("调整轨数设置", msg)

        msg, _ = friendly_error(ValueError("Page 3: cannot locate the requested six-string TAB layout."))
        self.assertIn("第 3 页", msg)
        self.assertIn("调整轨数设置", msg)

        msg, _ = friendly_error(ValueError("No aligned measures found."))
        self.assertIn("调整轨数设置", msg)

        msg, _ = friendly_error(ValueError("Track 2, measure 8: expected 4 beats."))
        self.assertIn("第 2 轨第 8 小节", msg)

        msg, raw = friendly_error(KeyError("missing"))
        self.assertIn("异常", msg)
        self.assertIn("KeyError", raw)

    def test_match_tuning_preset_and_format_probe_status(self):
        self.assertEqual(match_tuning_preset((40, 45, 50, 55, 59, 64)), "标准 E")
        self.assertEqual(match_tuning_preset([39, 44, 49, 54, 58, 63]), "降半音 Eb")
        self.assertEqual(match_tuning_preset((38, 45, 50, 55, 59, 64)), "Drop D")
        self.assertEqual(match_tuning_preset((36, 43, 48, 53, 57, 62)), "Drop C")
        self.assertEqual(match_tuning_preset((38, 43, 48, 53, 57, 62)), CUSTOM_TUNING_LABEL)
        self.assertEqual(match_tuning_preset((40, 45, 50)), CUSTOM_TUNING_LABEL)

        text, hit = format_probe_status(ScoreInfo(2, 190, (36, 43, 48, 53, 57, 62)))
        self.assertEqual(text, "已自动识别：双轨 · 190 BPM · Drop C")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(1, 181, (40, 45, 50, 55, 59, 64)))
        self.assertEqual(text, "已自动识别：单轨 · 181 BPM · 标准 E")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(2, None, None))
        self.assertEqual(text, "已自动识别：双轨（BPM、调弦使用默认值）")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(None, None, None))
        self.assertEqual(text, "未检测到曲目参数，已使用默认设置")
        self.assertFalse(hit)

        text, hit = format_probe_status(None)
        self.assertEqual(text, "未检测到曲目参数，已使用默认设置")
        self.assertFalse(hit)

        text, hit = format_probe_status(
            ScoreInfo(1, 180, (40, 45, 50, 55, 59, 64), "Fuwa Fuwa Time", "K-ON")
        )
        self.assertEqual(text, "已自动识别：Fuwa Fuwa Time - K-ON · 单轨 · 180 BPM · 标准 E")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(None, None, None, "Only Title", None))
        self.assertEqual(text, "已自动识别：Only Title（轨数、BPM、调弦使用默认值）")
        self.assertTrue(hit)

        text, hit = format_probe_status(
            ScoreInfo(1, 97, (40, 45, 50, 55, 59, 64), "春⽇影", "MyGO!!!!!", (6, 8))
        )
        self.assertEqual(text, "已自动识别：春⽇影 - MyGO!!!!! · 单轨 · 6/8 · 97 BPM · 标准 E")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(None, None, None, None, None, (3, 4)))
        self.assertEqual(text, "已自动识别：3/4（轨数、BPM、调弦使用默认值）")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(3, 140, (40, 45, 50, 55, 59, 64)))
        self.assertEqual(text, "已自动识别：3 轨 · 140 BPM · 标准 E")
        self.assertTrue(hit)

        text, hit = format_probe_status(ScoreInfo(4, None, None))
        self.assertEqual(text, "已自动识别：4 轨（BPM、调弦使用默认值）")
        self.assertTrue(hit)

    def test_format_time_signature_display(self):
        self.assertEqual(
            format_time_signature_display((6, 8)),
            ("6/8", "已自动识别，转换时同步追踪中途变拍"),
        )
        self.assertEqual(
            format_time_signature_display(None),
            ("4/4（默认）", "按原谱自动识别，支持 3/4、6/8、12/8 及中途变拍"),
        )

    def test_windows_file_drop_decouples_wndproc_from_tk_calls(self):
        """拖放回调入队与 WM_DESTROY 卸载绝不能直接调用 Tk API，应由主循环轮询派发。"""

        class _FakeRoot:
            def __init__(self):
                self.after_calls = []
                self.cancel_calls = []
                self.forbid_tk = False

            def after(self, delay, func, *args):
                if self.forbid_tk:
                    raise AssertionError("禁止在 WNDPROC 阶段直接调用 root.after")
                token = f"after-{len(self.after_calls) + 1}"
                self.after_calls.append((delay, func, args, token))
                return token

            def after_cancel(self, token):
                if self.forbid_tk:
                    raise AssertionError("禁止在 WNDPROC 阶段直接调用 root.after_cancel")
                self.cancel_calls.append(token)

        received: list[list[str]] = []
        fake_root = _FakeRoot()

        with mock.patch.object(_WindowsFileDrop, "_install", lambda self: None):
            drop = _WindowsFileDrop(fake_root, received.append)

        # 模拟已完成 Win32 钩子安装并开启主循环轮询
        drop._installed = True
        drop._schedule_poll()
        self.assertEqual(len(fake_root.after_calls), 1)

        # WNDPROC 收到 WM_DROPFILES 入队时不得触发任何 Tk 调用
        fake_root.forbid_tk = True
        drop._enqueue_drop([r"C:\scores\demo.pdf"])
        drop._enqueue_drop([r"C:\scores\second.pdf"])
        self.assertEqual(received, [])

        # 回到 Tk 主循环轮询时按顺序派发并续约下一次轮询
        fake_root.forbid_tk = False
        drop._poll_drops()
        self.assertEqual(
            received,
            [[r"C:\scores\demo.pdf"], [r"C:\scores\second.pdf"]],
        )
        self.assertEqual(len(fake_root.after_calls), 2)

        # WM_DESTROY 阶段的纯 Win32 卸载不得调用 root.after_cancel
        fake_root.forbid_tk = True
        drop._uninstall_win32()
        self.assertFalse(drop._installed)
        self.assertEqual(fake_root.cancel_calls, [])

        # Tk 侧 uninstall() 负责取消尚未触发的 after 轮询定时器
        fake_root.forbid_tk = False
        drop.uninstall()
        self.assertEqual(fake_root.cancel_calls, ["after-2"])

    def test_pick_dropped_pdfs_files_dirs_and_dedup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dir_pdf = root / "folder.pdf"
            dir_pdf.mkdir()
            folder = root / "album"
            folder.mkdir()
            sub_nested = folder / "nested"
            sub_nested.mkdir()
            nested_pdf = sub_nested / "ignored_nested.pdf"
            nested_pdf.write_bytes(b"%PDF-1.4\n%%EOF")

            song_b = folder / "b_song.pdf"
            song_a = folder / "A_song.PDF"
            note_txt = folder / "readme.txt"
            song_b.write_bytes(b"%PDF-1.4\n%%EOF")
            song_a.write_bytes(b"%PDF-1.4\n%%EOF")
            note_txt.write_text("hi", encoding="utf-8")

            direct_pdf = root / "Lead.pdf"
            direct_pdf.write_bytes(b"%PDF-1.4\n%%EOF")

            picked = pick_dropped_pdfs(
                [dir_pdf, note_txt, direct_pdf, folder, direct_pdf, song_a]
            )
            # 文件夹仅展开直接子级 .pdf 且按文件名不区分大小写排序；重复路径保留首次顺序
            self.assertEqual(picked, [direct_pdf, song_a, song_b])
            self.assertEqual(pick_dropped_pdfs([]), [])

    def test_merge_batch_paths_deduplicates_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            p1 = root / "Song1.pdf"
            p2 = root / "Song2.pdf"
            p3 = root / "Song3.pdf"
            for p in (p1, p2, p3):
                p.write_bytes(b"%PDF-1.4\n%%EOF")

            added, skipped = merge_batch_paths(
                [p1], [str(p1), root / "." / "Song1.pdf", p2, str(p2), p3]
            )
            self.assertEqual(added, [p2, p3])
            self.assertEqual(skipped, 3)

            # 大小写不敏感平台（如 Windows normcase）下不同大小写视为同一路径
            with mock.patch("os.path.normcase", lambda s: s.lower()):
                added_case, skipped_case = merge_batch_paths(
                    [p1], [str(root / "song1.PDF"), p3]
                )
            self.assertEqual(added_case, [p3])
            self.assertEqual(skipped_case, 1)

    def test_batch_item_apply_probe_respects_user_edits_and_force_reset(self):
        source = Path("scores") / "demo_song.pdf"
        item = create_batch_item(1, source)
        self.assertIsInstance(item, BatchItem)
        self.assertEqual(item.output_dir, source.parent)
        self.assertEqual(item.output_filename, "demo_song.gp")
        self.assertEqual(item.title, "demo_song")
        self.assertEqual(item.tracks, 2)
        self.assertEqual(item.tempo, 120)
        self.assertEqual(item.tuning_preset, DEFAULT_TUNING_NAME)
        self.assertEqual(item.tuning, TUNING_PRESETS[DEFAULT_TUNING_NAME])
        self.assertIsNone(item.time_signature)

        info = ScoreInfo(
            tracks=1,
            tempo=190,
            tuning=TUNING_PRESETS["Drop C"],
            title="EXPOSE",
            artist="RAISE A SUILEN",
            time_signature=(6, 8),
        )
        # 用户在探测返回前手动改了 title 与 tempo
        item.title = "Custom Title"
        item.tempo = 165
        item.user_edited_fields.update({"title", "tempo"})

        apply_probe_to_item(item, info)
        self.assertEqual(item.title, "Custom Title")
        self.assertEqual(item.tempo, 165)
        self.assertEqual(item.artist, "RAISE A SUILEN")
        self.assertEqual(item.tracks, 1)
        self.assertEqual(item.tuning_preset, "Drop C")
        self.assertEqual(item.tuning, TUNING_PRESETS["Drop C"])
        self.assertEqual(item.time_signature, (6, 8))
        self.assertEqual(item.probe_state, "done")

        # 强制恢复自动识别值应覆盖所有已编辑字段并清空 user_edited_fields
        apply_probe_to_item(item, info, force=True)
        self.assertEqual(item.title, "EXPOSE")
        self.assertEqual(item.tempo, 190)
        self.assertEqual(item.user_edited_fields, set())

        # 若探测为空，强制恢复应回到默认值与文件名
        apply_probe_to_item(item, None, force=True)
        self.assertEqual(item.title, "demo_song")
        self.assertEqual(item.artist, "")
        self.assertEqual(item.tracks, 2)
        self.assertEqual(item.tempo, 120)
        self.assertEqual(item.tuning_preset, DEFAULT_TUNING_NAME)
        self.assertIsNone(item.time_signature)

    def test_plan_batch_output_path_avoids_disk_and_in_batch_collisions(self):
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory)
            (out_dir / "song (1).gp").write_bytes(b"disk-1")
            reserved: set[str] = set()

            p1 = plan_batch_output_path(out_dir, "song.gp", reserved)
            p2 = plan_batch_output_path(out_dir, "song.gp", reserved)
            p3 = plan_batch_output_path(out_dir, "song.gp", reserved)
            self.assertEqual(p1, out_dir / "song.gp")
            self.assertEqual(p2, out_dir / "song (2).gp")
            self.assertEqual(p3, out_dir / "song (3).gp")

    def test_resolve_item_output_dir_and_validate_item_for_convert(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pdf = root / "track.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF")
            global_dir = root / "exports"
            custom_dir = root / "custom"

            item = create_batch_item(1, pdf, global_output_dir=global_dir)
            self.assertEqual(resolve_item_output_dir(item, global_dir), global_dir)
            self.assertEqual(resolve_item_output_dir(item, None), root)

            item.output_dir = custom_dir
            item.output_dir_custom = True
            self.assertEqual(resolve_item_output_dir(item, global_dir), custom_dir)

            src, out_d, fname, tracks, pickup, tuning, tempo, title, artist = (
                validate_item_for_convert(item, global_dir)
            )
            self.assertEqual(src, pdf)
            self.assertEqual(out_d, custom_dir)
            self.assertEqual(fname, "track.gp")
            self.assertEqual(tracks, 2)
            self.assertFalse(pickup)
            self.assertEqual(tuning, list(TUNING_PRESETS[DEFAULT_TUNING_NAME]))
            self.assertEqual(tempo, 120)
            self.assertEqual(title, "track")
            self.assertEqual(artist, "")

            item.output_filename = "bad.txt"
            with self.assertRaises(ValueError):
                validate_item_for_convert(item, global_dir)
            item.output_filename = "track.gp"
            item.tracks = 0
            with self.assertRaises(ValueError):
                validate_item_for_convert(item, global_dir)
            item.tracks = 2
            item.tempo = 0
            with self.assertRaises(ValueError):
                validate_item_for_convert(item, global_dir)

    def test_format_batch_status_and_item_summary(self):
        self.assertEqual(format_batch_status([]), "尚未导入 PDF 文件")

        it1 = create_batch_item(1, Path("tabs") / "a.pdf")
        it2 = create_batch_item(2, Path("tabs") / "b.pdf")
        self.assertIn("正在自动识别", format_batch_status([it1, it2]))

        apply_probe_to_item(
            it1,
            ScoreInfo(2, 190, TUNING_PRESETS["Drop C"], "EXPOSE", "RAS", (4, 4)),
        )
        apply_probe_to_item(it2, ScoreInfo(1, 97, None, "春日影", "MyGO", (6, 8)))
        status_done = format_batch_status([it1, it2])
        self.assertIn("2/2", status_done)

        summary = format_item_summary(it1)
        self.assertIn("双轨", summary)
        self.assertIn("4/4", summary)
        self.assertIn("190 BPM", summary)
        self.assertIn("Drop C", summary)

    def test_multi_string_and_per_track_tuning_in_gui_helpers(self):
        # expected_strings=None 支持 4..8 弦，拒绝 3 弦或 9 弦
        self.assertEqual(parse_tuning("28 33 38 43", expected_strings=None), [28, 33, 38, 43])
        self.assertEqual(parse_tuning("35 40 45 50 55 59 64", expected_strings=None), [35, 40, 45, 50, 55, 59, 64])
        with self.assertRaises(ValueError):
            parse_tuning("28 33 38", expected_strings=None)

        # 新版多弦布局报错文案友好翻译
        msg, _ = friendly_error(ValueError("Page 2: cannot locate the requested TAB layout."))
        self.assertIn("第 2 页", msg)
        self.assertIn("调整轨数设置", msg)

        with tempfile.TemporaryDirectory() as directory:
            pdf = Path(directory) / "band.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF")
            item = create_batch_item(1, pdf)
            info = ScoreInfo(
                tracks=2,
                tempo=130,
                tuning=(38, 45, 50, 55, 59, 64),
                track_tunings=((38, 45, 50, 55, 59, 64), (28, 33, 38, 43)),
                track_string_counts=(6, 4),
            )
            apply_probe_to_item(item, info)
            self.assertEqual(item.track_tunings, ((38, 45, 50, 55, 59, 64), (28, 33, 38, 43)))
            self.assertEqual(item.track_string_counts, (6, 4))

            # 4 弦贝斯纯调弦可通过 validate_item_for_convert 校验
            item_bass = create_batch_item(2, pdf)
            apply_probe_to_item(
                item_bass,
                ScoreInfo(tracks=1, tempo=110, tuning=(28, 33, 38, 43), track_string_counts=(4,)),
            )
            _, _, _, _, _, bass_tuning, _, _, _ = validate_item_for_convert(item_bass, None)
            self.assertEqual(bass_tuning, [28, 33, 38, 43])

    def test_gui_model_has_no_tkinter_dependency(self):
        import subprocess
        import sys

        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import sys, pdf2gp.gui.model; assert 'tkinter' not in sys.modules",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
