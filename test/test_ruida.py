import unittest
from unittest.mock import Mock, patch

state = 0


class TestRuida(unittest.TestCase):
    def test_interface_shutdown_and_upload_recovery(self):
        from meerk40t.ruida.rdjob import RDJob
        from test import bootstrap

        with patch("meerk40t.ruida.driver.RuidaController") as controller, patch(
            "meerk40t.ruida.device.RuidaSession"
        ) as session_factory:
            controller.return_value.job = RDJob()
            controller.return_value._upload_recovery_required = False
            old = session_factory.return_value
            old.interface = "usb"
            old.connected = False
            old.is_busy = False
            old.shutdown.return_value = False
            kernel = bootstrap.bootstrap(profile="MeerK40t_TEST_ruida_interface")
            try:
                kernel.console("service device start -i ruida 0\n")
                device = kernel.device
                device.interface = "udp"
                device(".interface_update\n")
                self.assertIs(device.active_session, old)
                self.assertEqual(session_factory.call_count, 1)
                controller.return_value.resume_monitor.assert_called()

                replacement = Mock(interface="udp", connected=False, is_busy=False)
                session_factory.return_value = replacement
                old.shutdown.return_value = True
                device(".interface_update\n")
                self.assertIs(device.active_session, replacement)
                self.assertEqual(session_factory.call_count, 2)

                control = controller.return_value
                control._upload_recovery_required = True
                device.interface = "usb"
                device(".interface_update\n")
                self.assertIs(device.active_session, replacement)
                device.interface = "udp"
                replacement.shutdown.return_value = True
                with device.spooler._lock:
                    device.spooler.queue.append(Mock(priority=0, enabled=True))
                device("ruida_recover\n")
                self.assertIs(device.active_session, replacement)
                self.assertTrue(control._upload_recovery_required)
                with device.spooler._lock:
                    device.spooler.queue.clear()
                next_session = Mock(interface="udp", connected=False, is_busy=False)
                session_factory.return_value = next_session
                control._send_thread = None
                replacement.shutdown.return_value = False
                device("ruida_recover\n")
                self.assertIs(device.active_session, replacement)
                replacement.shutdown.return_value = True
                device("ruida_recover\n")
                self.assertIs(device.active_session, next_session)
                self.assertFalse(control._upload_recovery_required)
                self.assertTrue(control._upload_waiting_for_idle)
                self.assertIsNone(control.machine_status)
            finally:
                kernel()

    def test_device_uploads_plan_and_existing_rd_file(self):
        import tempfile
        from pathlib import Path
        from types import MethodType, SimpleNamespace

        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.device import RuidaDevice
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import encode_bytes
        from meerk40t.ruida.ruidatransport import TransportError

        session = Mock()
        device = SimpleNamespace(
            interface="udp", active_session=session, magic=0x88, interpolate=5
        )
        device.kernel = SimpleNamespace(device=device)
        device._upload_data = MethodType(RuidaDevice._upload_data, device)
        plan = CutCode(
            [LineCut((0, 0), (100, 100), settings={"speed": 10, "power": 100})]
        )
        expected = build_upload_job(plan, magic=0x88, interpolate=5)

        future = RuidaDevice.upload_plan(device, "TEST", plan)
        self.assertIs(future, session._queue_named_upload.return_value)
        session._queue_named_upload.assert_called_once_with("TEST", expected)
        session.reset_mock()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "job.rd"
            path.write_bytes(encode_bytes(expected))
            future = RuidaDevice.upload_file(device, "FILE", path)
            self.assertIs(future, session._queue_named_upload.return_value)
            session._queue_named_upload.assert_called_once_with("FILE", expected)
            session.reset_mock()
            device.interface = "usb"
            with self.assertRaises(TransportError):
                RuidaDevice.upload_file(device, "FILE", path)
            session._queue_named_upload.assert_not_called()
        device.interface = "udp"
        with patch("meerk40t.ruida.device.build_upload_job") as build:
            def switch_device(*args, **kwargs):
                device.kernel.device = object()
                return expected

            build.side_effect = switch_device
            with self.assertRaises(TransportError):
                RuidaDevice.upload_plan(device, "TEST", plan)
        session._queue_named_upload.assert_not_called()

    def test_export_plan_is_offline_and_does_not_overwrite_on_error(self):
        import os
        import tempfile

        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import RDJob, decode_bytes
        from test import bootstrap

        with patch("meerk40t.ruida.driver.RuidaController") as controller, patch(
            "meerk40t.ruida.device.RuidaSession"
        ) as session:
            controller.return_value.job = RDJob()
            controller.return_value._upload_recovery_required = False
            session.return_value.interface = "usb"
            session.return_value.connected = False
            session.return_value.is_busy = False
            kernel = bootstrap.bootstrap(profile="MeerK40t_TEST_ruida_export")
            try:
                kernel.console("service device start -i ruida 0\n")
                kernel.console(
                    "rect 2cm 2cm 1cm 1cm engrave -s 15 plan copy-selected "
                    "preprocess validate blob preopt optimize\n"
                )
                plan = kernel.planner.default_plan.plan
                expected = build_upload_job(
                    plan,
                    magic=kernel.device.magic,
                    interpolate=kernel.device.interpolate,
                )
                messages = []
                kernel.channel("console").watch(messages.append)
                with tempfile.TemporaryDirectory() as folder:
                    filename = os.path.join(folder, "export.rd")
                    kernel.console(f'plan save_job "{filename}"\n')
                    with open(filename, "rb") as f:
                        self.assertEqual(
                            decode_bytes(f.read(), kernel.device.magic), expected
                        )

                    kernel.console(f'plan save_job -m 17 "{filename}"\n')
                    with open(filename, "rb") as f:
                        self.assertEqual(decode_bytes(f.read(), 17), expected)

                    with open(filename, "wb") as f:
                        f.write(b"existing file")

                    real_tempfile = tempfile.NamedTemporaryFile

                    class FailingWrite:
                        def __init__(self, *args, **kwargs):
                            self.file = real_tempfile(*args, **kwargs)

                        def __enter__(self):
                            self.file.__enter__()
                            self.name = self.file.name
                            return self

                        def write(self, data):
                            self.file.write(data[:1])
                            raise OSError("disk full")

                        def __exit__(self, *args):
                            return self.file.__exit__(*args)

                    with patch(
                        "meerk40t.ruida.device.tempfile.NamedTemporaryFile",
                        side_effect=FailingWrite,
                    ):
                        kernel.console(f'plan save_job "{filename}"\n')
                    with open(filename, "rb") as f:
                        self.assertEqual(f.read(), b"existing file")
                    self.assertEqual(os.listdir(folder), ["export.rd"])
                    self.assertTrue(any("Could not save" in str(m) for m in messages))

                    plan.append(("home",))
                    kernel.console(f'plan save_job "{filename}"\n')
                    with open(filename, "rb") as f:
                        self.assertEqual(f.read(), b"existing file")
                    self.assertTrue(
                        any("Could not export Ruida job" in str(m) for m in messages)
                    )

                self.assertEqual(controller.call_count, 1)
                controller.return_value.write.assert_not_called()
                controller.return_value.start_sending.assert_not_called()
                session.return_value.write.assert_not_called()
            finally:
                kernel()

    def test_export_planned_image_without_device_commands(self):
        import os
        import tempfile

        from PIL import Image

        from meerk40t.core.cutcode.rastercut import RasterCut
        from meerk40t.core.node.elem_image import ImageNode
        from meerk40t.core.units import UNITS_PER_MM
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import RDJob, decode_bytes
        from meerk40t.svgelements import Matrix
        from test import bootstrap

        with patch("meerk40t.ruida.driver.RuidaController") as controller, patch(
            "meerk40t.ruida.device.RuidaSession"
        ) as session:
            controller.return_value.job = RDJob()
            controller.return_value._upload_recovery_required = False
            session.return_value.interface = "usb"
            session.return_value.connected = False
            session.return_value.is_busy = False
            kernel = bootstrap.bootstrap(profile="MeerK40t_TEST_ruida_export_image")
            try:
                kernel.console("service device start -i ruida 0\n")
                image = Image.new("L", (8, 8), 255)
                image.putpixel((3, 3), 0)
                matrix = Matrix.scale(UNITS_PER_MM / 10)
                matrix.post_translate(UNITS_PER_MM * 5, UNITS_PER_MM * 5)
                kernel.elements.elem_branch.add_node(ImageNode(image=image, matrix=matrix))
                kernel.console(
                    "element0 imageop -s 15 plan copy-selected preprocess "
                    "validate blob preopt optimize\n"
                )
                plan = kernel.planner.default_plan.plan
                self.assertTrue(
                    any(
                        isinstance(cut, RasterCut)
                        for item in plan
                        for cut in item.flat()
                    )
                )
                expected = build_upload_job(
                    plan,
                    magic=kernel.device.magic,
                    interpolate=kernel.device.interpolate,
                )
                with tempfile.TemporaryDirectory() as folder:
                    filename = os.path.join(folder, "image.rd")
                    kernel.console(f'plan save_job "{filename}"\n')
                    with open(filename, "rb") as f:
                        self.assertEqual(
                            decode_bytes(f.read(), kernel.device.magic), expected
                        )
                self.assertEqual(controller.call_count, 1)
                controller.return_value.write.assert_not_called()
                session.return_value.write.assert_not_called()
            finally:
                kernel()

    def test_upload_simulator_never_dispatches_fragmented_job_commands(self):
        from meerk40t.ruida.emulator import RuidaEmulator
        from meerk40t.ruida.rdjob import END_OF_FILE, HOME_XY, NAK

        device = Mock()
        emulator = RuidaEmulator(device, None, simulate_upload_only=True)
        for packet in (b"\xe8", b"\x02\xe7", b"\x01TEST", b"\x00", HOME_XY, END_OF_FILE):
            emulator.write(packet, unswizzle=False)
        self.assertEqual(emulator.stored_files, {"TEST": HOME_XY + END_OF_FILE})
        emulator.realtime = Mock()
        emulator.realtime_write(HOME_XY)
        emulator.realtime.assert_called_once_with(NAK)
        device.spooler.send.assert_not_called()
        self.assertEqual(device.driver.mock_calls, [])

    def test_upload_simulator_rejects_non_upload_and_stays_fail_closed(self):
        from meerk40t.ruida.emulator import RuidaEmulator
        from meerk40t.ruida.rdjob import HOME_XY

        device = Mock()
        emulator = RuidaEmulator(device, None, simulate_upload_only=True)
        with self.assertRaises(ValueError):
            emulator.write(HOME_XY, unswizzle=False)
        with self.assertRaises(ValueError):
            emulator.write(b"\xe8\x02", unswizzle=False)
        device.spooler.send.assert_not_called()
        self.assertEqual(device.driver.mock_calls, [])

        normal_device = Mock()
        normal = RuidaEmulator(normal_device, None)
        normal.write(HOME_XY, unswizzle=False)
        normal_device.driver.physical_home.assert_called_once_with()

    def test_upload_simulator_rejects_data_after_end_of_file(self):
        from meerk40t.ruida.emulator import RuidaEmulator
        from meerk40t.ruida.rdjob import END_OF_FILE, HOME_XY

        device = Mock()
        emulator = RuidaEmulator(device, None, simulate_upload_only=True)
        emulator.write(b"\xe8\x02\xe7\x01TEST\x00", unswizzle=False)
        with self.assertRaises(ValueError):
            emulator.write(END_OF_FILE + HOME_XY, unswizzle=False)
        self.assertEqual(emulator.stored_files, {})
        device.spooler.send.assert_not_called()
        self.assertEqual(device.driver.mock_calls, [])

    def test_upload_encoding_is_offline_and_preserves_cut_settings(self):
        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import (
            CUT_ABS_XY,
            CUT_REL_X,
            CUT_REL_XY,
            CUT_REL_Y,
            END_OF_FILE,
            LAYER_NUMBER_PART,
            START_PROCESS,
            parse_commands,
        )

        settings = {"speed": 10, "power": 100, "part": 9}
        other_settings = {"speed": 15, "power": 200}
        cuts = CutCode(
            [
                LineCut((0, 0), (100, 100), settings=settings),
                LineCut((100, 100), (200, 100), settings=other_settings),
                LineCut((200, 100), (300, 100), settings=settings),
            ]
        )
        with patch(
            "meerk40t.ruida.driver.RuidaController",
            side_effect=AssertionError("Must not create a live controller"),
        ):
            result = build_upload_job(cuts, magic=0x88, interpolate=5)
            self.assertEqual(result, build_upload_job(cuts, magic=0x88, interpolate=5))
            self.assertEqual(
                result,
                build_upload_job(
                    [CutCode(cuts[:1]), CutCode(cuts[1:])],
                    magic=0x88,
                    interpolate=5,
                ),
            )
        commands = list(parse_commands(result))
        self.assertIn(START_PROCESS, commands)
        self.assertEqual(commands[-1], END_OF_FILE)
        self.assertEqual(
            [c for c in commands if c.startswith(LAYER_NUMBER_PART)],
            [
                LAYER_NUMBER_PART + b"\x00",
                LAYER_NUMBER_PART + b"\x01",
                LAYER_NUMBER_PART + b"\x00",
            ],
        )
        self.assertTrue(
            any(
                c[:1] in (CUT_ABS_XY, CUT_REL_XY, CUT_REL_X, CUT_REL_Y)
                for c in commands
            )
        )
        self.assertEqual(settings, {"speed": 10, "power": 100, "part": 9})
        self.assertEqual(other_settings, {"speed": 15, "power": 200})

    def test_upload_encoding_wait_dwell_and_subclass(self):
        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.dwellcut import DwellCut
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.core.cutcode.waitcut import WaitCut
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import (
            ADD_DELAY,
            LASER_INTERVAL,
            MAX_POWER_1,
            RDJob,
            encode_power,
            encode_time,
            parse_commands,
        )

        class CustomLine(LineCut):
            pass

        settings = {"speed": 10, "power": 100}
        line = CustomLine((100, 100), (200, 200), settings=settings)
        wait = WaitCut(250)
        dwell = DwellCut((300, 300), 50, settings=settings)
        job = RDJob()
        self.assertEqual(job._calculate_layer_bounds([line, wait]), (100, 100, 200, 200))
        self.assertEqual(job._calculate_layer_bounds([wait]), (0, 0, 0, 0))
        with patch.object(RDJob, "jump", autospec=True, side_effect=RDJob.jump) as jump:
            commands = list(
                parse_commands(
                    build_upload_job(
                        CutCode([line, wait, dwell]), magic=0x88, interpolate=5
                    )
                )
            )
        self.assertEqual(jump.call_count, 2)
        self.assertEqual(jump.call_args_list[1][0][1:3], (300, 300))
        interval = commands.index(LASER_INTERVAL + encode_time(50))
        self.assertLess(commands.index(ADD_DELAY + encode_time(250)), interval)
        self.assertIn(MAX_POWER_1 + encode_power(10), commands[:interval])
        wait_only = build_upload_job(CutCode([wait]), magic=0x88, interpolate=5)
        self.assertIn(ADD_DELAY + encode_time(250), list(parse_commands(wait_only)))
        self.assertEqual(settings, {"speed": 10, "power": 100})

    def test_upload_encoding_raster_does_not_change_source_image(self):
        from PIL import Image

        from meerk40t.constants import RASTER_GREEDY_H
        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.rastercut import RasterCut
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import (
            CUT_ABS_XY,
            CUT_REL_X,
            CUT_REL_XY,
            CUT_REL_Y,
            parse_commands,
        )

        image = Image.new("L", (3, 2), 255)
        image.putpixel((0, 0), 0)
        image.putpixel((2, 1), 0)
        before = image.tobytes()
        settings = {
            "speed": 10,
            "power": 100,
            "raster_step_x": 0,
            "raster_step_y": 10,
        }
        cut = RasterCut(
            image, 0, 0, 10, 10, direction=RASTER_GREEDY_H, settings=settings
        )
        original_plot = cut.plot
        first = build_upload_job(CutCode([cut]), magic=0x88, interpolate=5)
        second = build_upload_job(CutCode([cut]), magic=0x88, interpolate=5)
        self.assertEqual(first, second)
        self.assertTrue(
            any(
                c[:1] in (CUT_ABS_XY, CUT_REL_XY, CUT_REL_X, CUT_REL_Y)
                for c in parse_commands(first)
            )
        )
        self.assertEqual(image.tobytes(), before)
        self.assertIs(cut.plot, original_plot)
        self.assertNotIn("part", settings)

    def test_upload_encoding_accepts_a_planned_image_without_a_device(self):
        from PIL import Image

        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.rastercut import RasterCut
        from meerk40t.core.node.elem_image import ImageNode
        from meerk40t.core.units import UNITS_PER_MM
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.svgelements import Matrix
        from test import bootstrap

        image = Image.new("L", (8, 8), 255)
        image.putpixel((3, 3), 0)
        matrix = Matrix.scale(UNITS_PER_MM / 10)
        matrix.post_translate(UNITS_PER_MM * 5, UNITS_PER_MM * 5)
        kernel = bootstrap.bootstrap(profile="MeerK40t_TEST_ruida_offline_image")
        try:
            kernel.elements.elem_branch.add_node(ImageNode(image=image, matrix=matrix))
            kernel.console(
                "element0 imageop -s 15 plan copy-selected preprocess "
                "validate blob preopt optimize\n"
            )
            plan = kernel.planner.default_plan.plan
            self.assertTrue(plan)
            self.assertTrue(all(isinstance(item, CutCode) for item in plan))
            self.assertTrue(
                any(isinstance(cut, RasterCut) for item in plan for cut in item.flat())
            )
            with patch(
                "meerk40t.ruida.driver.RuidaController",
                side_effect=AssertionError("Must not create a live controller"),
            ):
                result = build_upload_job(plan, magic=0x88, interpolate=5)
            self.assertTrue(result.endswith(END_OF_FILE))
        finally:
            kernel()

    def test_upload_encoding_rejects_non_cutcode_and_unsafe_operations(self):
        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.homecut import HomeCut
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.driver import build_upload_job

        with self.assertRaises(TypeError):
            build_upload_job([("home",)], magic=0x88, interpolate=5)
        with self.assertRaisesRegex(TypeError, "tuple"):
            build_upload_job(
                [CutCode([LineCut((0, 0), (10, 10))]), ("console", "home")],
                magic=0x88,
                interpolate=5,
            )
        with self.assertRaises(ValueError):
            build_upload_job(CutCode(), magic=0x88, interpolate=5)
        with self.assertRaisesRegex(ValueError, "HomeCut"):
            build_upload_job(
                CutCode([LineCut((0, 0), (10, 10)), HomeCut()]),
                magic=0x88,
                interpolate=5,
            )

    def test_magic_keys(self):
        from meerk40t.ruida.rdjob import magic_keys

        keys = magic_keys()
        self.assertEqual(keys[b"\xd4\x89\r\xf7"], 0x88)
        self.assertEqual(keys[b"\xd9\x84\x08\xfe"], 0x83)
        self.assertEqual(keys[b"i4\xb8N"], 0x33)
        self.assertEqual(keys[b"I\x14\x98n"], 0x13)
        self.assertEqual(keys[b"z#\xa7]"], 0x22)
        self.assertEqual(keys[b"K\x12\x96p"], 0x11)
        self.assertEqual(keys[b"-x\xf4\n"], 0x77)
        self.assertEqual(keys[b"\xb6\xefk\x91"], 0xEE)

    def test_named_upload_preamble_matches_capture(self):
        from meerk40t.ruida.rdjob import encode_bytes, named_upload_preamble

        # Public VisiCut transfer in ruida-laser's Nova35_rect.pcapng.
        commands = named_upload_preamble("visicut 1")
        self.assertEqual(
            [encode_bytes(command) for command in commands],
            [bytes.fromhex("e28b"), bytes.fromhex("7009ff617b616b7dfda93989")],
        )

    def test_named_upload_packet_uses_combined_preamble(self):
        from meerk40t.ruida.rdjob import END_OF_FILE, encode_bytes, named_upload_chunks
        from meerk40t.ruida.ruidasession import RuidaSession

        packet = next(named_upload_chunks("TEST", END_OF_FILE))
        session = Mock(interface="udp", swizzle=encode_bytes)
        self.assertEqual(
            RuidaSession._package(session, packet),
            bytes.fromhex("04d1e28b7009dd4d5bdd89"),
        )

    def test_named_upload_preamble_rejects_invalid_filenames(self):
        from meerk40t.ruida.rdjob import named_upload_preamble

        for filename in ("", "1234567890", "\u00e9", "name\x00", "name\n"):
            with self.subTest(filename=filename):
                with self.assertRaises(ValueError):
                    named_upload_preamble(filename)
        with self.assertRaises(TypeError):
            named_upload_preamble(None)

    def test_named_upload_chunks_preserve_job_at_boundaries(self):
        from meerk40t.ruida.rdjob import END_OF_FILE, named_upload_chunks

        command = b"\x80\x01\x02"
        for count, lengths in (
            (0, [1]),
            (340, [1021]),
            (341, [1020, 4]),
            (342, [1020, 7]),
            (682, [1020, 1020, 7]),
            (683, [1020, 1020, 10]),
        ):
            with self.subTest(count=count):
                job_data = command * count + END_OF_FILE
                chunks = list(named_upload_chunks("TEST", job_data))
                self.assertEqual(chunks[0], b"\xe8\x02\xe7\x01TEST\x00")
                self.assertEqual(b"".join(chunks[1:]), job_data)
                self.assertTrue(all(len(chunk) <= 1022 for chunk in chunks[1:]))
                self.assertEqual([len(chunk) for chunk in chunks[1:]], lengths)

        exact = b"\x80" + b"\x01" * 1021
        self.assertEqual(
            list(named_upload_chunks("TEST", exact[:-1] + END_OF_FILE))[1:],
            [exact[:-1] + END_OF_FILE],
        )
        self.assertEqual(
            list(named_upload_chunks("TEST", exact + END_OF_FILE))[1:],
            [exact, END_OF_FILE],
        )
        with self.assertRaises(ValueError):
            named_upload_chunks("TEST", exact + b"\x01" + END_OF_FILE)

    def test_named_upload_chunks_reject_incomplete_jobs(self):
        from meerk40t.ruida.rdjob import named_upload_chunks

        for job_data in (b"", b"\x55"):
            with self.subTest(job_data=job_data):
                with self.assertRaises(ValueError):
                    named_upload_chunks("TEST", job_data)
        with self.assertRaises(TypeError):
            named_upload_chunks("TEST", "not bytes")

    def test_named_upload_requires_ack_for_each_chunk(self):
        from meerk40t.ruida.rdjob import ACK, END_OF_FILE, NAK, named_upload_chunks
        from meerk40t.ruida.ruidasession import send_named_upload
        from meerk40t.ruida.ruidatransport import TransportError

        job_data = b"\x80\x55" * 600 + END_OF_FILE
        expected = list(named_upload_chunks("TEST", job_data))
        sent = []

        def exchange(chunk):
            sent.append(chunk)
            return ACK

        send_named_upload("TEST", job_data, exchange)
        self.assertEqual(sent, expected)

        for failure in range(len(expected)):
            with self.subTest(failure=failure):
                sent.clear()

                def reject(chunk):
                    sent.append(chunk)
                    return NAK if len(sent) == failure + 1 else ACK

                with self.assertRaises(TransportError):
                    send_named_upload("TEST", job_data, reject)
                self.assertEqual(sent, expected[: failure + 1])

        with self.assertRaises(TransportError):
            send_named_upload("TEST", job_data, lambda chunk: b"")

    def test_named_upload_timeout_and_invalid_input_stop_transfer(self):
        from meerk40t.ruida.rdjob import ACK, END_OF_FILE
        from meerk40t.ruida.ruidasession import send_named_upload
        from meerk40t.ruida.ruidatransport import TransportTimeout

        sent = []

        def timeout(chunk):
            sent.append(chunk)
            if len(sent) == 2:
                raise TransportTimeout()
            return ACK

        with self.assertRaises(TransportTimeout):
            send_named_upload("TEST", b"\x55" + END_OF_FILE, timeout)
        self.assertEqual(len(sent), 2)

        sent.clear()
        with self.assertRaises(ValueError):
            send_named_upload("TEST", b"", timeout)
        self.assertEqual(sent, [])
        with self.assertRaises(ValueError):
            send_named_upload("TEST", b"\x80" + b"\x01" * 1022 + END_OF_FILE, timeout)
        self.assertEqual(sent, [])

    def test_named_upload_preserves_generated_ruida_job(self):
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.rdjob import ACK, END_OF_FILE, RDJob, START_PROCESS
        from meerk40t.ruida.ruidasession import send_named_upload

        settings = {"speed": 10, "power": 100}
        line = LineCut((0, 0), (100, 100), settings=settings)
        job = RDJob()
        job.write_header([line])
        job.write_settings(settings)
        job.jump(0, 0, 0, 0)
        for position in range(1, 1200):
            job.mark(position, 0, 1, 0)
        job.write_tail()
        original = job.get_contents()
        sent = []

        def exchange(chunk):
            sent.append(chunk)
            return ACK

        send_named_upload("TEST", original, exchange)
        self.assertEqual(sent[0], b"\xe8\x02\xe7\x01TEST\x00")
        self.assertGreater(len(sent), 2)
        self.assertEqual(b"".join(sent[1:]), original)
        self.assertEqual(job.get_contents(), original)
        self.assertIn(START_PROCESS, job.buffer)
        self.assertEqual(job.buffer[-1], END_OF_FILE)


