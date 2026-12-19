import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock, patch

import wx
import wx.aui

from meerk40t.kernel import Kernel


class TestPreferencesTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import preferences, themes, wxutils

        cls.preferences = preferences
        cls.themes_module = themes
        cls.wxutils = wxutils

    def setUp(self):
        self.appearance = patch.object(
            self.themes_module.Themes, "_apply_app_appearance"
        )
        self.appearance.start()
        kernel = Kernel("PreferencesTest", "1", "PreferencesTest", ignore_settings=True)
        kernel.root.forced_theme = "dark"
        self.themes = self.themes_module.Themes(kernel)
        self.frame = wx.Frame(None)
        self.frame.context = SimpleNamespace(themes=self.themes)

    def tearDown(self):
        self.frame.Destroy()
        self.appearance.stop()

    def test_dark_preferences_surfaces_and_live_light_switch(self):
        panel = wx.Panel(self.frame)
        self.themes.set_window_colors(panel)
        label = self.wxutils.wxStaticText(panel, label="Preference")
        text = self.wxutils.TextCtrl(panel, value="value")
        box = wx.StaticBox(panel, label="Section")
        custom = wx.Button(panel, label="Custom")
        custom.SetBackgroundColour(wx.Colour(150, 40, 40))

        self.preferences._apply_preferences_surface_colors(self.frame, self.themes)
        surface = self.themes.get("preferences_bg")
        window = self.themes.get("win_bg")
        self.assertGreater(surface.Red(), window.Red())
        self.assertEqual(panel.GetBackgroundColour(), surface)
        self.assertEqual(label.GetBackgroundColour(), surface)
        self.assertEqual(box.GetBackgroundColour(), surface)
        self.assertEqual(text.GetBackgroundColour(), self.themes.get("text_bg"))
        self.assertEqual(custom.GetBackgroundColour(), wx.Colour(150, 40, 40))

        self.themes.forced_theme = "light"
        self.themes.load_system_default()
        self.themes._refresh_window_tree(self.frame)
        self.assertEqual(panel.GetBackgroundColour(), self.themes.get("win_bg"))
        self.assertEqual(label.GetBackgroundColour(), self.themes.get("label_bg"))
        self.assertEqual(box.GetBackgroundColour(), self.themes.get("win_bg"))
        self.assertEqual(box.GetForegroundColour(), self.themes.get("win_fg"))
        self.assertEqual(custom.GetBackgroundColour(), wx.Colour(150, 40, 40))

        self.themes.forced_theme = "dark"
        self.themes.load_system_default()
        self.themes._refresh_window_tree(self.frame)
        self.assertEqual(panel.GetBackgroundColour(), self.themes.get("preferences_bg"))
        self.assertEqual(label.GetBackgroundColour(), self.themes.get("preferences_bg"))

    def test_notebook_art_refreshes_on_theme_change(self):
        notebook = wx.aui.AuiNotebook(self.frame)
        notebook.AddPage(wx.Panel(notebook), "Preferences", True)
        preference = SimpleNamespace(
            notebook_main=notebook, window_context=SimpleNamespace(themes=self.themes)
        )
        with patch.object(self.preferences.platform, "system", return_value="Darwin"):
            self.preferences.Preferences.on_theme_changed(preference, "/")
            self.assertIsInstance(notebook.GetArtProvider(), wx.aui.AuiSimpleTabArt)
            bitmap = wx.Bitmap(100, 30)
            dc = wx.MemoryDC(bitmap)
            notebook.GetArtProvider().DrawBackground(
                dc, notebook, wx.Rect(0, 0, 100, 30)
            )
            dc.SelectObject(wx.NullBitmap)
            image = bitmap.ConvertToImage()
            color = wx.Colour(
                image.GetRed(50, 15), image.GetGreen(50, 15), image.GetBlue(50, 15)
            )
            self.assertEqual(color, self.themes.get("preferences_bg"))

            self.themes.forced_theme = "light"
            self.themes.load_system_default()
            self.preferences.Preferences.on_theme_changed(preference, "/")
            self.assertIsInstance(notebook.GetArtProvider(), wx.aui.AuiDefaultTabArt)
            self.assertEqual(notebook.GetPageCount(), 1)
            self.assertEqual(notebook.GetSelection(), 0)

    def test_system_dark_uses_lighter_preferences_surface(self):
        class DarkSystemSettings:
            @staticmethod
            def GetColour(key):
                if key in (wx.SYS_COLOUR_WINDOWTEXT, wx.SYS_COLOUR_CAPTIONTEXT):
                    return wx.WHITE
                return wx.Colour(23, 23, 23)

            @staticmethod
            def GetAppearance():
                return SimpleNamespace(IsDark=lambda: True)

        kernel = Kernel(
            "PreferencesTest", "1", "PreferencesSystem", ignore_settings=True
        )
        kernel.root.forced_theme = "default"
        with patch.object(wx, "SystemSettings", DarkSystemSettings):
            themes = self.themes_module.Themes(kernel)
        self.assertTrue(themes.dark)
        self.assertGreater(
            themes.get("preferences_bg").Red(), themes.get("win_bg").Red()
        )

    def test_ruida_configuration_dark_and_live_theme_switch(self):
        from meerk40t.ruida.gui.ruidaconfig import RuidaConfiguration
        from meerk40t.ruida.rdjob import RDJob
        from test import bootstrap

        with patch("meerk40t.ruida.driver.RuidaController") as controller, patch(
            "meerk40t.ruida.device.RuidaSession"
        ) as session, patch.object(
            self.wxutils.platform, "system", return_value="Darwin"
        ):
            controller.return_value.job = RDJob()
            session.return_value.interface = "usb"
            session.return_value.connected = False
            session.return_value.is_busy = False
            kernel = bootstrap.bootstrap(profile="RuidaConfigurationThemeTest")
            window = None
            try:
                kernel.root.forced_theme = "dark"
                kernel.root.bitmap_correction_scale = 1
                themes = self.themes_module.Themes(kernel)
                kernel.add_service("themes", themes)
                kernel.activate("themes", themes)
                kernel.console("service device start -i ruida 0\n")
                window = RuidaConfiguration(
                    context=kernel.root, path="ConfigurationTest", parent=None
                )
                notebook = window.notebook_main
                interface = window.panels[1]
                udp_panel = interface.panel_udp_config
                box = next(
                    child
                    for child in interface.GetChildren()
                    if isinstance(child, wx.StaticBox)
                )
                self.assertEqual(notebook.GetPageCount(), 8)
                self.assertIsInstance(notebook.GetArtProvider(), wx.aui.AuiSimpleTabArt)
                self.assertEqual(
                    interface.GetBackgroundColour(), themes.get("preferences_bg")
                )
                for control in (box, interface.radio_usb, interface.radio_udp):
                    self.assertEqual(
                        control.GetBackgroundColour(), themes.get("preferences_bg")
                    )
                    self.assertEqual(
                        control.GetForegroundColour(), themes.get("win_fg")
                    )
                self.assertEqual(
                    interface.panel_udp_config.text_address.GetBackgroundColour().Get(),
                    themes.get("text_bg").Get(),
                )
                self.assertEqual(
                    udp_panel.button_test.GetForegroundColour().Get(),
                    themes.get("button_fg").Get(),
                )
                self.assertEqual(
                    udp_panel.label_test_result.GetForegroundColour().Get(),
                    themes.get("label_fg").Get(),
                )

                themes.forced_theme = "light"
                themes.load_system_default()
                themes._refresh_window_tree(window)
                window.on_theme_changed("/")
                self.assertIsInstance(
                    notebook.GetArtProvider(), wx.aui.AuiDefaultTabArt
                )
                for control in (box, interface.radio_usb, interface.radio_udp):
                    self.assertEqual(
                        control.GetBackgroundColour(), themes.get("preferences_bg")
                    )
                    self.assertEqual(
                        control.GetForegroundColour(), themes.get("win_fg")
                    )
                self.assertEqual(
                    interface.panel_udp_config.text_address.GetBackgroundColour().Get(),
                    themes.get("text_bg").Get(),
                )
                self.assertEqual(
                    udp_panel.button_test.GetForegroundColour().Get(),
                    themes.get("button_fg").Get(),
                )
                self.assertEqual(
                    udp_panel.label_test_result.GetForegroundColour().Get(),
                    themes.get("label_fg").Get(),
                )

                themes.forced_theme = "dark"
                themes.load_system_default()
                themes._refresh_window_tree(window)
                window.on_theme_changed("/")
                self.assertIsInstance(notebook.GetArtProvider(), wx.aui.AuiSimpleTabArt)
                self.assertEqual(box.GetForegroundColour(), themes.get("win_fg"))
                self.assertEqual(
                    interface.radio_udp.GetForegroundColour(), themes.get("win_fg")
                )
                self.assertEqual(notebook.GetPageCount(), 8)
                controller.return_value.write.assert_not_called()
                session.return_value.write.assert_not_called()
            finally:
                if window is not None:
                    window.Destroy()
                kernel()

    def test_ruida_udp_connection_feedback_and_cancellation(self):
        from meerk40t.ruida.gui.ruidaconfig import ConfigurationUdp

        future = Future()
        session = SimpleNamespace(
            interface="udp",
            connected=True,
            transport=SimpleNamespace(send_address="controller"),
            queue_connection_test=Mock(return_value=future),
        )
        context = SimpleNamespace(
            themes=self.themes,
            address="controller",
            active_session=session,
            channel=Mock(return_value=Mock()),
        )
        console = context.channel.return_value
        with patch(
            "socket.socket", side_effect=AssertionError("Unexpected network access")
        ):
            panel = ConfigurationUdp(self.frame, context=context)
            panel.on_test_connection(None)
            self.assertFalse(panel.button_test.IsEnabled())
            session.queue_connection_test.assert_called_once_with("controller")
            console.assert_called_with(
                "Ruida UDP connection test for controller: Testing the UDP connection..."
            )
            future.set_result(None)
            panel.on_test_timer(None)
            self.assertTrue(panel.button_test.IsEnabled())
            self.assertIn("acknowledgment received", panel.label_test_result.GetLabel())
            self.assertIn("not verified", panel.label_test_result.GetLabel())
            console.assert_called_with(
                "Ruida UDP connection test for controller: UDP acknowledgment "
                "received. Device identity and job upload were not verified."
            )

            pending = Future()
            session.queue_connection_test.return_value = pending
            panel.on_test_connection(None)
            panel.pane_hide()
            self.assertTrue(pending.cancelled())
            self.assertTrue(panel.button_test.IsEnabled())
            console.assert_called_with(
                "Ruida UDP connection test for controller: Test monitoring stopped."
            )

            pending = Future()
            session.queue_connection_test.return_value = pending
            panel.on_test_connection(None)
            panel.text_address.SetValue("another-controller")
            panel.on_test_timer(None)
            self.assertTrue(pending.cancelled())
            self.assertIn("address changed", panel.label_test_result.GetLabel())
            panel.text_address.SetValue("controller")

            pending = Future()
            session.queue_connection_test.return_value = pending
            panel.on_test_connection(None)
            panel._test_deadline = 0
            panel.on_test_timer(None)
            self.assertTrue(pending.cancelled())
            self.assertIn("timed out", panel.label_test_result.GetLabel())
            self.assertIn("timed out", console.call_args[0][0])

            failed = Future()
            failed.set_exception(OSError("network error"))
            session.queue_connection_test.return_value = failed
            panel.on_test_connection(None)
            panel.on_test_timer(None)
            self.assertIn("network error", panel.label_test_result.GetLabel())
            self.assertIn("network error", console.call_args[0][0])

            session.queue_connection_test.reset_mock()
            panel.text_address.SetValue("new-controller")
            panel.on_test_connection(None)
            self.assertIn("different address", panel.label_test_result.GetLabel())
            self.assertIn("for new-controller:", console.call_args[0][0])
            self.assertIn("different address", console.call_args[0][0])
            session.queue_connection_test.assert_not_called()

            panel.text_address.SetValue("controller")
            session.connected = False
            panel.on_test_connection(None)
            panel._test_deadline = 0
            panel.on_test_timer(None)
            self.assertIn("timed out", panel.label_test_result.GetLabel())
            session.queue_connection_test.assert_not_called()

            context.active_session = None
            panel.on_test_connection(None)
            self.assertIn("No UDP session", panel.label_test_result.GetLabel())
            self.assertIn("No UDP session", console.call_args[0][0])

            panel.text_address.SetValue("")
            panel.on_test_connection(None)
            console.assert_called_with(
                "Ruida UDP connection test: Enter a controller address before testing."
            )

    def test_other_device_configuration_themes(self):
        from meerk40t.balormk.gui.balorconfig import BalorConfiguration
        from meerk40t.grbl.gui.grblconfiguration import GRBLConfiguration
        from meerk40t.gui.mwindow import MWindow
        from meerk40t.lihuiyu.gui.lhydrivergui import LihuiyuDriverGui
        from meerk40t.moshi.gui.moshidrivergui import MoshiDriverGui
        from meerk40t.newly.gui.newlyconfig import NewlyConfiguration
        from test import bootstrap

        configurations = (
            ("grbl", GRBLConfiguration),
            ("lhystudios", LihuiyuDriverGui),
            ("balor", BalorConfiguration),
            ("moshi", MoshiDriverGui),
            ("newly", NewlyConfiguration),
        )
        with patch.object(
            self.wxutils.platform, "system", return_value="Darwin"
        ), patch.object(MWindow, "restore_aspect"), patch(
            "socket.socket", side_effect=AssertionError("Unexpected network access")
        ):
            for provider, window_class in configurations:
                with self.subTest(provider=provider):
                    kernel = bootstrap.bootstrap(profile=f"ThemeTest_{provider}")
                    window = None
                    try:
                        kernel.root.forced_theme = "dark"
                        kernel.root.bitmap_correction_scale = 1
                        themes = self.themes_module.Themes(kernel)
                        kernel.add_service("themes", themes)
                        kernel.activate("themes", themes)
                        kernel.console(f"service device start -i {provider} 0\n")
                        window = window_class(
                            context=kernel.root, path="ConfigurationTest", parent=None
                        )
                        notebook = window.notebook_main
                        page_count = notebook.GetPageCount()
                        self.assertGreater(page_count, 0)
                        self.assertIsInstance(
                            notebook.GetArtProvider(), wx.aui.AuiSimpleTabArt
                        )
                        self.assertEqual(
                            window.panels[0].GetBackgroundColour().Get(),
                            themes.get("preferences_bg").Get(),
                        )
                        if provider in ("grbl", "lhystudios"):
                            interface = window.panels[1]
                            radio = interface.radio_mock
                            self.assertEqual(
                                radio.GetForegroundColour().Get(),
                                themes.get("win_fg").Get(),
                            )
                            self.assertEqual(
                                radio.GetBackgroundColour().Get(),
                                themes.get("preferences_bg").Get(),
                            )
                        if provider == "grbl":
                            status = window.panels[6].text_status
                            self.assertEqual(
                                status.GetBackgroundColour().Get(),
                                themes.get("text_bg").Get(),
                            )
                        themes.forced_theme = "light"
                        themes.load_system_default()
                        themes._refresh_window_tree(window)
                        self.assertIsInstance(
                            notebook.GetArtProvider(), wx.aui.AuiDefaultTabArt
                        )
                        self.assertEqual(notebook.GetPageCount(), page_count)
                        if provider in ("grbl", "lhystudios"):
                            self.assertEqual(
                                radio.GetForegroundColour().Get(),
                                themes.get("win_fg").Get(),
                            )
                        if provider == "grbl":
                            self.assertEqual(
                                status.GetBackgroundColour().Get(),
                                themes.get("text_bg").Get(),
                            )
                    finally:
                        if window is not None:
                            window.Destroy()
                        kernel()
