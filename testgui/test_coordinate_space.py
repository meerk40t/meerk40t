"""Coordinate conversions at the UI boundary, without a window or a device."""

import unittest
from unittest.mock import Mock, patch

from meerk40t.core.space import CoordinateSystem
from meerk40t.core.units import UNITS_PER_MM as MM
from meerk40t.core.units import UNITS_PER_PIXEL, Length
from meerk40t.core.view import View
from meerk40t.gui.navigationpanels import MovePanel
from meerk40t.gui.position_mixin import PositionDimensionMixin
from meerk40t.gui.propertypanels.attributes import PositionSizePanel
from meerk40t.gui.scenewidgets.machineoriginwidget import MachineOriginWidget


class TestCoordinateSpace(unittest.TestCase):
    def setUp(self):
        space = CoordinateSystem.__new__(CoordinateSystem)
        space.signal = Mock()
        space.origin_x, space.origin_y = 0, 1
        space.right_positive, space.bottom_positive = True, False
        space.swap_xy = False
        space.update_bounds(0, 0, "750mm", "460mm")
        self.space = space
        self.context = Mock(space=space, units_name="mm")
        self.context.root.movepos0 = self.context.root.movepos1 = ""
        self.context.device.view = View("750mm", "460mm", dpi_x=25.4, dpi_y=25.4)
        self.context.device.view.transform(flip_y=True)
        self.context.device.path = "grbl"
        # Exercise the actual panel callbacks without creating a native window.
        self.panel = MovePanel.__new__(MovePanel)
        self.panel.context = self.context
        self.panel.Layout = Mock()
        self.panel.Refresh = Mock()
        self.panel.text_position_x = Mock()
        self.panel.text_position_y = Mock()
        self.panel.label_pos = Mock()
        self.panel.small_buttons = [Mock(), Mock()]
        self.context.device.current = (12 * MM, 50 * MM)
        for field in (self.panel.text_position_x, self.panel.text_position_y):
            field.GetValue.return_value = "0mm"
            field.SetValue.side_effect = lambda text, f=field: setattr(
                f.GetValue, "return_value", text
            )
        self.panel._rulers = space.rulers

    def test_corners_and_offset_origin(self):
        for x, y in ((0, 0), (0, 1), (1, 0), (1, 1), (0.5, 0.5)):
            self.space.origin_x, self.space.origin_y = x, y
            self.space.right_positive = x != 1
            self.space.bottom_positive = y != 1
            zero = self.space.origin_zero()
            self.assertEqual(self.space.scene_to_display(*zero), (0, 0))
            point = (50 * MM, 25 * MM)
            display = self.space.scene_to_display(*point)
            for a, b in zip(self.space.display_to_scene(*display), point):
                self.assertAlmostEqual(a, b)
            if x == y == 0:
                self.assertEqual(display, point)

    def test_navigation_round_trip(self):
        pos = (12 * MM, 50 * MM)
        self.context.device.current = pos
        MovePanel.update_position_info.__wrapped__(self.panel, "grbl", (0, 0, *pos))
        self.panel.label_pos.SetLabel.assert_called_once_with("12.0mm\n410.0mm")
        MovePanel.on_label_dclick(self.panel, None)
        for field, expected in (
            (self.panel.text_position_x, "12.0mm"),
            (self.panel.text_position_y, "410.0mm"),
        ):
            field.SetValue.assert_called_once_with(expected)
            field.GetValue.return_value = expected
        MovePanel.on_button_navigate_move_to(self.panel)
        command, x, y = self.context.call_args.args[0].split()
        self.assertEqual(command, "move")
        native = self.context.device.view.position(float(Length(x)), float(Length(y)))
        self.assertAlmostEqual(native[0], 12)
        self.assertAlmostEqual(native[1], 410)

    def test_selection_anchor(self):
        panel = PositionDimensionMixin()
        panel.context = self.context
        panel.position_x, panel.position_y = 5, 10
        panel.position_w, panel.position_h = 10, 20
        panel.offset_x, panel.offset_y = 0.5, 1
        panel.conversion_x = panel.conversion_y = MM
        x, y = panel.calculate_reference_position()
        self.assertAlmostEqual(x, 10)
        self.assertAlmostEqual(y, 430)

    def test_selection_input_preserves_anchor_and_size(self):
        panel = PositionDimensionMixin()
        panel.context = self.context
        panel.position_x, panel.position_y = 5, 10
        panel.position_w, panel.position_h = 10, 20
        panel.offset_x, panel.offset_y = 0.5, 1
        panel.conversion_x = panel.conversion_y = MM
        panel.set_reference_coordinate("y", "40cm")
        self.assertAlmostEqual(panel.position_y, 40)
        panel.set_reference_coordinate("x", "15")
        self.assertAlmostEqual(panel.position_x, 10)
        self.assertEqual((panel.position_w, panel.position_h), (10, 20))

    def test_preset_remains_at_same_scene_point(self):
        self.panel.text_position_x.GetValue.return_value = "12mm"
        self.panel.text_position_y.GetValue.return_value = "410mm"
        MovePanel.on_right(self.panel, 1)(Mock())
        self.assertEqual(self.context.root.movepos1, "12.0mm|50.0mm")
        self.space.origin_y, self.space.bottom_positive = 0, True
        MovePanel.on_left(self.panel, 1)(None)
        self.panel.text_position_y.SetValue.assert_called_with("50.0mm")

    def test_bounds_checked_after_conversion(self):
        self.panel.text_position_x.GetValue.return_value = "12mm"
        self.panel.text_position_y.GetValue.return_value = "461mm"
        with patch("meerk40t.gui.navigationpanels.wx.MessageDialog") as dialog:
            MovePanel.on_button_navigate_move_to(self.panel)
            dialog.assert_called_once()
        self.context.assert_not_called()

    def test_bed_resize(self):
        self.space.update_bounds(0, 0, "750mm", "430mm")
        self.assertAlmostEqual(self.space.scene_to_display(0, 50 * MM)[1] / MM, 380)
        self.assertAlmostEqual(self.space.display_to_scene(0, 0)[1] / MM, 430)

    def test_properties_edit_moves_in_scene_direction(self):
        panel = Mock(context=self.context, offset_x=0, offset_y=1)
        node = Mock(bounds=(5 * MM, 10 * MM, 15 * MM, 30 * MM))
        PositionSizePanel._do_set_widgets(panel, node)
        panel.text_y.SetValue.assert_called_with("430.0mm")
        panel.text_y.GetValue.return_value = "420mm"
        panel.text_x.GetValue.return_value = "5mm"
        PositionSizePanel.translate_it(panel)
        dx, dy = node.translated.call_args.args
        self.assertAlmostEqual(dx, 0)
        self.assertAlmostEqual(dy / MM, 10)

    def test_y_arrow_starts_at_bottom_and_points_up(self):
        widget, gc = Mock(), Mock()
        widget.scene.context = self.context
        self.context.draw_mode = 0
        gc.GetTransform.return_value.Get.return_value = (2, 0, 0, 2, 0, 0)
        x_path, y_path = Mock(), Mock()
        gc.CreatePath.side_effect = [x_path, y_path]
        MachineOriginWidget.process_draw(widget, gc)
        start = y_path.MoveToPoint.call_args_list[0].args[0]
        end = y_path.AddLineToPoint.call_args_list[0].args[0]
        self.assertAlmostEqual(start[1] / MM, 460)
        self.assertLess(end[1], start[1])

    def test_coordinate_change_preserves_pending_move_and_stationary_readout(self):
        self.panel.text_position_x.SetValue("12mm")
        self.panel.text_position_y.SetValue("410mm")
        self.panel.pane_show()
        callbacks = dict(call.args for call in self.context.listen.call_args_list)
        self.space.origin_y, self.space.bottom_positive = 0, True
        self.space.update(None)
        self.space.signal.assert_any_call("space;changed")
        callbacks["space;changed"]("space")
        self.context.assert_not_called()
        self.panel.label_pos.SetLabel.assert_called_with("12.0mm\n50.0mm")
        self.assertEqual(self.panel.text_position_y.GetValue(), "50.0mm")
        self.panel.on_button_navigate_move_to()
        self.context.assert_called_once_with("move 12.0mm 50.0mm\n")
        self.panel.pane_hide()
        self.context.unlisten.assert_any_call(
            "space;changed", callbacks["space;changed"]
        )

    def test_move_before_deferred_notification(self):
        self.panel.text_position_y.SetValue("410mm")
        self.space.origin_y, self.space.bottom_positive = 0, True
        self.panel.on_button_navigate_move_to()
        self.context.assert_called_once_with("move 0.0mm 50.0mm\n")

    def test_hidden_pane_preserves_percentage_target_across_resize(self):
        self.panel.text_position_y.SetValue("50%")
        self.space.update_bounds(0, 0, "750mm", "430mm")
        self.panel.pane_show()
        self.assertEqual(self.panel.text_position_y.GetValue(), "200.0mm")
        self.panel.on_button_navigate_move_to()
        self.context.assert_called_once_with("move 0.0mm 230.0mm\n")

    def test_preset_and_move_parse_identically(self):
        self.panel.text_position_x.SetValue("96")
        self.panel.text_position_y.SetValue("25%")
        self.panel.on_right(0)(Mock())
        self.panel.on_button_navigate_move_to()
        x = Length(amount=96 * UNITS_PER_PIXEL).length_mm
        self.assertEqual(self.context.root.movepos0, f"{x}|345.0mm")
        self.context.assert_called_once_with(f"move {x} 345.0mm\n")

    def test_percentage_uses_unscaled_dimension(self):
        panel = PositionDimensionMixin()
        panel._init_position_state()
        panel.context = self.context
        panel.conversion_y = MM
        self.context.device.view.height = str(460 * MM)
        panel.set_reference_coordinate("y", "25%")
        self.assertAlmostEqual(panel.position_y, 345)

    def test_status_uses_same_scene_position_as_double_click(self):
        self.context.device.view.transform(flip_y=True, user_scale_y=1.1)
        self.context.device.current = self.context.device.view.iposition(12, 410)
        self.panel.pane_show()
        callbacks = dict(call.args for call in self.context.listen.call_args_list)
        callbacks["status;position"]("grbl", (0, 0, 12 * MM, 55 * MM))
        self.panel.on_label_dclick(None)
        self.panel.label_pos.SetLabel.assert_called_with("12.0mm\n372.7mm")
        self.assertEqual(self.panel.text_position_y.GetValue(), "372.7mm")

    def test_incomplete_target_is_cleared_on_direction_change(self):
        self.panel.text_position_x.SetValue("12mm")
        self.panel.text_position_y.SetValue("")
        self.space.bottom_positive = True
        self.panel.on_space_changed()
        self.assertEqual(self.panel.text_position_x.GetValue(), "")
        self.assertEqual(self.panel.text_position_y.GetValue(), "")
        self.panel.on_button_navigate_move_to()
        self.context.assert_not_called()

    def test_direction_change_updates_tooltip_without_changing_preset(self):
        self.context.root.movepos0 = "10mm|50mm"
        self.space.origin_x, self.space.right_positive = 1, False
        self.panel.on_space_changed()
        tip = self.panel.small_buttons[0].SetToolTip.call_args.args[0]
        self.assertIn("740.0mm, 410.0mm", tip)
        self.panel.on_left(0)(None)
        self.context.assert_called_once_with("move 10.0mm 50.0mm\n")
