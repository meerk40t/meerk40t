import unittest
from types import SimpleNamespace
from unittest.mock import patch

import wx


class FakeWindow:
    def __init__(self, pos, size):
        self.context = SimpleNamespace(
            mainwin_pos=pos,
            mainwin_size=size,
            mainwin_maximized=False,
            mainwin_minimized=False,
            close=lambda name: None,
        )
        x, y = pos if pos else (0, 0)
        self.window_context = SimpleNamespace(x=x, y=y)
        self.window_context.setting = lambda kind, key, default: getattr(
            self.window_context, key, default
        )
        self.window_save = True
        self.name = "Main"
        self.position = wx.Point(0, 0)
        self.size = wx.Size(800, 600)
        self.maximized = False

    def SetPosition(self, position):
        self.position = wx.Point(*position)

    def SetSize(self, *args):
        value = args[0]
        if isinstance(value, wx.Rect):
            self.position = wx.Point(value.x, value.y)
            self.size = wx.Size(value.width, value.height)
        else:
            self.size = wx.Size(*value)

    def GetRect(self):
        return wx.Rect(
            self.position.x, self.position.y, self.size.width, self.size.height
        )

    def GetPosition(self):
        return self.position

    def Show(self):
        pass

    def Raise(self):
        pass

    def window_open(self):
        pass

    def Maximize(self):
        self.maximized = True

    def Iconize(self):
        pass


class TestMainWindowBounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import wxmmain

        cls.main = wxmmain

    def restore(self, window, displays, force_maximized=False, system="Darwin"):
        class FakeDisplay:
            @staticmethod
            def GetCount():
                return len(displays)

            @staticmethod
            def GetFromWindow(window):
                return 0 if displays else wx.NOT_FOUND

            def __init__(self, index):
                self.index = index

            def GetGeometry(self):
                return displays[self.index][0]

            def GetClientArea(self):
                return displays[self.index][1]

        window._fit_window_to_work_area = (
            lambda: self.main.MeerK40t._fit_window_to_work_area(window)
        )
        with patch.object(wx, "Display", FakeDisplay):
            with patch.object(self.main.platform, "system", return_value=system):
                self.main.MeerK40t.RestoreWindowState(
                    window, force_maximized=force_maximized
                )
                self.main.MWindow.module_open(window)

    def test_restored_window_moves_above_dock(self):
        display = [(wx.Rect(0, 0, 1440, 900), wx.Rect(0, 25, 1440, 775))]
        window = FakeWindow((80, 300), (1200, 600))
        self.restore(window, display)
        self.assertEqual(window.GetRect(), wx.Rect(80, 200, 1200, 600))

    def test_oversized_window_fits_work_area_on_secondary_display(self):
        displays = [
            (wx.Rect(0, 0, 1440, 900), wx.Rect(0, 25, 1440, 775)),
            (wx.Rect(-1920, 0, 1920, 1080), wx.Rect(-1920, 0, 1920, 1000)),
        ]
        window = FakeWindow((-1900, 100), (1800, 1100))
        self.restore(window, displays)
        self.assertEqual(window.GetRect(), wx.Rect(-1900, 0, 1800, 1000))

    def test_visible_window_and_maximize_are_preserved(self):
        display = [(wx.Rect(0, 0, 1440, 900), wx.Rect(0, 25, 1440, 775))]
        window = FakeWindow((100, 100), (800, 600))
        self.restore(window, display, force_maximized=True)
        self.assertEqual(window.GetRect(), wx.Rect(100, 100, 800, 600))
        self.assertTrue(window.maximized)

    def test_default_window_fits_work_area_and_side_dock(self):
        display = [(wx.Rect(0, 0, 1440, 900), wx.Rect(80, 25, 1360, 875))]
        window = FakeWindow(None, None)
        self.restore(window, display)
        self.assertEqual(window.GetRect(), wx.Rect(80, 25, 1360, 875))

    def test_other_platforms_keep_existing_window_bounds(self):
        display = [(wx.Rect(0, 0, 1440, 900), wx.Rect(0, 25, 1440, 775))]
        window = FakeWindow((80, 300), (1200, 600))
        self.restore(window, display, system="Linux")
        self.assertEqual(window.GetRect(), wx.Rect(80, 300, 1200, 600))

    def test_no_display_uses_existing_fallback(self):
        window = FakeWindow(None, None)
        self.restore(window, [])
        self.assertEqual(window.GetRect(), wx.Rect(0, 0, 1024, 768))
