import unittest
from types import SimpleNamespace
from unittest.mock import patch

import wx

from meerk40t.kernel import Kernel


class TestGuiColors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import guicolors

        cls.guicolors = guicolors

    def make_colors(self, dark, saved=None):
        kernel = Kernel("GuiColorsTest", "1", "GuiColorsTest", ignore_settings=True)
        themes = SimpleNamespace(dark=dark)
        themes.get = lambda key: wx.Colour(23, 23, 23) if themes.dark else wx.WHITE
        kernel.root.themes = themes
        for key, value in (saved or {}).items():
            kernel.write_persistent("colors", key, value)
        return self.guicolors.GuiColors(kernel), themes

    def test_bed_follows_theme_when_system_color_was_sampled_in_light_mode(self):
        with patch.dict(self.guicolors.default_colors_dark, {"bed": "#FFFFFF"}):
            colors, themes = self.make_colors(False)
            kernel = colors._kernel
            kernel.add_service("colors", colors)
            kernel.process_queue()
            themes.dark = True
            kernel.signal("theme", "/", True)
            kernel.process_queue()
            self.assertEqual(wx.Colour(colors.bed), wx.Colour(23, 23, 23))
            themes.dark = False
            kernel.signal("theme", "/", False)
            kernel.process_queue()
            self.assertEqual(wx.Colour(colors.bed), wx.WHITE)

    def test_previous_bed_default_survives_system_appearance_change(self):
        colors, _ = self.make_colors(True)
        kernel = colors._kernel
        kernel.write_persistent_attributes("colors", colors)
        saved = {
            key: kernel.read_persistent(str, "colors", key)
            for key in list(self.guicolors.default_color) + ["theme_default_bed"]
        }
        with patch.dict(self.guicolors.default_colors_dark, {"bed": "#FFFFFF"}):
            colors, _ = self.make_colors(False, saved)
        self.assertEqual(wx.Colour(colors.bed), wx.WHITE)

    def test_custom_bed_is_preserved(self):
        colors, themes = self.make_colors(False)
        colors.bed = "#123456"
        themes.dark = True
        colors.on_theme_changed("/")
        self.assertEqual(colors.bed, "#123456")
        themes.dark = False
        colors.on_theme_changed("/")
        self.assertEqual(colors.bed, "#123456")

    def test_dark_bed_supports_low_color_channels(self):
        colors, themes = self.make_colors(False)
        themes.get = lambda key: wx.Colour(0, 5, 15)
        themes.dark = True
        colors.on_theme_changed("/")
        self.assertEqual(wx.Colour(colors.bed), wx.Colour(0, 5, 15))
