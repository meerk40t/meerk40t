import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import wx
import wx.richtext

from meerk40t.kernel import Kernel


class TestConsoleTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import consolepanel, themes

        cls.consolepanel = consolepanel
        cls.themes_module = themes

    def setUp(self):
        self.appearance = patch.object(
            self.themes_module.Themes, "_apply_app_appearance"
        )
        self.appearance.start()
        self.history = patch.object(self.consolepanel.ConsolePanel, "load_log")
        self.history.start()
        self.kernel = Kernel("ConsoleTest", "1", "ConsoleTest", ignore_settings=True)
        self.addCleanup(self.kernel)
        self.kernel.root.forced_theme = "dark"
        self.themes = self.themes_module.Themes(self.kernel)
        self.frame = wx.Frame(None)
        self.frame.context = SimpleNamespace(themes=self.themes)
        self.context = SimpleNamespace(
            themes=self.themes,
            kernel=SimpleNamespace(match=lambda pattern: []),
            setting=lambda kind, name, default: default,
        )

    def tearDown(self):
        self.frame.Destroy()
        self.history.stop()
        self.appearance.stop()

    def switch_theme(self, panel, mode):
        self.themes.forced_theme = mode
        self.themes.load_system_default()
        self.themes._refresh_window_tree(self.frame)
        panel.on_theme_changed("/")

    def text_style(self, panel, text):
        position = panel.text_main.GetValue().index(text)
        style = wx.richtext.RichTextAttr()
        self.assertTrue(panel.text_main.GetStyle(position, style))
        return style

    def test_rich_console_updates_existing_and_new_output(self):
        panel = self.consolepanel.ConsolePanel(self.frame, context=self.context)
        self.assertTrue(panel.richtext)
        panel.update_text_rich("normal \033[31mred\033[0m default\n")
        panel.update_text_rich(
            "\033[37mwhite\033[0m \033[1mbold\033[0m "
            "\033[44mblue background\033[0m end\n"
        )
        original = panel.text_main.GetValue()
        panel.text_main.SetSelection(1, 4)
        panel.text_entry.SetValue("unfinished command")

        for mode, foreground in (("light", wx.BLACK), ("dark", wx.WHITE)):
            with self.subTest(mode=mode):
                self.switch_theme(panel, mode)
                self.assertEqual(panel.text_main.GetValue(), original)
                self.assertEqual(panel.text_entry.GetValue(), "unfinished command")
                selection = panel.text_main.GetSelectionRange()
                self.assertEqual((selection.GetStart(), selection.GetEnd()), (1, 4))
                self.assertEqual(
                    self.text_style(panel, "normal").GetTextColour().Get(),
                    foreground.Get(),
                )
                self.assertEqual(
                    self.text_style(panel, "default").GetBackgroundColour().Get(),
                    self.themes.get("text_bg").Get(),
                )
                self.assertEqual(
                    self.text_style(panel, "red").GetTextColour().Get(),
                    wx.Colour("red").Get(),
                )
                self.assertEqual(
                    self.text_style(panel, "white").GetTextColour().Get(),
                    wx.WHITE.Get(),
                )
                self.assertEqual(
                    self.text_style(panel, "bold").GetFontWeight(),
                    wx.FONTWEIGHT_BOLD,
                )
                self.assertEqual(
                    self.text_style(panel, "blue background")
                    .GetBackgroundColour()
                    .Get(),
                    wx.Colour("blue").Get(),
                )
                self.assertEqual(
                    panel.text_entry.GetForegroundColour().Get(), foreground.Get()
                )

        panel.update_text_rich("later")
        self.assertEqual(
            self.text_style(panel, "later").GetTextColour().Get(), wx.WHITE.Get()
        )
        panel.clear()
        self.switch_theme(panel, "light")
        self.assertEqual(panel.text_main.GetValue(), "")
        panel.update_text_rich("new output")
        self.assertEqual(
            self.text_style(panel, "new output").GetTextColour().Get(), wx.BLACK.Get()
        )

    def test_theme_signal_and_entry_focus_preserve_colors(self):
        panel = self.consolepanel.ConsolePanel(self.frame, context=self.context)
        panel.update_text_rich("existing")
        self.kernel.listen("theme", panel.on_theme_changed)
        self.kernel.root.forced_theme = "light"
        with patch.object(
            self.themes,
            "refresh_open_windows",
            lambda: self.themes._refresh_window_tree(self.frame),
        ):
            self.themes.on_theme_settings_changed("/")
            self.kernel.process_queue()
        panel.text_entry.on_enter(Mock())
        self.assertEqual(
            panel.text_entry.GetBackgroundColour().Get(),
            self.themes.get("text_bg").Get(),
        )
        self.assertEqual(
            panel.text_entry.GetForegroundColour().Get(),
            self.themes.get("text_fg").Get(),
        )
        self.assertEqual(
            self.text_style(panel, "existing").GetTextColour().Get(), wx.BLACK.Get()
        )

    def test_plain_console_updates_both_controls(self):
        with patch.dict(self.consolepanel.__dict__):
            del self.consolepanel.richtext
            panel = self.consolepanel.ConsolePanel(self.frame, context=self.context)
        self.assertFalse(panel.richtext)
        panel.update_text_text("existing output")
        self.switch_theme(panel, "light")
        self.assertIn("existing output", panel.text_main.GetValue())
        for control in (panel.text_main, panel.text_entry):
            self.assertEqual(
                control.GetForegroundColour().Get(), self.themes.get("text_fg").Get()
            )
            self.assertEqual(
                control.GetBackgroundColour().Get(), self.themes.get("text_bg").Get()
            )

    def test_rich_scrollback_is_bounded_and_survives_theme_change(self):
        panel = self.consolepanel.ConsolePanel(self.frame, context=self.context)
        with patch.object(self.consolepanel, "RICH_CONSOLE_LIMIT", 120):
            for i in range(20):
                panel.update_text_rich(f"line {i:02d}\n")
            before = panel.text_main.GetValue()
            self.assertNotIn("line 00", before)
            self.assertIn("line 19", before)
            self.assertLessEqual(len(before), 120)
            self.assertLessEqual(panel._rich_text_history_size, 120)
            self.switch_theme(panel, "light")
            self.assertEqual(panel.text_main.GetValue(), before)

            panel.clear()
            panel.update_text_rich("\033[31m" + "x" * 250)
            before = panel.text_main.GetValue()
            self.assertLessEqual(len(before), 120)
            self.assertTrue(before)
            self.assertEqual(
                self.text_style(panel, "x").GetTextColour(), wx.Colour("red")
            )
            self.switch_theme(panel, "dark")
            self.assertEqual(panel.text_main.GetValue(), before)
            self.assertEqual(
                self.text_style(panel, "x").GetTextColour(), wx.Colour("red")
            )
            panel.clear()
            panel.update_text_rich("z" * 100 + "\033[31m" + "x" * 58)
            self.assertEqual(panel.text_main.GetValue(), "x" * 58)
            self.assertEqual(
                self.text_style(panel, "x").GetTextColour(), wx.Colour("red")
            )
            self.switch_theme(panel, "light")
            self.assertEqual(panel.text_main.GetValue(), "x" * 58)
            self.assertEqual(
                self.text_style(panel, "x").GetTextColour(), wx.Colour("red")
            )

    def test_rich_scrollback_enforces_the_actual_limit(self):
        panel = self.consolepanel.ConsolePanel(self.frame, context=self.context)
        document = SimpleNamespace(value="")
        document.GetLastPosition = lambda: len(document.value)
        document.Remove = lambda start, end: setattr(
            document, "value", document.value[:start] + document.value[end:]
        )
        panel.text_main = document
        with patch.object(
            panel,
            "process_text_rich_line",
            side_effect=lambda text: setattr(document, "value", document.value + text),
        ):
            panel.update_text_rich("x" * (self.consolepanel.RICH_CONSOLE_LIMIT + 1))
        self.assertLessEqual(len(document.value), self.consolepanel.RICH_CONSOLE_LIMIT)
        self.assertLessEqual(
            panel._rich_text_history_size, self.consolepanel.RICH_CONSOLE_LIMIT
        )
