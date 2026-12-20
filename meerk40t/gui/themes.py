"""
Basic Module to provide infmoration about the GUI
"""
from math import sqrt
from platform import system

import wx

from meerk40t.kernel import Service, signal_listener


def color_distance(c1: wx.Colour, c2: wx.Colour) -> bool:
    """
    Rather than naive Euclidean distance we use Compuphase's Redmean color distance.
    https://www.compuphase.com/cmetric.htm

    It's computationally simple, and empirical tests finds it to be on par with LabDE2000.

    :param c1: first color
    :param c2: second color
    :return: square of color distance
    """
    red_mean = int((c1.red + c2.red) / 2.0)
    r = c1.red - c2.red
    g = c1.green - c2.green
    b = c1.blue - c2.blue
    sq_dist = (
        (((512 + red_mean) * r * r) >> 8)
        + (4 * g * g)
        + (((767 - red_mean) * b * b) >> 8)
    )
    # print (f"Distance from {c1.GetAsString()} to {c2.GetAsString()} = {sqrt(sq_dist)}")
    return sqrt(sq_dist)


def inverted_color(c1: wx.Colour) -> wx.Colour:
    return wx.Colour(255 - c1.red, 255 - c1.green, 255 - c1.blue, c1.alpha)


def is_a_bright_color(c1):
    return color_distance(c1, wx.BLACK) > color_distance(c1, wx.WHITE)


def is_a_dark_color(c1):
    return color_distance(c1, wx.BLACK) < color_distance(c1, wx.WHITE)


