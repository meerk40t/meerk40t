import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import wx


class TestRibbonTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import ribbon, wxmribbon

        cls.ribbon = ribbon
        cls.wxmribbon = wxmribbon

    def make_art(self, mode=0, dark=False):
        palette = {
            "win_bg": wx.Colour(255, 255, 255),
            "win_fg": wx.Colour(0, 0, 0),
            "button_bg": wx.Colour(240, 240, 240),
            "button_fg": wx.Colour(0, 0, 0),
            "inactive_bg": wx.Colour(191, 205, 219),
            "inactive_fg": wx.Colour(0, 0, 0),
            "highlight": wx.Colour(0, 120, 215),
        }
        themes = SimpleNamespace(
            dark=dark, forced_theme="dark" if dark else "light", get=palette.get
        )
        root = SimpleNamespace(setting=lambda kind, key, default: mode)
        context = SimpleNamespace(root=root, themes=themes)
        parent = SimpleNamespace(context=context, FromDIP=lambda size: size)
        return self.ribbon.Art(parent), themes

    def test_forced_light_does_not_use_dark_system_button_colors(self):
        class DarkSystemSettings:
            @staticmethod
            def GetColour(key):
                if key == wx.SYS_COLOUR_BTNHILIGHT:
                    return wx.Colour(255, 255, 255, 25)
                return wx.Colour(255, 255, 255)

        with patch.object(wx, "SystemSettings", DarkSystemSettings):
            art, _ = self.make_art()
        self.assertEqual(art.button_face, wx.Colour(240, 240, 240))
        self.assertEqual(art.ribbon_background, wx.WHITE)
        self.assertEqual(art.text_color, wx.BLACK)
        bitmap = wx.Bitmap(40, 40)
        dc = wx.MemoryDC(bitmap)
        button = SimpleNamespace(enabled=True, toggle=False)
        art._render_button_content(
            dc, button, 0, 0, 40, 40, wx.Bitmap(1, 1), 1, 1, False, [], None, 10, 0
        )
        dc.SelectObject(wx.NullBitmap)
        image = bitmap.ConvertToImage()
        self.assertEqual(
            (image.GetRed(20, 30), image.GetGreen(20, 30), image.GetBlue(20, 30)),
            (240, 240, 240),
        )

    def test_explicit_black_ribbon_is_preserved_in_light_mode(self):
        art, _ = self.make_art(mode=self.ribbon.COLOR_MODE_DARK)
        self.assertEqual(art.color_mode, self.ribbon.COLOR_MODE_DARK)
        self.assertEqual(art.button_face, wx.BLACK)

    def test_system_light_matches_explicit_light(self):
        art, themes = self.make_art()
        expected = (art.button_face, art.ribbon_background, art.text_color)
        themes.forced_theme = "default"
        art.establish_colors()
        self.assertEqual(
            (art.button_face, art.ribbon_background, art.text_color), expected
        )

    def test_system_dark_ribbon_matches_explicit_dark_with_native_color_changes(self):
        class DarkSystemSettings:
            @staticmethod
            def GetColour(key):
                return wx.Colour(60, 70, 80)

        class LightSystemSettings:
            @staticmethod
            def GetColour(key):
                return wx.Colour(220, 230, 240)

        with patch.object(wx, "SystemSettings", DarkSystemSettings):
            art, themes = self.make_art(dark=True)
            themes.forced_theme = "default"
            art.establish_colors()
            expected = (art.highlight, art.button_face_hover)
        with patch.object(wx, "SystemSettings", LightSystemSettings):
            themes.forced_theme = "dark"
            art.establish_colors()
        self.assertEqual((art.highlight, art.button_face_hover), expected)

    def test_explicit_colored_ribbon_is_preserved_in_light_mode(self):
        art, _ = self.make_art(mode=self.ribbon.COLOR_MODE_COLOR)
        self.assertEqual(art.color_mode, self.ribbon.COLOR_MODE_COLOR)
        self.assertEqual(art.highlight, wx.Colour("gold"))

    def test_theme_change_clears_caches_on_all_pages(self):
        art, themes = self.make_art(dark=True)
        buttons = [
            SimpleNamespace(
                available_bitmaps={32: object()},
                available_bitmaps_disabled={32: object()},
                invalidate_drawing_cache=Mock(),
            )
            for _ in range(2)
        ]
        pages = [
            SimpleNamespace(panels=[SimpleNamespace(buttons=[button])])
            for button in buttons
        ]
        art.current_page = pages[0]
        bar = SimpleNamespace(art=art, pages=pages, redrawn=Mock())
        themes.dark = False
        themes.forced_theme = "light"
        self.wxmribbon.MKRibbonBarPanel.on_theme_changed(bar, "/")

        self.assertEqual(art.color_mode, self.ribbon.COLOR_MODE_DEFAULT)
        self.assertIs(art.current_page, pages[0])
        for button in buttons:
            self.assertFalse(button.available_bitmaps)
            self.assertFalse(button.available_bitmaps_disabled)
            button.invalidate_drawing_cache.assert_called_once_with()
        bar.redrawn.assert_called_once_with()
