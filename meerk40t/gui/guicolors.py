"""
Provides and stores all relevant colors for gui.

This is a service, such that it's available at `.colors` for all contexts. However, this, because it requires wx a
purely gui service. Calling .colors.get("<aspect>") will provide the relevant wxColour() object.

All color aspects exist, if they don't actually exist a base color will be provided.
"""

import random

import wx

from meerk40t.kernel import Service, signal_listener
from meerk40t.svgelements import Color


def random_color():
    """
    Creates a random color.

    @return:
    """
    return (
        f"#"
        f"{random.randint(0, 255):02X}"
        f"{random.randint(0, 255):02X}"
        f"{random.randint(0, 255):02X}"
    )


default_color = {
    "manipulation": "#A07FA0",
    "manipulation_handle": "#A07FA0",
    "laserpath": "#FF000040",
    "grid": "#A0A0A080",
    "guide": "#000000",
    "background": "#7F7F7F",
    "magnetline": "#A0A0FF60",
    "snap_visible": "#A0A0A040",
    "snap_closeup": "#00FF00A0",
    "selection1": "#0000FF",
    "selection2": "#00FF00",
    "selection3": "#FF0000",
    "measure_line": "#0000FF80",
    "measure_text": "#FF000060",
    "bed": "#FFFFFF",
    "grid2": "#A0A0A080",
    "guide2": "#000000",
    "grid3": "#A0A0A080",
    "guide3": "#A0A0A080",
}

# Laserology proposed the following values:
def to_hex(col:wx.Colour):
    return f"#{col.red:02X}{col.green:02X}{col.blue:02X}{col.alpha:02X}"

default_colors_dark= {
    "grid": "#6B6B6B",
    "guide": to_hex(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)),
    "background": "#282C57",
    "bed": to_hex(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)),
    "grid2": "#6B6B6B",
    "guide2": to_hex(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)),
    "grid3": "#6B6B6B",
    "guide3": to_hex(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)),
}

def base_color(item):
    """
    Provides a base color, either default if the color is provided by default, or a random color.
    @param item:
    @return:
    """
    if item in default_color:
        return default_color[item]
    else:
        return random_color()


class GuiColors(Service):
    """
    Color service class, for wxGui.
    Service is registered by the gui.plugin
    """

    def __init__(self, kernel, *args, **kwargs):
        Service.__init__(self, kernel, "colors")
        current_defaults = self._defaults_for_theme()
        for key, value in current_defaults.items():
            self.setting(str, key, value)
        self.setting(str, "theme_default_bed", "")
        self.setting(bool, "theme_bright_defaults", False)
        if self.theme_bright_defaults:
            self._theme_default_colors = dict(default_color)
        else:
            self._theme_default_colors = self._infer_previous_theme_defaults(
                current_defaults
            )
        if self.theme_default_bed:
            self._theme_default_colors["bed"] = self.theme_default_bed
        self.on_theme_changed("startup")

    def _defaults_for_theme(self):
        colors = dict(default_color)
        if self._kernel.root.themes.dark:
            colors.update(default_colors_dark)
            colors["bed"] = to_hex(self._kernel.root.themes.get("win_bg"))
        return colors

    def _infer_previous_theme_defaults(self, current_defaults):
        dark_defaults = dict(default_color)
        dark_defaults.update(default_colors_dark)
        dark_score = 0
        light_score = 0
        for key, dark_default in default_colors_dark.items():
            current = self.__dict__.get(key, current_defaults[key])
            dark_score += self._matches_color(current, dark_default)
            light_score += self._matches_color(current, default_color[key])

        if dark_score >= 4 and dark_score > light_score:
            return dark_defaults
        if light_score >= 4 and light_score > dark_score:
            return dict(default_color)
        return current_defaults

    @staticmethod
    def _matches_color(color, default):
        if color == "default":
            return True
        try:
            first = Color(color)
            second = Color(default)
        except (TypeError, ValueError):
            return color == default
        return (first.red, first.green, first.blue, first.alpha) == (
            second.red,
            second.green,
            second.blue,
            second.alpha,
        )

    @signal_listener("theme")
    def on_theme_changed(self, origin, *args):
        previous_defaults = self._theme_default_colors
        new_defaults = (
            dict(default_color)
            if self.theme_bright_defaults
            else self._defaults_for_theme()
        )
        for key, new_default in new_defaults.items():
            current_color = self.__dict__.get(key, default_color[key])
            previous_default = previous_defaults.get(key, default_color[key])
            if self._matches_color(current_color, previous_default):
                setattr(self, key, new_default)
        self._theme_default_colors = new_defaults
        self.theme_default_bed = new_defaults["bed"]
        self.sanity_check()

    def __getattr__(self, item):
        """
        Getattr replaces the .color_* values with the declared colors.
        @param item:
        @return:
        """
        if not item.startswith("color_"):
            raise AttributeError
        return self.get_color(item[6:])

    def __setattr__(self, key, value):
        """
        Setattr applying to the .color_* values.

        @param key:
        @param value:
        @return:
        """
        if key.startswith("color_"):
            key = key[6:]
        super().__setattr__(key, value)

    def __getitem__(self, item):
        """
        Permit .colors["bed"], this will return a wx.Colour() object.
        @param item:
        @return:
        """
        return self.get(item)

    def get_color(self, item, default=None):
        """
        Returns a string color value corresponding to the key used.

        @param item:
        @param default:
        @return:
        """
        if default is None:
            default = base_color(item)
        d = self.__dict__
        if item in d:
            color = d[item]
        else:
            color = default
            d[item] = color

        if color == "default":
            color = base_color(item)
            d[item] = color
        return color

    def get(self, item, default=None):
        """
        Get wxColor at the item key value.

        @param item:
        @param default:
        @return:
        """
        color = self.get_color(item, default)
        c = Color(color)
        return wx.Colour(red=c.red, green=c.green, blue=c.blue, alpha=c.alpha)

    def sanity_check(self):
        """
        Look at some color-combinations to see if there are identical colors, if that's the case
        then this is degenerate and will lead to default colors
        @return:
        """

        def identical(color1, color2):
            return color1.GetRGB() == color2.GetRGB()

        bed_color = self.get("bed")
        for key in (
            "grid",
            "guide",
            "grid2",
            "guide2",
            "grid3",
            "guide3",
            "selection1",
            "selection2",
            "selection3",
        ):
            item_color = self.get(key)
            if identical(bed_color, item_color):
                setattr(self, key, base_color(key))

    def set_random_colors(self):
        """
        Reset all colors to random values...
        """
        for key in default_color:
            setattr(self, key, random_color())

    def set_default_colors(self, brighter=False):
        """
        Reset all colors to default values...
        """
        self.theme_bright_defaults = brighter
        colors = dict(default_color) if brighter else self._defaults_for_theme()
        for key, value in colors.items():
            setattr(self, key, value)
        self._theme_default_colors = colors
        self.theme_default_bed = colors["bed"]
