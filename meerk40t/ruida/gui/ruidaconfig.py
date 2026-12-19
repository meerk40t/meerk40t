import time
from concurrent.futures import CancelledError

import wx

from meerk40t.device.gui.defaultactions import DefaultActionPanel
from meerk40t.device.gui.effectspanel import EffectsPanel
from meerk40t.device.gui.formatterpanel import FormatterPanel
from meerk40t.device.gui.warningpanel import WarningPanel
from meerk40t.gui.choicepropertypanel import ChoicePropertyPanel
from meerk40t.gui.icons import icons8_administrative_tools
from meerk40t.gui.mwindow import MWindow
from meerk40t.gui.wxutils import (
    ScrolledPanel,
    StaticBoxSizer,
    TextCtrl,
    apply_settings_surface_colors,
    dip_size,
    set_color_according_to_theme,
    update_settings_tab_colors,
    wxButton,
    wxStaticText,
)
from meerk40t.kernel import signal_listener
from meerk40t.ruida.ruidatransport import TransportError, TransportTimeout

_ = wx.GetTranslation


class ConfigurationUdp(wx.Panel):
    def __init__(self, *args, context=None, **kwds):
        # begin wxGlade: ConfigurationTcp.__init__
        kwds["style"] = kwds.get("style", 0)
        wx.Panel.__init__(self, *args, **kwds)
        self.context = context
        self.context.themes.set_window_colors(self)
        self._test_session = None
        self._test_future = None
        self._test_timer = wx.Timer(self)

        sizer_13 = StaticBoxSizer(self, wx.ID_ANY, _("UDP Settings"), wx.HORIZONTAL)

        h_sizer_y1 = StaticBoxSizer(self, wx.ID_ANY, _("Address"), wx.VERTICAL)
        sizer_13.Add(h_sizer_y1, 3, wx.EXPAND, 0)

        self.text_address = TextCtrl(self, wx.ID_ANY, "", style=wx.TE_PROCESS_ENTER)
        self.text_address.SetMinSize(dip_size(self, 75, -1))
        self.text_address.SetToolTip(_("IP/hostname of the server computer"))
        h_sizer_y1.Add(self.text_address, 1, wx.EXPAND, 0)

        self.button_test = wxButton(self, wx.ID_ANY, _("Test Connection"))
        self.button_test.SetToolTip(
            _("Send a UDP enquiry using the active Ruida connection.")
        )
        self.label_test_result = wxStaticText(self, wx.ID_ANY, "")

        sizer_main = wx.BoxSizer(wx.VERTICAL)
        sizer_main.Add(sizer_13, 0, wx.EXPAND, 0)
        sizer_main.Add(self.button_test, 0, wx.TOP, 5)
        sizer_main.Add(self.label_test_result, 0, wx.EXPAND | wx.TOP, 5)
        self.SetSizer(sizer_main)

        self.Layout()

        self.text_address.SetActionRoutine(self.on_text_address)
        self.Bind(wx.EVT_BUTTON, self.on_test_connection, self.button_test)
        self.Bind(wx.EVT_TIMER, self.on_test_timer, self._test_timer)
        self.Bind(wx.EVT_WINDOW_DESTROY, self.on_destroy)
        # end wxGlade
        self.text_address.SetValue(self.context.address)

    def pane_show(self):
        pass

    def pane_hide(self):
        self._cancel_test(report_stopped=True)

    def on_text_address(self):
        self.context.address = self.text_address.GetValue()

    def _log_test_result(self, message, address):
        if address:
            output = _("Ruida UDP connection test for {address}: {message}").format(
                address=address, message=message
            )
        else:
            output = _("Ruida UDP connection test: {message}").format(message=message)
        self.context.channel("console")(output)

    def _show_test_result(self, message, address):
        self.label_test_result.SetLabel(message)
        self.label_test_result.Wrap(dip_size(self, 340, -1)[0])
        self.Layout()
        self.GetParent().Layout()
        self.GetParent().FitInside()
        self._log_test_result(message, address)

    def _cancel_test(self, report_stopped=False):
        self._test_timer.Stop()
        if self._test_future is not None:
            self._test_future.cancel()
        if report_stopped and self._test_session is not None:
            self._log_test_result(_("Test monitoring stopped."), self._test_address)
        self._test_future = None
        self._test_session = None
        self.button_test.Enable(True)

    def on_destroy(self, event):
        if event.GetEventObject() is self:
            self._cancel_test(report_stopped=True)
        event.Skip()

    def on_test_connection(self, event):
        address = self.text_address.GetValue().strip()
        if not address:
            self._show_test_result(
                _("Enter a controller address before testing."), address
            )
            return
        self.context.address = address
        session = self.context.active_session
        if session is None or session.interface != "udp":
            self._show_test_result(
                _("No UDP session is active. Select Networked and try again."), address
            )
            return
        self._test_session = session
        self._test_address = address
        self._test_deadline = time.monotonic() + 6
        self.button_test.Enable(False)
        self._show_test_result(_("Testing the UDP connection..."), address)
        self._test_timer.Start(100)
        self.on_test_timer(None)

    def on_test_timer(self, event):
        session = self._test_session
        if session is None:
            return
        message = None
        if self.context.active_session is not session:
            message = _("The active connection changed; test again.")
        elif self.text_address.GetValue().strip() != self._test_address:
            message = _("The controller address changed; test again.")
        elif session.transport is not None and (
            session.transport.send_address != self._test_address
        ):
            message = _(
                "The active connection uses a different address. "
                "When the laser is idle, switch to USB and back to Networked, "
                "then test again."
            )
        elif self._test_future is not None and self._test_future.done():
            try:
                self._test_future.result()
            except TransportTimeout:
                message = _("No UDP acknowledgment received. Check the connection.")
            except (
                CancelledError,
                ConnectionError,
                OSError,
                TransportError,
            ) as e:
                message = _("UDP connection test failed: {error}").format(error=str(e))
            else:
                message = _(
                    "UDP acknowledgment received. Device identity and job upload "
                    "were not verified."
                )
        elif time.monotonic() >= self._test_deadline:
            message = _(
                "UDP connection test timed out. The controller may be unavailable "
                "or the connection busy."
            )
        elif self._test_future is None and session.connected:
            try:
                self._test_future = session.queue_connection_test(self._test_address)
            except (ConnectionError, TransportError) as e:
                message = _("UDP connection test failed: {error}").format(error=str(e))
        if message is not None:
            self._cancel_test()
            self._show_test_result(message, self._test_address)


