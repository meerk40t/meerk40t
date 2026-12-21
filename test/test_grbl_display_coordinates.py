"""GRBL position reports and motion in a bottom-left coordinate space."""

import unittest

from test import bootstrap

from meerk40t.core.units import UNITS_PER_MM


class TestGrblDisplayCoordinates(unittest.TestCase):
    def test_status_to_display_and_back(self):
        kernel = bootstrap.bootstrap(profile="TestGrblDisplayCoordinates")
        self.addCleanup(kernel)
        kernel.console("service device start -i grbl 0\n")
        device = kernel.device
        output = []
        device.driver.out_pipe = output.append
        device.driver.out_real = output.append
        device.bedwidth = "750mm"
        device.bedheight = "460mm"
        device.flip_y = True
        device.home_corner = "bottom-left"
        device.realize()
        kernel.process_queue()
        space = kernel.space
        device.controller._process_status_message(
            "<Idle|MPos:12.000,410.000,0.000,0.000|FS:0,0>"
        )
        scene = device.current
        self.assertAlmostEqual(scene[1] / UNITS_PER_MM, 50)
        self.assertEqual(space.scene_to_display(*scene), scene)
        device.driver.move_abs(*scene)
        original_move = output[-1]

        space.origin_y = 1
        space.bottom_positive = False
        space.update(None)
        display = space.scene_to_display(*device.current)
        self.assertAlmostEqual(display[0] / UNITS_PER_MM, 12)
        self.assertAlmostEqual(display[1] / UNITS_PER_MM, 410)
        device.driver.move_abs(*space.display_to_scene(*display))
        self.assertIn("X12.000 Y410.000", output[-1])
        # The first move also sets the modal feed and power.
        self.assertEqual(output[-1].split()[:3], original_move.split()[:3])