class TestRuidaUploadSession(unittest.TestCase):
    def test_shutdown_timeout_keeps_transport_and_marks_session_disconnected(self):
        import threading

        from meerk40t.ruida.ruidasession import RuidaSession

        session = RuidaSession.__new__(RuidaSession)
        session.service = Mock()
        session.service._ = lambda message: message
        session._upload_lock = threading.Lock()
        session._handshake_thread = Mock()
        session._handshake_thread.is_alive.return_value = True
        session._is_shutdown = False
        session._shutdown = False
        session._responding = True
        session.transport = Mock(connected=True)
        try:
            self.assertFalse(session.shutdown())
            self.assertFalse(session.connected)
            session.transport.close.assert_not_called()
        finally:
            session._handshake_thread = None

    def test_session_can_stop_before_swizzle_initialization(self):
        from meerk40t.ruida.ruidasession import RuidaSession

        service = Mock()
        service.safe_label = "test"
        service.interface = "udp"
        with patch(
            "meerk40t.ruida.ruidasession.udp.UDPTransport",
            side_effect=AssertionError("Must not open a transport"),
        ):
            session = RuidaSession(service)
            session.shutdown()
        self.assertTrue(session._is_shutdown)
        self.assertIsNone(session._handshake_thread)

    def make_session(
        self, *, blocked_packet=None, rejected_packet=None, timeout=False, emulator=None
    ):
        import queue
        import threading
        import time

        from meerk40t.ruida.rdjob import ACK, NAK
        from meerk40t.ruida.ruidasession import RuidaSession
        from meerk40t.ruida.ruidatransport import TransportTimeout

        class FakeTransport:
            def __init__(self):
                self.connected = True
                self.is_open = True
                self.send_address = "controller"
                self.writes = []
                self.replies = queue.Queue()
                self.blocked = threading.Event()
                self.release = threading.Event()
                self.ready = threading.Event()
                self.marker = threading.Event()
                if emulator is not None:
                    emulator.reply = self.replies.put

            def write(self, packet):
                payload = packet[2:]
                self.writes.append(payload)
                if emulator is not None:
                    emulator.checksum_write(packet)
                    return
                if payload == blocked_packet:
                    self.blocked.set()
                    if not self.release.wait(2):
                        raise TransportTimeout("Test transport blocked")
                if payload == b"\xcd":
                    self.marker.set()
                if not timeout:
                    self.replies.put(NAK if payload == rejected_packet else ACK)

            def read(self, length):
                try:
                    return self.replies.get(timeout=0.05)
                except queue.Empty as e:
                    raise TransportTimeout() from e

            def read_controller_reply(self):
                return self.read(1)

            def has_pending_data(self):
                return not self.replies.empty()

            def close(self):
                self.connected = False
                self.is_open = False

        transport = FakeTransport()

        class TestSession(RuidaSession):
            def connect(self):
                while self.swizzle is None and not self._shutdown:
                    time.sleep(0.001)
                if not self._shutdown:
                    self.transport = transport
                    self._responding = True
                    transport.ready.set()

        service = Mock()
        service.safe_label = "test"
        service.interface = "udp"
        service.address = "controller"
        service.magic = 0x88
        service._ = lambda message: message
        service.spooler.is_idle = True
        service.spooler.queue = []
        service.driver.controller._job_lock = threading.Lock()
        service.driver.controller._send_thread = None
        service.driver.controller._upload_waiting_for_idle = False
        service.driver.controller._upload_recovery_required = False
        service.driver.controller.job.magic = 0x88
        service.driver.controller.machine_status = 0
        service.driver.controller._idle = True
        session = TestSession(service)
        service.kernel.device = service
        service.active_session = session
        if emulator is None:
            session.set_swizzles(lambda data: data, lambda data: data)
        else:
            session.set_swizzles(emulator.swizzle, emulator.unswizzle)
        self.assertTrue(transport.ready.wait(2))
        session._q_to = 0.01
        session._tries = 1

        def cleanup():
            transport.release.set()
            thread = session._handshake_thread
            session.shutdown()
            if thread is not None:
                thread.join(2)
                self.assertFalse(thread.is_alive())

        self.addCleanup(cleanup)
        return session, transport, service

    def test_connection_test_does_not_consume_stale_reply(self):
        from meerk40t.ruida.rdjob import ACK
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session()
        transport.replies.put(ACK)
        result = session.queue_connection_test("controller")
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        self.assertEqual(transport.replies.get_nowait(), ACK)
        self.assertEqual(transport.writes, [])
        self.assertTrue(session.connected)

    def test_udp_pending_data_check_does_not_consume_datagrams(self):
        from meerk40t.ruida.udp_transport import UDPTransport

        service = Mock()
        service.name = "test"
        service.interface = "udp"
        transport = UDPTransport(service)
        transport.socket = Mock()
        transport.socket.getsockname.return_value = ("127.0.0.1", 40200)
        try:
            with patch(
                "meerk40t.ruida.udp_transport.select.select",
                return_value=([transport.socket], [], []),
            ) as select:
                self.assertTrue(transport.has_pending_data())
                select.assert_called_once_with([transport.socket], [], [], 0)
                transport.socket.recvfrom.assert_not_called()
        finally:
            transport.close()

    def test_udp_upload_reply_requires_controller_source(self):
        from meerk40t.ruida.rdjob import ACK
        from meerk40t.ruida.ruidatransport import TransportTimeout
        from meerk40t.ruida.udp_transport import UDPTransport

        service = Mock()
        service.name = "test"
        service.interface = "udp"
        service.address = "192.0.2.1"
        transport = UDPTransport(service)
        transport.socket = Mock()
        transport.socket.getsockname.return_value = ("127.0.0.1", 40200)
        try:
            transport.socket.recvfrom.side_effect = [
                (ACK, ("192.0.2.2", 50200)),
                (ACK, ("192.0.2.1", 50201)),
                (ACK, ("192.0.2.1", 50200)),
            ]
            with patch(
                "meerk40t.ruida.udp_transport.time.monotonic",
                side_effect=[0, 0, 0.1, 0.2],
            ):
                self.assertEqual(transport.read_controller_reply(), ACK)
            self.assertEqual(transport.dropped_packets, 2)
            self.assertEqual(transport.socket.settimeout.call_args[0], (0.25,))

            transport.socket.recvfrom.side_effect = None
            transport.socket.recvfrom.return_value = (ACK, ("192.0.2.2", 50200))
            with patch(
                "meerk40t.ruida.udp_transport.time.monotonic",
                side_effect=[0, 0, 0.1, 0.25],
            ):
                with self.assertRaises(TransportTimeout):
                    transport.read_controller_reply()
            self.assertEqual(transport.dropped_packets, 4)
        finally:
            transport.close()

    def test_connection_test_sends_only_enquiry_and_requires_ack(self):
        from meerk40t.ruida.rdjob import ENQ
        from meerk40t.ruida.ruidatransport import TransportTimeout

        session, transport, _ = self.make_session(timeout=True)
        with self.assertRaises(TransportTimeout):
            session.queue_connection_test("controller").result(timeout=2)
        self.assertEqual(transport.writes, [ENQ])
        session, transport, _ = self.make_session()
        with patch.object(
            transport, "read_controller_reply", wraps=transport.read_controller_reply
        ) as read_reply:
            session.queue_connection_test("controller").result(timeout=2)
            read_reply.assert_called_once_with()
        self.assertEqual(transport.writes, [ENQ])

    def test_connection_test_does_not_send_while_controller_is_busy(self):
        from meerk40t.ruida.ruidatransport import TransportError

        for reason in ("spooler", "controller", "unknown", "job_lock"):
            with self.subTest(reason=reason):
                session, transport, service = self.make_session()
                lock = service.driver.controller._job_lock
                if reason == "spooler":
                    service.spooler.is_idle = False
                elif reason == "controller":
                    service.driver.controller._idle = False
                elif reason == "unknown":
                    service.driver.controller.machine_status = None
                else:
                    lock.acquire()
                try:
                    with self.assertRaises(TransportError):
                        session.queue_connection_test("controller").result(timeout=2)
                    self.assertEqual(transport.writes, [])
                finally:
                    if reason == "job_lock":
                        lock.release()

    def test_request_registration_precedes_enqueue_and_rolls_back_on_full(self):
        import queue

        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, _, _ = self.make_session()
        for upload in (False, True):
            with self.subTest(upload=upload):
                pending = (
                    session._pending_uploads
                    if upload
                    else session._pending_connection_tests
                )

                def reject(request):
                    self.assertIn(request.future, pending)
                    raise queue.Full

                with patch.object(session.send_q, "put_nowait", side_effect=reject):
                    with self.assertRaises(TransportError):
                        if upload:
                            session._queue_named_upload("TEST", END_OF_FILE)
                        else:
                            session.queue_connection_test("controller")
                self.assertFalse(pending)

    def test_connection_test_finishes_after_pending_cleanup(self):
        import threading

        session, transport, _ = self.make_session(blocked_packet=b"\xce")
        result = session.queue_connection_test("controller")
        self.assertTrue(transport.blocked.wait(2))
        observed = []
        callback_done = threading.Event()

        def on_complete(future):
            observed.append(future in session._pending_connection_tests)
            callback_done.set()

        result.add_done_callback(on_complete)
        transport.release.set()
        result.result(timeout=2)
        self.assertTrue(callback_done.wait(2))
        self.assertEqual(observed, [False])

    def test_connection_test_is_serialized_with_session_traffic(self):
        from meerk40t.ruida.rdjob import ENQ

        session, transport, _ = self.make_session(blocked_packet=b"\x01")
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session.queue_connection_test("controller")
        session.write(b"\xcd")
        transport.release.set()
        result.result(timeout=2)
        self.assertTrue(transport.marker.wait(2))
        self.assertEqual(transport.writes, [b"\x01", ENQ, b"\xcd"])

    def test_connection_test_rejects_bad_response(self):
        from meerk40t.ruida.rdjob import ENQ
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session(rejected_packet=ENQ)
        with self.assertRaises(TransportError):
            session.queue_connection_test("controller").result(timeout=2)
        self.assertEqual(transport.writes, [ENQ])

    def test_cancelled_connection_test_does_not_send(self):
        session, transport, _ = self.make_session(blocked_packet=b"\x01")
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session.queue_connection_test("controller")
        self.assertTrue(result.cancel())
        session.write(b"\xcd")
        transport.release.set()
        self.assertTrue(transport.marker.wait(2))
        self.assertEqual(transport.writes, [b"\x01", b"\xcd"])

    def test_connection_test_rejects_wrong_address_and_busy_upload(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session(
            blocked_packet=b"\xe8\x02\xe7\x01TEST\x00"
        )
        with self.assertRaises(TransportError):
            session.queue_connection_test("another-controller")
        result = session._queue_named_upload("TEST", END_OF_FILE)
        self.assertTrue(transport.blocked.wait(2))
        with self.assertRaises(TransportError):
            session.queue_connection_test("controller")
        transport.release.set()
        result.result(timeout=2)
        self.assertNotIn(b"\xce", transport.writes)

    def test_upload_rejects_busy_controller_and_unread_responses(self):
        from meerk40t.ruida.rdjob import ACK, END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        for reason in (
            "spooler",
            "controller",
            "job_lock",
            "status_unknown",
            "unread",
        ):
            with self.subTest(reason=reason):
                session, transport, service = self.make_session()
                lock = service.driver.controller._job_lock
                if reason == "spooler":
                    service.spooler.is_idle = False
                elif reason == "controller":
                    service.driver.controller._idle = False
                elif reason == "job_lock":
                    lock.acquire()
                elif reason == "status_unknown":
                    service.driver.controller.machine_status = None
                else:
                    transport.replies.put(ACK)
                try:
                    with self.assertRaises(TransportError):
                        session._queue_named_upload("TEST", END_OF_FILE).result(
                            timeout=2
                        )
                    self.assertEqual(transport.writes, [])
                    self.assertTrue(session.connected)
                    if reason == "unread":
                        self.assertEqual(transport.replies.get_nowait(), ACK)
                finally:
                    if reason == "job_lock":
                        lock.release()

    def test_spooling_waits_for_fresh_idle_status_after_upload(self):
        from types import SimpleNamespace

        from meerk40t.ruida.driver import RuidaDriver
        from meerk40t.ruida.rdjob import END_OF_FILE, MACHINE_STATUS_JOB_RUNNING

        session, transport, service = self.make_session(
            blocked_packet=b"\xe8\x02\xe7\x01TEST\x00"
        )
        driver = SimpleNamespace(service=service, paused=False)
        result = session._queue_named_upload("TEST", END_OF_FILE)
        self.assertTrue(transport.blocked.wait(2))
        self.assertTrue(RuidaDriver.hold_work(driver, 0))
        self.assertTrue(RuidaDriver.hold_work(driver, 1))
        transport.release.set()
        result.result(timeout=2)
        controller = service.driver.controller
        self.assertIsNone(controller.machine_status)
        self.assertTrue(RuidaDriver.hold_work(driver, 0))

        controller.machine_status = MACHINE_STATUS_JOB_RUNNING
        controller._idle = False
        self.assertTrue(RuidaDriver.hold_work(driver, 0))
        controller.machine_status = 0
        controller._idle = True
        self.assertFalse(RuidaDriver.hold_work(driver, 0))

    def test_upload_rejects_queued_low_priority_work(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, service = self.make_session()
        service.spooler.queue = [object()]
        with self.assertRaises(TransportError):
            session._queue_named_upload("TEST", END_OF_FILE).result(timeout=2)
        self.assertEqual(transport.writes, [])
        service.spooler.queue = []
        service.driver.controller._upload_recovery_required = True
        with self.assertRaises(TransportError):
            session._queue_named_upload("TEST", END_OF_FILE)

    def test_post_upload_spool_hold_survives_session_replacement(self):
        import threading
        from types import SimpleNamespace

        from meerk40t.ruida.driver import RuidaDriver
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidasession import RuidaSession

        session, _, service = self.make_session()
        session._queue_named_upload("TEST", END_OF_FILE).result(timeout=2)
        controller = service.driver.controller
        driver = SimpleNamespace(service=service, controller=controller, paused=False)
        service.active_session = None
        self.assertTrue(RuidaDriver.hold_work(driver, 0))

        class ReplacementSession:
            upload_blocks_spooling = RuidaSession.upload_blocks_spooling

        replacement = ReplacementSession()
        replacement._upload_lock = threading.Lock()
        replacement._pending_uploads = set()
        replacement._shutdown = False
        replacement.connected = True
        replacement.service = service
        service.active_session = replacement
        self.assertTrue(RuidaDriver.hold_work(driver, 0))
        controller.machine_status = 0
        controller._idle = True
        controller._upload_recovery_required = True
        self.assertTrue(RuidaDriver.hold_work(driver, 0))
        controller._upload_recovery_required = False
        self.assertFalse(RuidaDriver.hold_work(driver, 0))

    def test_queued_spooler_job_waits_for_post_upload_idle(self):
        import threading
        from types import SimpleNamespace

        from meerk40t.core.spoolers import Spooler
        from meerk40t.ruida.driver import RuidaDriver
        from meerk40t.ruida.rdjob import END_OF_FILE, MACHINE_STATUS_JOB_RUNNING

        session, transport, service = self.make_session(
            blocked_packet=b"\xe8\x02\xe7\x01TEST\x00"
        )
        service.kernel.is_shutdown = False
        driver = SimpleNamespace(service=service, paused=False)
        held = threading.Event()
        executed = threading.Event()

        def hold_work(priority):
            held_now = RuidaDriver.hold_work(driver, priority)
            if held_now:
                held.set()
            return held_now

        driver.hold_work = hold_work
        spooler = Spooler(service, driver=driver)
        service.spooler = spooler
        upload = session._queue_named_upload("TEST", END_OF_FILE)
        self.assertTrue(transport.blocked.wait(2))
        worker = threading.Thread(target=spooler.run, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(spooler.shutdown)
        job = Mock(priority=0, enabled=True, status="Queued")
        job.execute.side_effect = lambda driver: executed.set() or True
        spooler.send(job)
        self.assertTrue(held.wait(2))
        self.assertFalse(executed.is_set())

        transport.release.set()
        upload.result(timeout=2)
        held.clear()
        self.assertTrue(held.wait(2))
        self.assertFalse(executed.is_set())
        controller = service.driver.controller
        controller.machine_status = MACHINE_STATUS_JOB_RUNNING
        controller._idle = False
        held.clear()
        self.assertTrue(held.wait(2))
        self.assertFalse(executed.is_set())
        controller.machine_status = 0
        controller._idle = True
        self.assertTrue(executed.wait(2))

    def test_upload_rejects_address_changes_before_sending(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, service = self.make_session(blocked_packet=b"\x01")
        service.address = "other-controller"
        with self.assertRaises(TransportError):
            session._queue_named_upload("TEST", END_OF_FILE)
        service.address = "controller"
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session._queue_named_upload("TEST", END_OF_FILE)
        service.address = "other-controller"
        transport.release.set()
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        self.assertEqual(transport.writes, [b"\x01"])
        self.assertTrue(session.connected)

    def test_upload_rejects_overlapping_uploads(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session(
            blocked_packet=b"\xe8\x02\xe7\x01TEST\x00"
        )
        result = session._queue_named_upload("TEST", END_OF_FILE)
        self.assertTrue(transport.blocked.wait(2))
        with self.assertRaises(TransportError):
            session._queue_named_upload("OTHER", END_OF_FILE)
        transport.release.set()
        result.result(timeout=2)

    def test_address_change_during_upload_stops_session(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        preamble = b"\xe8\x02\xe7\x01TEST\x00"
        session, transport, service = self.make_session(blocked_packet=preamble)
        result = session._queue_named_upload("TEST", END_OF_FILE)
        self.assertTrue(transport.blocked.wait(2))
        service.address = "other-controller"
        transport.release.set()
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        session._handshake_thread.join(2)
        self.assertFalse(session.connected)
        self.assertEqual(transport.writes, [preamble])
        self.assertTrue(service.signal.called)

    def test_device_switch_before_upload_is_rejected(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, service = self.make_session(blocked_packet=b"\x01")
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session._queue_named_upload("TEST", END_OF_FILE)
        service.kernel.device = object()
        transport.release.set()
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        self.assertEqual(transport.writes, [b"\x01"])

    def test_encoding_change_before_upload_is_rejected(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, service = self.make_session(blocked_packet=b"\x01")
        service.driver.controller.job.magic = 0x11
        with self.assertRaises(TransportError):
            session._queue_named_upload("TEST", END_OF_FILE)
        service.driver.controller.job.magic = 0x88
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session._queue_named_upload("TEST", END_OF_FILE)
        service.magic = 0x11
        transport.release.set()
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        self.assertEqual(transport.writes, [b"\x01"])

    def test_shutdown_fails_pending_connection_test(self):
        import threading
        import time

        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session(blocked_packet=b"\x01")
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session.queue_connection_test("controller")
        shutdown = threading.Thread(target=session.shutdown)
        shutdown.start()
        deadline = time.monotonic() + 2
        while not session._shutdown and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertTrue(session._shutdown)
        transport.release.set()
        shutdown.join(2)
        self.assertFalse(shutdown.is_alive())
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        self.assertEqual(transport.writes, [b"\x01"])

    def test_upload_packets_are_not_interleaved_with_other_traffic(self):
        import threading

        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.rdjob import named_upload_chunks

        session, transport, service = self.make_session(
            blocked_packet=b"\xe8\x02\xe7\x01TEST\x00"
        )
        settings = {"speed": 10, "power": 100}
        cuts = CutCode(
            [
                LineCut((i, 0), (i + 1, 0), settings=settings)
                for i in range(400)
            ]
        )
        data = build_upload_job(cuts, magic=0x88, interpolate=5)
        self.assertGreater(len(data), 1000)
        result = session._queue_named_upload("TEST", data)
        self.assertTrue(transport.blocked.wait(2))
        lock = service.driver.controller._job_lock
        self.assertFalse(lock.acquire(False))
        callback_done = threading.Event()
        callback_state = []

        def on_complete(future):
            acquired = lock.acquire(False)
            if acquired:
                lock.release()
            callback_state.append((acquired, future in session._pending_uploads))
            callback_done.set()

        result.add_done_callback(on_complete)
        session.write(b"\xcd")
        transport.release.set()
        result.result(timeout=2)
        self.assertTrue(callback_done.wait(2))
        self.assertEqual(callback_state, [(True, False)])
        self.assertTrue(transport.marker.wait(2))
        self.assertTrue(lock.acquire(False))
        lock.release()
        self.assertEqual(
            transport.writes, list(named_upload_chunks("TEST", data)) + [b"\xcd"]
        )

    def test_generated_job_is_stored_without_executing_in_simulator(self):
        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.emulator import RuidaEmulator

        device = Mock()
        emulator = RuidaEmulator(device, None, simulate_upload_only=True)
        session, _, _ = self.make_session(emulator=emulator)
        settings = {"speed": 10, "power": 100}
        cuts = CutCode(
            [LineCut((i, 0), (i + 1, 0), settings=settings) for i in range(400)]
        )
        data = build_upload_job(cuts, magic=0x88, interpolate=5)
        self.assertGreater(len(data), 1000)
        session._queue_named_upload("TEST", data).result(timeout=2)
        self.assertEqual(emulator.stored_files, {"TEST": data})
        device.spooler.send.assert_not_called()
        self.assertEqual(device.driver.mock_calls, [])

    def test_simulator_rejects_duplicate_name_without_overwriting(self):
        from meerk40t.core.cutcode.cutcode import CutCode
        from meerk40t.core.cutcode.linecut import LineCut
        from meerk40t.ruida.driver import build_upload_job
        from meerk40t.ruida.emulator import RuidaEmulator
        from meerk40t.ruida.ruidatransport import TransportError

        device = Mock()
        emulator = RuidaEmulator(device, None, simulate_upload_only=True)
        settings = {"speed": 10, "power": 100}
        data = build_upload_job(
            CutCode([LineCut((0, 0), (100, 100), settings=settings)]),
            magic=0x88,
            interpolate=5,
        )
        emulator.stored_files["test"] = b"existing"
        session, _, _ = self.make_session(emulator=emulator)
        with self.assertRaises(TransportError):
            session._queue_named_upload("TEST", data).result(timeout=2)
        self.assertEqual(emulator.stored_files, {"test": b"existing"})
        device.spooler.send.assert_not_called()
        self.assertEqual(device.driver.mock_calls, [])

    def test_upload_failure_stops_session_before_queued_traffic(self):
        from meerk40t.ruida.rdjob import END_OF_FILE, named_upload_chunks
        from meerk40t.ruida.ruidatransport import TransportError

        data = b"\x55" + END_OF_FILE
        chunks = list(named_upload_chunks("TEST", data))
        for index, rejected in enumerate(chunks):
            with self.subTest(packet=index):
                session, transport, service = self.make_session(
                    blocked_packet=chunks[0], rejected_packet=rejected
                )
                result = session._queue_named_upload("TEST", data)
                self.assertTrue(transport.blocked.wait(2))
                session.write(b"\xcd")
                transport.release.set()
                with self.assertRaises(TransportError):
                    result.result(timeout=2)
                session._handshake_thread.join(2)
                self.assertFalse(session.connected)
                self.assertTrue(session.upload_blocks_spooling)
                self.assertTrue(service.driver.controller._upload_recovery_required)
                self.assertEqual(transport.writes, chunks[: index + 1])
                self.assertTrue(service.signal.called)
                with self.assertRaises(ConnectionError):
                    session.write(b"\xcd")

    def test_upload_timeout_stops_session(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportTimeout

        session, transport, _ = self.make_session(timeout=True)
        result = session._queue_named_upload("TEST", END_OF_FILE)
        with self.assertRaises(TransportTimeout):
            result.result(timeout=2)
        session._handshake_thread.join(2)
        self.assertFalse(session.connected)
        self.assertEqual(transport.writes, [b"\xe8\x02\xe7\x01TEST\x00"])

    def test_cancelled_upload_does_not_send_packets(self):
        from meerk40t.ruida.rdjob import END_OF_FILE

        session, transport, _ = self.make_session(blocked_packet=b"\xce")
        session.write(b"\xce")
        self.assertTrue(transport.blocked.wait(2))
        result = session._queue_named_upload("TEST", END_OF_FILE)
        self.assertTrue(result.cancel())
        session.write(b"\xcd")
        transport.release.set()
        self.assertTrue(transport.marker.wait(2))
        self.assertEqual(transport.writes, [b"\xce", b"\xcd"])

    def test_shutdown_fails_pending_upload_without_sending_it(self):
        import threading
        import time

        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session(blocked_packet=b"\xce")
        session.write(b"\xce")
        self.assertTrue(transport.blocked.wait(2))
        result = session._queue_named_upload("TEST", END_OF_FILE)
        shutdown = threading.Thread(target=session.shutdown)
        shutdown.start()
        deadline = time.monotonic() + 2
        while not session._shutdown and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertTrue(session._shutdown)
        transport.release.set()
        shutdown.join(2)
        self.assertFalse(shutdown.is_alive())
        with self.assertRaises(TransportError):
            result.result(timeout=2)
        self.assertEqual(transport.writes, [b"\xce"])

    def test_shutdown_accepts_cancelled_pending_requests(self):
        import threading
        import time

        session, transport, _ = self.make_session(blocked_packet=b"\x01")
        session.write(b"\x01")
        self.assertTrue(transport.blocked.wait(2))
        result = session.queue_connection_test("controller")
        self.assertTrue(result.cancel())
        shutdown = threading.Thread(target=session.shutdown)
        shutdown.start()
        deadline = time.monotonic() + 2
        while not session._shutdown and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertTrue(session._shutdown)
        transport.release.set()
        shutdown.join(2)
        self.assertFalse(shutdown.is_alive())
        self.assertTrue(result.cancelled())
        self.assertTrue(session._is_shutdown)

    def test_invalid_upload_is_not_queued(self):
        from meerk40t.ruida.rdjob import END_OF_FILE
        from meerk40t.ruida.ruidatransport import TransportError

        session, transport, _ = self.make_session()
        with self.assertRaises(ValueError):
            session._queue_named_upload("", END_OF_FILE)
        with self.assertRaises(ValueError):
            session._queue_named_upload("TEST", b"")
        session.interface = "usb"
        with self.assertRaises(TransportError):
            session._queue_named_upload("TEST", END_OF_FILE)
        self.assertEqual(transport.writes, [])