class ConfigurationUsb(wx.Panel):
    '''Allow direct entry of serial port.

    On Linux this enables use of symlinks for devices to avoid having to
    re-enter the serial device when the cable has been pulled or the controller
    has been turned off. See the README for more information on how to
    configure UDEV to create the symlinks.
    '''
    def __init__(self, *args, context=None, **kwds):
        # begin wxGlade: ConfigurationTcp.__init__
        kwds["style"] = kwds.get("style", 0)
        wx.Panel.__init__(self, *args, **kwds)
        self.context = context
        self.context.themes.set_window_colors(self)

        sizer_13 = StaticBoxSizer(self, wx.ID_ANY, _("USB Settings"), wx.HORIZONTAL)

        h_sizer_y1 = StaticBoxSizer(self, wx.ID_ANY, _("Serial Interface"), wx.VERTICAL)
        sizer_13.Add(h_sizer_y1, 3, wx.EXPAND, 0)

        self.text_serial_port = TextCtrl(self, wx.ID_ANY, "", style=wx.TE_PROCESS_ENTER)
        self.text_serial_port.SetMinSize(dip_size(self, 75, -1))
        self.text_serial_port.SetToolTip(_(
            'Serial port on the host.\n'
            'On Linux this is "/dev/<dev>"\n'
            'This allows use of symlinks using UDEV rules.\n'
            'On Windows this is "COM<n>"'))
        h_sizer_y1.Add(self.text_serial_port, 1, wx.EXPAND, 0)

        self.SetSizer(sizer_13)

        self.Layout()

        self.text_serial_port.SetActionRoutine(self.on_text_serial_port)
        # end wxGlade
        self.text_serial_port.SetValue(self.context.serial_port)

    def pane_show(self):
        pass

    def pane_hide(self):
        pass

    def on_text_serial_port(self):
        self.context.serial_port = self.text_serial_port.GetValue()