class Themes(Service):
    def __init__(self, kernel, index=None, *args, **kwargs):
        Service.__init__(self, kernel, "themes" if index is None else f"themes{index}")
        _ = wx.GetTranslation
        os_ver = system()
        if os_ver == "Windows":
            default_value = "light"
        else:
            default_value = "default"
        kernel.root.setting(str, "forced_theme", default_value)
        kernel.root.setting(
            str, "button_contrast", "enhanced" if os_ver == "Darwin" else "system"
        )
        choices = [
            {
                "attr": "forced_theme",
                "object": kernel.root,
                "default": default_value,
                "type": str,
                "label": _("UI-Colours"),
                "style": "option",
                "choices": ("default", "dark", "light"),
                "display": (_("System"), _("Dark"), _("Light")),
                "tip": _(
                    "Will force MeerK40t to start in dark/lightmode despite the system settings"
                ),
                "page": "Start",
                "signals": "theme_settings_changed",
            },
            {
                "attr": "button_contrast",
                "object": kernel.root,
                "default": "enhanced" if os_ver == "Darwin" else "system",
                "type": str,
                "label": _("Button Contrast"),
                "style": "option",
                "choices": ("system", "enhanced"),
                "display": (_("System"), _("Enhanced")),
                "tip": _("Choose whether standard buttons use enhanced contrast"),
                "page": "Start",
                "signals": "theme_settings_changed",
            },
        ]
        kernel.register_choices("preferences", choices)

        self.forced_theme = kernel.root.forced_theme
        self.button_contrast = kernel.root.button_contrast

        self.registered_themes = {
            "system": self.load_system_default,
        }
        self._theme = None
        self._dark = False
        self._theme_properties = {}
        self.theme = "system"

    @property
    def dark(self):
        return self._dark

    @property
    def theme(self):
        return self._theme

    @theme.setter
    def theme(self, new_theme):
        if new_theme in self.registered_themes:
            self._theme = new_theme
            self.registered_themes[new_theme]()

    def get(self, property_value):
        if property_value in self._theme_properties:
            return self._theme_properties[property_value]
        # property not found
        return None

    @signal_listener("theme_settings_changed")
    def on_theme_settings_changed(self, origin, *args):
        self.forced_theme = self._kernel.root.forced_theme
        self.button_contrast = self._kernel.root.button_contrast
        self.load_system_default()
        self.refresh_open_windows()
        self.signal("theme", self.dark)

    def refresh_open_windows(self):
        import meerk40t.gui.icons as icons

        icons.DARKMODE = self.dark
        for window in wx.GetTopLevelWindows():
            self._refresh_window_tree(window)

    def _refresh_window_tree(self, window):
        if getattr(window, "_theme_settings_notebook", False):
            from meerk40t.gui.wxutils import update_settings_tab_colors

            update_settings_tab_colors(window, self)
        refreshed = False
        if getattr(window, "_theme_window_colors", False):
            old_background = getattr(window, "_theme_last_background", None)
            old_foreground = getattr(window, "_theme_last_foreground", None)
            if (
                old_background is None
                or window.GetBackgroundColour().Get() == old_background.Get()
            ):
                window.SetBackgroundColour(self.get("win_bg"))
                window._theme_last_background = self.get("win_bg")
                refreshed = True
            if (
                old_foreground is None
                or window.GetForegroundColour().Get() == old_foreground.Get()
            ):
                window.SetForegroundColour(self.get("win_fg"))
                window._theme_last_foreground = self.get("win_fg")
                refreshed = True

        background_key = getattr(window, "_theme_background_key", None)
        foreground_key = getattr(window, "_theme_foreground_key", None)
        old_background = getattr(window, "_theme_last_background", None)
        old_foreground = getattr(window, "_theme_last_foreground", None)
        if background_key and (
            old_background is None
            or window.GetBackgroundColour().Get() == old_background.Get()
        ):
            color = self.get(background_key)
            if color:
                window.SetBackgroundColour(color)
                window._theme_last_background = color
                refreshed = True
        if foreground_key and (
            old_foreground is None
            or window.GetForegroundColour().Get() == old_foreground.Get()
        ):
            color = self.get(foreground_key)
            if color:
                window.SetForegroundColour(color)
                window._theme_last_foreground = color
                refreshed = True

        if background_key == "text_bg" and foreground_key == "text_fg":
            update_defaults = getattr(window, "_set_theme_defaults", None)
            if update_defaults is not None:
                update_defaults(self.get(background_key), self.get(foreground_key))

        if refreshed:
            window.Refresh()

        for child in window.GetChildren():
            self._refresh_window_tree(child)

    def _apply_app_appearance(self):
        app = wx.GetApp()
        appearance = getattr(wx.App, "Appearance", None)
        if app is None or appearance is None or not hasattr(app, "SetAppearance"):
            return
        if self.forced_theme == "dark":
            mode = appearance.Dark
        elif self.forced_theme == "light":
            mode = appearance.Light
        else:
            mode = appearance.System
        try:
            app.SetAppearance(mode)
        except (AttributeError, TypeError):
            pass

    @staticmethod
    def _system_is_dark():
        try:
            return wx.SystemSettings().GetAppearance().IsDark()
        except AttributeError:
            return wx.SystemSettings().GetColour(wx.SYS_COLOUR_WINDOW)[0] < 127

    def check_system_theme(self):
        if self.forced_theme == "default" and self.dark != self._system_is_dark():
            self.signal("theme_settings_changed")

    def load_system_default(self):
        self._theme = "system"
        self._apply_app_appearance()
        if self.forced_theme == "dark":
            self._dark = True
        elif self.forced_theme == "light":
            self._dark = False
        else:
            self._dark = self._system_is_dark()

        is_macos = system() == "Darwin"
        if self.dark:
            base_bg = wx.Colour(23, 23, 23)
            base_fg = wx.Colour(255, 255, 255, 255 if is_macos else 216)
            button_bg = wx.Colour(46, 46, 46)
            highlight = wx.Colour(72, 112, 190) if is_macos else wx.Colour(0, 0, 255)
            inactive_bg = wx.Colour(46, 46, 46)
        else:
            base_bg = wx.Colour(255, 255, 255)
            base_fg = wx.Colour(0, 0, 0)
            button_bg = wx.Colour(240, 240, 240)
            highlight = wx.Colour(0, 120, 215)
            inactive_bg = wx.Colour(191, 205, 219)
        self._theme_properties = {
            "win_bg": base_bg,
            "win_fg": base_fg,
            "button_bg": button_bg,
            "button_fg": base_fg,
            "text_bg": base_bg,
            "text_fg": base_fg,
            "list_bg": base_bg,
            "list_fg": base_fg,
            "label_bg": base_bg,
            "label_fg": base_fg,
            "highlight": highlight,
            "inactive_bg": inactive_bg,
            "inactive_fg": base_fg,
        }
        tp = self._theme_properties
        if is_macos and self.dark and self.button_contrast == "enhanced":
            tp["button_bg"] = wx.Colour(104, 104, 104)
            tp["button_fg"] = wx.Colour(255, 255, 255)
        if self.dark:
            bg = tp["win_bg"]
            tp["preferences_bg"] = wx.Colour(
                *(max(c, min(72, c + 25)) for c in (bg.Red(), bg.Green(), bg.Blue()))
            )
        else:
            tp["preferences_bg"] = tp["win_bg"]
        tp["pause_bg"] = wx.Colour(87, 87, 0) if self._dark else wx.Colour(200, 200, 0)
        # wx.Colour("ORANGE") if self._dark else wx.Colour("YELLOW")
        tp["pause_fg"] = base_fg
        # Start Button
        tp["start_bg"] = wx.Colour(150, 210, 148)  # Mute green
        tp["start_fg"] = wx.BLACK
        tp["start_bg_inactive"] = wx.Colour(128, 128, 128)
        tp["start_fg_focus"] = wx.BLACK

        # Stop button
        tp["stop_bg_inactive"] = wx.Colour(145, 2, 0)
        tp["stop_bg"] = wx.Colour(172, 29, 27)  # Casual red
        tp["stop_fg"] = wx.WHITE
        tp["stop_fg_focus"] = wx.WHITE

        tp["arm_bg"] = wx.Colour(172, 29, 27)  # Casual red
        tp["arm_fg"] = wx.WHITE
        tp["arm_bg_inactive"] = wx.Colour("GOLD")
        tp["arm_fg_inactive"] = wx.BLACK
        tp["arm_fg_focus"] = wx.WHITE

    def set_window_colors(self, win: wx.Window):
        tp = self._theme_properties
        win.SetBackgroundColour(tp["win_bg"])
        win.SetForegroundColour(tp["win_fg"])
        win._theme_window_colors = True
        win._theme_last_background = tp["win_bg"]
        win._theme_last_foreground = tp["win_fg"]
