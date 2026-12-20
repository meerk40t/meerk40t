import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import wx

from meerk40t.core.planner import STAGE_PLAN_BLOB
class TestRuidaUploadUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)
        from meerk40t.gui import laserpanel

        cls.laserpanel = laserpanel

    def setUp(self):
        themes = SimpleNamespace(
            set_window_colors=lambda window: None,
            get=lambda name: wx.Colour("white"),
        )
        self.frame = wx.Frame(None)
        self.frame.context = SimpleNamespace(themes=themes)
        self.messages = []
        self.workers = []
        self.device = SimpleNamespace(
            interface="udp",
            address="controller",
            active_session=SimpleNamespace(interface="udp", connected=True),
            upload_plan=Mock(),
            upload_file=Mock(),
        )
        self.plan = [object()]
        planner = SimpleNamespace(
            _plan={"test": SimpleNamespace(plan=self.plan)},
            has_content=lambda name: True,
            get_plan_stage=lambda name: ({STAGE_PLAN_BLOB: 1}, ""),
        )
        self.context = SimpleNamespace(
            themes=themes,
            device=self.device,
            planner=planner,
            kernel=SimpleNamespace(channel=lambda name: self.messages.append),
            threaded=lambda func, **kwargs: self.workers.append(func),
        )

        def setting(kind, name, default):
            if not hasattr(self.context, name):
                setattr(self.context, name, default)
            return getattr(self.context, name)

        self.context.setting = setting
        self.panel = self.laserpanel.JobPanel(self.frame, context=self.context)
        row = self.panel.list_plan.InsertItem(0, "1")
        self.panel.list_plan.SetItem(row, 1, "test")
        self.panel.list_plan.Select(row)
        self.panel.on_selection(None)

    def tearDown(self):
        self.frame.Destroy()

    def dialog(self, **values):
        dialog = MagicMock()
        dialog.__enter__.return_value = dialog
        dialog.ShowModal.return_value = wx.ID_OK
        for name, value in values.items():
            getattr(dialog, name).return_value = value
        return dialog

    def test_selected_plan_and_existing_file_upload_after_confirmation(self):
        for source in (0, 1):
            with self.subTest(source=source):
                if source == 1:
                    self.panel.list_plan.Select(0, on=0)
                    self.panel.on_selection(None)
                future = Future()
                future.set_result(None)
                self.device.upload_plan.return_value = future
                self.device.upload_file.return_value = future
                choice = self.dialog(GetSelection=source)
                filename = self.dialog(GetValue="TEST")
                file_dialog = self.dialog(GetPath="/tmp/job.rd")
                with patch.object(
                    self.laserpanel.wx, "SingleChoiceDialog", return_value=choice
                ), patch.object(
                    self.laserpanel.wx, "TextEntryDialog", return_value=filename
                ), patch.object(
                    self.laserpanel.wx, "FileDialog", return_value=file_dialog
                ), patch.object(
                    self.laserpanel.wx, "MessageBox", return_value=wx.YES
                ), patch.object(
                    self.laserpanel.wx,
                    "CallAfter",
                    side_effect=lambda func, *args: func(*args),
                ):
                    self.panel.on_upload(None)
                    self.assertTrue(self.panel._upload_in_progress)
                    self.assertFalse(self.panel.btn_spool.IsEnabled())
                    self.panel.on_spool_plan(None)
                    self.assertEqual(len(self.workers), 1)
                    self.workers.pop()()
                self.assertFalse(self.panel._upload_in_progress)
                if source == 0:
                    self.device.upload_plan.assert_called_once_with(
                        "TEST", tuple(self.plan)
                    )
                    self.device.upload_file.assert_not_called()
                else:
                    self.device.upload_file.assert_called_once_with(
                        "TEST", "/tmp/job.rd"
                    )
                    self.device.upload_plan.assert_not_called()
                self.assertIn("storage", self.messages[-1])
                self.device.upload_plan.reset_mock()
                self.device.upload_file.reset_mock()

    def test_declined_warning_never_queues_upload(self):
        with patch.object(
            self.laserpanel.wx,
            "SingleChoiceDialog",
            return_value=self.dialog(GetSelection=0),
        ), patch.object(
            self.laserpanel.wx,
            "TextEntryDialog",
            return_value=self.dialog(GetValue="TEST"),
        ), patch.object(self.laserpanel.wx, "MessageBox", return_value=wx.NO):
            self.panel.on_upload(None)
        self.assertEqual(self.workers, [])
        self.device.upload_plan.assert_not_called()

    def test_invalid_filename_and_disconnected_session_never_queue(self):
        with patch.object(
            self.laserpanel.wx,
            "SingleChoiceDialog",
            return_value=self.dialog(GetSelection=0),
        ), patch.object(
            self.laserpanel.wx,
            "TextEntryDialog",
            return_value=self.dialog(GetValue="too-long-name"),
        ), patch.object(self.laserpanel.wx, "MessageBox") as message:
            self.panel.on_upload(None)
        self.assertIn("Invalid controller filename", message.call_args.args[0])
        self.device.active_session.connected = False
        with patch.object(self.laserpanel.wx, "MessageBox") as message:
            self.panel.on_upload(None)
        self.assertIn("Networked", message.call_args.args[0])
        self.assertEqual(self.workers, [])

    def test_upload_error_reports_unknown_controller_state(self):
        from meerk40t.ruida.ruidatransport import TransportError

        future = Future()
        future.set_exception(TransportError("test failure"))
        self.device.upload_file.return_value = future
        with patch.object(
            self.laserpanel.wx,
            "SingleChoiceDialog",
            return_value=self.dialog(GetSelection=1),
        ), patch.object(
            self.laserpanel.wx,
            "FileDialog",
            return_value=self.dialog(GetPath="/tmp/job.rd"),
        ), patch.object(
            self.laserpanel.wx,
            "TextEntryDialog",
            return_value=self.dialog(GetValue="TEST"),
        ), patch.object(
            self.laserpanel.wx, "MessageBox", return_value=wx.YES
        ) as message, patch.object(
            self.laserpanel.wx,
            "CallAfter",
            side_effect=lambda func, *args: func(*args),
        ):
            self.panel.on_upload(None)
            self.workers.pop()()
        self.assertFalse(self.panel._upload_in_progress)
        self.assertIn("state is unknown", message.call_args.args[0])
        self.assertIn("test failure", self.messages[-1])

    def test_unprepared_plan_and_other_devices_cannot_upload(self):
        self.context.planner.get_plan_stage = lambda name: (None, "")
        with patch.object(
            self.laserpanel.wx,
            "SingleChoiceDialog",
            return_value=self.dialog(GetSelection=0),
        ), patch.object(self.laserpanel.wx, "MessageBox") as message:
            self.panel.on_upload(None)
        self.assertTrue(message.called)
        self.assertEqual(self.workers, [])
        self.context.device = SimpleNamespace(interface="usb")
        self.panel.on_selection(None)
        self.assertFalse(self.panel.btn_upload.IsShown())

    def test_spooling_stays_disabled_until_upload_status_is_idle(self):
        self.assertTrue(self.panel.btn_spool.IsEnabled())
        self.device.active_session.upload_blocks_spooling = True
        self.panel.on_selection(None)
        self.assertFalse(self.panel.btn_spool.IsEnabled())
        with patch.object(self.laserpanel.wx, "MessageBox") as message:
            self.panel.on_spool_plan(None)
        self.assertIn("report idle", message.call_args[0][0])
        self.device.active_session.upload_blocks_spooling = False
        self.panel.on_upload_status_changed("/")
        self.assertTrue(self.panel.btn_spool.IsEnabled())
        self.device.active_session = None
        self.device.driver = SimpleNamespace(
            controller=SimpleNamespace(_upload_waiting_for_idle=True)
        )
        self.panel.on_selection(None)
        self.assertFalse(self.panel.btn_spool.IsEnabled())