class ConfigurationInterfacePanel(ScrolledPanel):
    def __init__(self, *args, context=None, **kwds):
        # begin wxGlade: ConfigurationInterfacePanel.__init__
        kwds["style"] = kwds.get("style", 0)
        ScrolledPanel.__init__(self, *args, **kwds)
        self.context = context
        self.context.themes.set_window_colors(self)

        sizer_page_1 = wx.BoxSizer(wx.VERTICAL)

        sizer_interface = StaticBoxSizer(self, wx.ID_ANY, _("Interface"), wx.VERTICAL)
        sizer_page_1.Add(sizer_interface, 0, wx.EXPAND, 0)

        sizer_interface_radio = wx.BoxSizer(wx.HORIZONTAL)
        sizer_interface.Add(sizer_interface_radio, 0, wx.EXPAND, 0)

        self.radio_usb = wx.RadioButton(self, wx.ID_ANY, _("USB"), style=wx.RB_GROUP)
        set_color_according_to_theme(self.radio_usb, "preferences_bg", "win_fg")
        self.radio_usb.SetValue(1)
        self.radio_usb.SetToolTip(
            _(
                "Select this if you have an m2-nano controller physically connected to this computer using a USB cable."
            )
        )
        sizer_interface_radio.Add(self.radio_usb, 1, wx.EXPAND, 0)

        self.radio_udp = wx.RadioButton(self, wx.ID_ANY, _("Networked"))
        set_color_according_to_theme(self.radio_udp, "preferences_bg", "win_fg")
        self.radio_udp.SetToolTip(
            _(
                "Select this to connect this instance of Meerk40t to another instance of Meerk40t running as a remote server."
            )
        )
        sizer_interface_radio.Add(self.radio_udp, 1, wx.EXPAND, 0)

        #self.radio_mock = wx.RadioButton(self, wx.ID_ANY, _("Mock"))
        #self.radio_mock.SetToolTip(
        #    _(
        #        "Select this only for debugging without a physical laser available. Execute a burn as if there was an m2-nano controller physically connected by USB."
        #    )
        #)
        #sizer_interface_radio.Add(self.radio_mock, 1, wx.EXPAND, 0)

        #self.panel_usb_config = ChoicePropertyPanel(
        #    self, wx.ID_ANY, context=self.context, choices="serial"
        #)
        self.panel_usb_config = ConfigurationUsb(self, wx.ID_ANY, context=self.context)

        sizer_page_1.Add(self.panel_usb_config, 5, wx.EXPAND, 1)

        self.panel_udp_config = ConfigurationUdp(self, wx.ID_ANY, context=self.context)
        sizer_page_1.Add(self.panel_udp_config, 0, wx.EXPAND, 0)

        self.SetSizer(sizer_page_1)

        self.Layout()

        self.Bind(wx.EVT_RADIOBUTTON, self.on_radio_interface, self.radio_usb)
        self.Bind(wx.EVT_RADIOBUTTON, self.on_radio_interface, self.radio_udp)
        #self.Bind(wx.EVT_RADIOBUTTON, self.on_radio_interface, self.radio_mock)
        # end wxGlade
        #if self.context.interface == "mock":
        #    self.panel_udp_config.Hide()
        #    self.panel_usb_config.Hide()
        #    self.radio_mock.SetValue(True)
        if self.context.interface == "udp":
            self.panel_usb_config.Hide()
            self.radio_udp.SetValue(True)
        else:
            self.radio_usb.SetValue(True)
            self.panel_udp_config.Hide()
        self.SetupScrolling()

    def pane_show(self):
        self.panel_usb_config.pane_show()
        self.panel_udp_config.pane_show()

    def pane_hide(self):
        self.panel_usb_config.pane_hide()
        self.panel_udp_config.pane_hide()

    def on_radio_interface(
        self, event
    ):  # wxGlade: ConfigurationInterfacePanel.<event_handler>
        if self.radio_usb.GetValue():
            self.panel_udp_config.pane_hide()
            self.panel_udp_config.Hide()
            self.panel_usb_config.Show()
            self.context.interface = "usb"
            self.context(".interface_update\n")
        if self.radio_udp.GetValue():
            self.panel_udp_config.Show()
            self.panel_usb_config.Hide()
            self.context.interface = "udp"
            self.context(".interface_update\n")
        #if self.radio_mock.GetValue():
        #    self.panel_udp_config.Hide()
        #    self.panel_usb_config.Hide()
        #    self.context.interface = "mock"
        #    self.context(".interface_update\n")
        self.Layout()


