import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import wx

from meerk40t.kernel import Kernel


class TestSystemTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import themes

        cls.themes_module = themes

    def make_system_settings(self, dark, window=None):
        class SystemSettings:
            @staticmethod
            def GetAppearance():
                return SimpleNamespace(IsDark=lambda: dark)

            @staticmethod
            def GetColour(key):
                if key == wx.SYS_COLOUR_WINDOW and window is not None:
                    return window
                if key in (wx.SYS_COLOUR_WINDOWTEXT, wx.SYS_COLOUR_BTNTEXT):
                    return wx.WHITE if dark else wx.BLACK
                return wx.Colour(50, 55, 60) if dark else wx.Colour(230, 235, 240)

        return SystemSettings

    def make_themes(self, forced_theme):
        kernel = Kernel("ThemesTest", "1", "ThemesTest", ignore_settings=True)
        self.addCleanup(kernel)
        kernel.root.forced_theme = forced_theme
        return self.themes_module.Themes(kernel)

    def test_system_and_explicit_modes_use_same_palette(self):
        for platform_name in ("Darwin", "Linux", "Windows"):
            for dark in (False, True):
                with self.subTest(platform=platform_name, dark=dark):
                    settings = self.make_system_settings(dark)
                    with ExitStack() as stack:
                        stack.enter_context(
                            patch.object(wx, "SystemSettings", settings)
                        )
                        stack.enter_context(
                            patch.object(
                                self.themes_module, "system", return_value=platform_name
                            )
                        )
                        stack.enter_context(
                            patch.object(
                                self.themes_module.Themes, "_apply_app_appearance"
                            )
                        )
                        system = self.make_themes("default")
                        explicit = self.make_themes("dark" if dark else "light")
                    self.assertEqual(system.dark, dark)
                    self.assertEqual(
                        system._theme_properties, explicit._theme_properties
                    )

    def test_system_appearance_takes_precedence_over_window_color(self):
        settings = self.make_system_settings(False, wx.Colour(20, 20, 20))
        with ExitStack() as stack:
            stack.enter_context(patch.object(wx, "SystemSettings", settings))
            stack.enter_context(
                patch.object(self.themes_module.Themes, "_apply_app_appearance")
            )
            themes = self.make_themes("default")
        self.assertFalse(themes.dark)

    def test_equivalent_modes_match_with_different_native_colors(self):
        for platform_name in ("Darwin", "Linux", "Windows"):
            for dark in (False, True):
                with self.subTest(platform=platform_name, dark=dark):
                    with ExitStack() as stack:
                        stack.enter_context(
                            patch.object(
                                self.themes_module, "system", return_value=platform_name
                            )
                        )
                        stack.enter_context(
                            patch.object(
                                self.themes_module.Themes, "_apply_app_appearance"
                            )
                        )
                        stack.enter_context(
                            patch.object(
                                wx, "SystemSettings", self.make_system_settings(dark)
                            )
                        )
                        system = self.make_themes("default")
                        stack.enter_context(
                            patch.object(
                                wx,
                                "SystemSettings",
                                self.make_system_settings(not dark),
                            )
                        )
                        explicit = self.make_themes("dark" if dark else "light")
                    self.assertEqual(
                        system._theme_properties, explicit._theme_properties
                    )

    def test_old_wx_uses_window_color_when_appearance_is_unavailable(self):
        class OldSystemSettings:
            @staticmethod
            def GetColour(key):
                return wx.Colour(20, 20, 20)

        with patch.object(wx, "SystemSettings", OldSystemSettings):
            self.assertTrue(self.themes_module.Themes._system_is_dark())

    def test_system_change_requests_refresh_only_when_needed(self):
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(wx, "SystemSettings", self.make_system_settings(False))
            )
            stack.enter_context(
                patch.object(self.themes_module.Themes, "_apply_app_appearance")
            )
            themes = self.make_themes("default")
            themes.signal = Mock()
            themes.check_system_theme()
            themes.signal.assert_not_called()
        with patch.object(wx, "SystemSettings", self.make_system_settings(True)):
            themes.check_system_theme()
            themes.signal.assert_called_once_with("theme_settings_changed")
            themes.signal.reset_mock()
            themes.forced_theme = "light"
            themes.check_system_theme()
            themes.signal.assert_not_called()

    def test_system_change_dispatches_theme_update(self):
        kernel = Kernel("ThemesTest", "1", "ThemesSignals", ignore_settings=True)
        self.addCleanup(kernel)
        kernel.root.forced_theme = "default"
        listener = Mock()
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(wx, "SystemSettings", self.make_system_settings(False))
            )
            stack.enter_context(
                patch.object(self.themes_module.Themes, "_apply_app_appearance")
            )
            themes = self.themes_module.Themes(kernel)
            kernel.add_service("themes", themes)
            themes.refresh_open_windows = Mock()
            kernel.listen("theme", listener)
            kernel.process_queue()
            stack.enter_context(
                patch.object(wx, "SystemSettings", self.make_system_settings(True))
            )
            themes.check_system_theme()
            kernel.process_queue()
            kernel.process_queue()
        self.assertTrue(themes.dark)
        self.assertTrue(listener.call_args[0][-1])
        themes.refresh_open_windows.assert_called_once_with()

    def test_application_events_check_system_theme(self):
        from meerk40t.gui.wxmeerk40t import wxMeerK40t
        from meerk40t.gui.wxmmain import MeerK40t

        themes = SimpleNamespace(check_system_theme=Mock())
        event = Mock()
        frame = SimpleNamespace(context=SimpleNamespace(themes=themes))
        MeerK40t.on_system_colors_changed(frame, event)
        themes.check_system_theme.assert_called_once_with()
        event.Skip.assert_called_once_with()

        themes.check_system_theme.reset_mock()
        event = Mock()
        event.GetActive.return_value = True
        app = SimpleNamespace(context=frame.context, BringWindowToFront=Mock())
        wxMeerK40t.OnActivate(app, event)
        themes.check_system_theme.assert_called_once_with()
        app.BringWindowToFront.assert_called_once_with()
        event.Skip.assert_called_once_with()

    def test_laser_control_colors_have_readable_contrast(self):
        def luminance(color):
            channels = [component / 255 for component in color.Get()[:3]]
            linear = [
                c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                for c in channels
            ]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        with patch.object(self.themes_module.Themes, "_apply_app_appearance"):
            for mode in ("light", "dark"):
                themes = self.make_themes(mode)
                for background, foreground in (
                    ("start_bg", "start_fg"),
                    ("start_bg_inactive", "start_fg"),
                    ("stop_bg", "stop_fg"),
                    ("stop_bg", "stop_fg_focus"),
                    ("arm_bg", "arm_fg"),
                    ("arm_bg_inactive", "arm_fg_inactive"),
                    ("pause_bg", "pause_fg"),
                ):
                    with self.subTest(mode=mode, background=background):
                        levels = sorted(
                            (
                                luminance(themes.get(background)),
                                luminance(themes.get(foreground)),
                            )
                        )
                        self.assertGreaterEqual(
                            (levels[1] + 0.05) / (levels[0] + 0.05), 4.5
                        )

    def test_arm_foreground_matches_active_state(self):
        from meerk40t.gui.laserpanel import LaserPanel
        from meerk40t.gui.wxutils import HoverButton

        appearance = patch.object(self.themes_module.Themes, "_apply_app_appearance")
        appearance.start()
        self.addCleanup(appearance.stop)
        themes = self.make_themes("dark")
        frame = wx.Frame(None)
        try:
            frame.context = SimpleNamespace(themes=themes)
            button = HoverButton(frame, wx.ID_ANY, "Arm")
            panel = SimpleNamespace(
                context=SimpleNamespace(
                    themes=themes, root=SimpleNamespace(laserpane_arm=True)
                ),
                armed=False,
                arm_toggle=button,
                icon_size=16,
            )
            LaserPanel.update_arm_button_colors(panel)
            self.assertEqual(
                button.GetForegroundColour().Get(),
                themes.get("arm_fg_inactive").Get(),
            )
            panel.armed = True
            LaserPanel.update_arm_button_colors(panel)
            self.assertEqual(
                button.GetForegroundColour().Get(), themes.get("arm_fg").Get()
            )
        finally:
            frame.Destroy()

    def test_text_validation_colors_remain_correct_after_theme_change(self):
        from meerk40t.gui.wxutils import TextCtrl

        with patch.object(self.themes_module.Themes, "_apply_app_appearance"):
            themes = self.make_themes("dark")
            frame = wx.Frame(None)
            try:
                frame.context = SimpleNamespace(themes=themes)
                control = TextCtrl(frame, check="float")
                control.warn_status = "warning"
                themes.forced_theme = "light"
                themes.load_system_default()
                themes._refresh_window_tree(frame)
                self.assertEqual(control.GetBackgroundColour().Get(), wx.YELLOW.Get())
                control.warn_status = "normal"
                self.assertEqual(
                    control.GetBackgroundColour().Get(), themes.get("text_bg").Get()
                )
                self.assertEqual(
                    control.GetForegroundColour().Get(), themes.get("text_fg").Get()
                )
            finally:
                frame.Destroy()

    def test_laser_controls_refresh_without_arming_or_enabling_start(self):
        from meerk40t.gui.laserpanel import LaserPanel
        from meerk40t.gui.wxutils import HoverButton

        appearance = patch.object(self.themes_module.Themes, "_apply_app_appearance")
        appearance.start()
        self.addCleanup(appearance.stop)
        themes = self.make_themes("dark")
        frame = wx.Frame(None)
        try:
            frame.context = SimpleNamespace(themes=themes)
            root = SimpleNamespace(laserpane_arm=True)
            panel = SimpleNamespace(
                context=SimpleNamespace(
                    themes=themes,
                    root=root,
                    device=SimpleNamespace(driver=SimpleNamespace(paused=True)),
                ),
                armed=False,
                icon_size=16,
                button_start=HoverButton(frame, wx.ID_ANY, "Start"),
                button_stop=HoverButton(frame, wx.ID_ANY, "Stop"),
                button_pause=HoverButton(frame, wx.ID_ANY, "Pause"),
                arm_toggle=HoverButton(frame, wx.ID_ANY, "Arm"),
                rotary_indicator=wx.StaticText(frame, label="Rotary"),
            )
            panel.button_start.Enable(False)
            panel.update_arm_button_colors = lambda: LaserPanel.update_arm_button_colors(
                panel
            )
            panel.set_pause_color = lambda: LaserPanel.set_pause_color(panel)
            themes.forced_theme = "light"
            themes.load_system_default()
            LaserPanel.on_theme_changed(panel, "/")
            self.assertFalse(panel.armed)
            self.assertTrue(root.laserpane_arm)
            self.assertFalse(panel.button_start.IsEnabled())
            self.assertEqual(
                panel.button_stop.GetForegroundColour().Get(),
                themes.get("stop_fg").Get(),
            )
            self.assertEqual(
                panel.arm_toggle.GetForegroundColour().Get(),
                themes.get("arm_fg_inactive").Get(),
            )
            self.assertEqual(
                panel.button_pause.GetBackgroundColour().Get(),
                themes.get("pause_bg").Get(),
            )
            panel.context.device.driver.paused = False
            LaserPanel.on_theme_changed(panel, "/")
            self.assertFalse(panel.button_start.IsEnabled())
        finally:
            frame.Destroy()
