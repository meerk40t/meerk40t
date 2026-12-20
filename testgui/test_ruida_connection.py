import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock, patch

import wx

from meerk40t.kernel import Kernel
from meerk40t.ruida.gui.ruidaconfig import ConfigurationUdp


class TestRuidaConnectionUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)

    def setUp(self):
        self.themes = SimpleNamespace(
            set_window_colors=lambda window: None,
            get=lambda name: wx.WHITE,
            dark=False,
        )
        self.frame = wx.Frame(None)
        self.frame.context = SimpleNamespace(themes=self.themes)

    def tearDown(self):
        self.frame.Destroy()

    def test_connection_feedback_and_cancellation(self):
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

    def test_connection_test_appears_in_console(self):
        from meerk40t.gui.consolepanel import ConsolePanel

        kernel = Kernel("ConsoleTest", "1", "ConsoleTest", ignore_settings=True)
        self.addCleanup(kernel)
        context = SimpleNamespace(
            themes=self.themes,
            kernel=SimpleNamespace(match=lambda pattern: []),
            setting=lambda kind, name, default: default,
            channel=kernel.channel,
            process_console_in_realtime=True,
        )
        future = Future()
        session = SimpleNamespace(
            interface="udp",
            connected=True,
            transport=SimpleNamespace(send_address="controller"),
            queue_connection_test=Mock(return_value=future),
        )
        device = SimpleNamespace(
            themes=self.themes,
            channel=kernel.channel,
            address="controller",
            active_session=session,
        )
        with patch.object(ConsolePanel, "load_log"):
            console = ConsolePanel(self.frame, context=context)
        console.pane_show()
        try:
            panel = ConfigurationUdp(self.frame, context=device)
            panel.on_test_connection(None)
            future.set_result(None)
            panel.on_test_timer(None)
            output = console.text_main.GetValue()
            self.assertIn("for controller: Testing the UDP connection", output)
            self.assertIn("UDP acknowledgment received", output)
            self.assertIn("job upload were not verified", output)
        finally:
            console.pane_hide()