class RuidaConfiguration(MWindow):
    def __init__(self, *args, **kwds):
        super().__init__(420, 570, *args, **kwds)
        self.context = self.context.device
        _icon = wx.NullIcon
        _icon.CopyFromBitmap(icons8_administrative_tools.GetBitmap())
        self.SetIcon(_icon)
        self.SetTitle(_("Ruida-Configuration"))

        self.notebook_main = wx.aui.AuiNotebook(
            self,
            -1,
            style=wx.aui.AUI_NB_TAB_EXTERNAL_MOVE
            | wx.aui.AUI_NB_SCROLL_BUTTONS
            | wx.aui.AUI_NB_TAB_SPLIT
            | wx.aui.AUI_NB_TAB_MOVE,
        )
        self.window_context.themes.set_window_colors(self.notebook_main)
        update_settings_tab_colors(self.notebook_main, self.window_context.themes)

        self.sizer.Add(self.notebook_main, 1, wx.EXPAND, 0)

        options = (("bed_dim", "Ruida"),)
        self.panels = []
        for item in options:
            section = item[0]
            pagetitle = _(item[1])
            addpanel = section
            if addpanel:
                newpanel = ChoicePropertyPanel(
                    self, wx.ID_ANY, context=self.context, choices=section
                )
                self.panels.append(newpanel)
                newpanel.Reparent(self.notebook_main)
                self.notebook_main.AddPage(newpanel, pagetitle)

        panel_interface = ConfigurationInterfacePanel(
            self.notebook_main, wx.ID_ANY, context=self.context
        )
        self.panels.append(panel_interface)
        panel_interface.Reparent(self.notebook_main)
        self.notebook_main.AddPage(panel_interface, _("Interface"))

        panel_config = ChoicePropertyPanel(
            self.notebook_main,
            wx.ID_ANY,
            context=self.context,
            choices=("ruida-global", "ruida-magic"),
        )
        self.panels.append(panel_config)
        panel_config.Reparent(self.notebook_main)
        self.notebook_main.AddPage(panel_config, _("Configuration"))

        panel_effects = ChoicePropertyPanel(
            self.notebook_main, wx.ID_ANY, context=self.context, choices="ruida-effects"
        )
        self.panels.append(panel_effects)
        panel_effects.Reparent(self.notebook_main)
        self.notebook_main.AddPage(panel_effects, _("Effects"))

        panel_defaults = ChoicePropertyPanel(
            self.notebook_main,
            wx.ID_ANY,
            context=self.context,
            choices="ruida-defaults",
        )
        self.panels.append(panel_defaults)
        panel_defaults.Reparent(self.notebook_main)
        self.notebook_main.AddPage(panel_defaults, _("Operation Defaults"))

        newpanel = WarningPanel(self, id=wx.ID_ANY, context=self.context)
        self.panels.append(newpanel)
        newpanel.Reparent(self.notebook_main)
        self.notebook_main.AddPage(newpanel, _("Warning"))

        newpanel = DefaultActionPanel(self, id=wx.ID_ANY, context=self.context)
        self.panels.append(newpanel)
        newpanel.Reparent(self.notebook_main)
        self.notebook_main.AddPage(newpanel, _("Default Actions"))

        newpanel = FormatterPanel(self, id=wx.ID_ANY, context=self.context)
        self.panels.append(newpanel)
        newpanel.Reparent(self.notebook_main)
        self.notebook_main.AddPage(newpanel, _("Display Options"))

        apply_settings_surface_colors(self, self.window_context.themes)
        self.Layout()
        for panel in self.panels:
            self.add_module_delegate(panel)

    def window_close(self):
        for panel in self.panels:
            panel.pane_hide()

    @signal_listener("theme")
    def on_theme_changed(self, origin, *args):
        update_settings_tab_colors(self.notebook_main, self.window_context.themes)

    def window_open(self):
        for panel in self.panels:
            panel.pane_show()

    def window_preserve(self):
        return False

    @staticmethod
    def submenu():
        # Hint for translation: _("Device-Settings"), _("Configuration")
        return "Device-Settings", "Configuration"

    @staticmethod
    def helptext():
        return _("Display the device configuration window")

    @signal_listener("activate;device")
    def on_device_changes(self, *args):
        # Device activated, make sure we are still fine...
        if self.context.device.name != "RuidaDevice":
            wx.CallAfter(self.Close)
