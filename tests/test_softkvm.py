from contextlib import redirect_stderr, redirect_stdout
import ctypes
import importlib.util
import io
import json
import os
from pathlib import Path
import select
import signal
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "third_party" / "softkvm" / "logi_hidpp.py"
PRODUCT = "MX Anywhere 3"
IDS = {"vendor_id": 0x046D, "product_id": 123, "is_pointing_device": True}
FEATURE = bytes([0x11, 0xFF, 0, 0x0A, 10])
UNSUPPORTED = FEATURE[:-1] + b"\0"
HID_ERROR = bytes([0x11, 0xFF, 0x8F, 0, 0x0A, 3])
HOST_INFO = bytes([0x11, 0xFF, 10, 0x0A, 3, 0])
LOOKUP = call(0, 0, params=b"\x18\x14", expect_reply=True)
SEND = call(10, 1, params=b"\x01", expect_reply=False)
SEIZED = PermissionError("IOHIDDeviceOpen failed (0xE00002C5)")


class SoftKVM(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home)}))
        spec = importlib.util.spec_from_file_location("softkvm_fixture", HELPER)
        self.helper = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: self.helper}), patch.object(
            ctypes, "CDLL", side_effect=[Mock(), Mock()]
        ), patch.object(ctypes.c_void_p, "in_dll", return_value=ctypes.c_void_p()):
            spec.loader.exec_module(self.helper)
        self.config = self.helper.KARABINER_CFG
        self.recovery = self.helper.KARABINER_RECOVERY
        self.config.parent.mkdir(parents=True)
        self.original = b'{"profiles": ' + json.dumps([
            {"name": "Work", "devices": [
                {"identifiers": IDS, "ignore": False},
                {"identifiers": {**IDS, "is_pointing_device": False}, "ignore": True},
            ]},
            {"name": "Other", "devices": [{"identifiers": IDS, "ignore": True}]},
        ]).encode() + b'}\n'
        self.config.write_bytes(self.original)
        self.enumerate = self.enterContext(patch.object(
            self.helper, "enumerate_devices", return_value=(1, None, [])
        ))

    def device(self, product=PRODUCT, replies=()):
        dev = self.helper.HIDPPDevice.__new__(self.helper.HIDPPDevice)
        dev.product = product
        dev.vendor_id = IDS["vendor_id"]
        dev.product_id = IDS["product_id"]
        dev.transport = "Bluetooth"
        dev.serial = ""
        dev.device_index = 0xFF
        dev.send_and_recv = Mock(side_effect=replies)
        return dev

    def mock_devices(self, *devices):
        self.enumerate.return_value = (1, None, list(devices))

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", [str(HELPER), *args]), redirect_stdout(stdout), redirect_stderr(stderr):
            code = self.helper.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_no_matching_devices(self):
        code, stdout, stderr = self.invoke("switch", "2", "--device=Missing")
        self.assertEqual((code, stderr), (1, ""))
        self.assertEqual(stdout, "No Logitech HID++ BLE devices matching 'Missing' found.\n")
        self.enumerate.assert_called_once_with(name_filter="Missing")

    def test_success_plus_skipped_and_unchanged_output(self):
        mouse = self.device(replies=[FEATURE, None])
        keys = self.device("Keyboard", replies=[UNSUPPORTED])
        self.mock_devices(keys, mouse)
        self.assertEqual(self.invoke("switch", "2"), (
            0, f"{PRODUCT}: switched -> channel 2\nKeyboard: skipped (no ChangeHost 0x1814 feature)\n", "",
        ))
        self.assertEqual(mouse.send_and_recv.mock_calls, [LOOKUP, SEND])
        self.assertEqual(keys.send_and_recv.mock_calls, [LOOKUP])

    def test_only_skips_is_failure(self):
        self.mock_devices(self.device(replies=[UNSUPPORTED]))
        self.assertEqual(self.invoke("switch", "2"), (
            1, f"{PRODUCT}: skipped (no ChangeHost 0x1814 feature)\n", "",
        ))

    def test_dry_run_and_status(self):
        mouse = self.device(replies=[FEATURE, HOST_INFO, FEATURE, HOST_INFO])
        self.mock_devices(mouse)
        self.assertEqual(self.invoke("switch", "2", "--dry-run"), (
            0, f"{PRODUCT}: [dry-run] would switch channel 1 -> 2 (0x1814 idx=0x0A)\n", "",
        ))
        code, stdout, stderr = self.invoke("status")
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("ChangeHost(0x1814)=0x0A, channel=1/3", stdout)
        self.assertEqual(mouse.send_and_recv.mock_calls, [
            LOOKUP, call(10, 0, expect_reply=True), LOOKUP, call(10, 0, expect_reply=True),
        ])

    def test_invalid_channel_fails_before_probing(self):
        for channel in ("4", "bad"):
            with self.subTest(channel=channel):
                code, stdout, stderr = self.invoke("switch", channel, "--dry-run")
                self.assertEqual((code, stdout), (1, ""))
                self.assertIn("Channel must be 1, 2, or 3", stderr)
        self.enumerate.assert_not_called()

    def test_retries_one_missing_reply(self):
        mouse = self.device(replies=[None, FEATURE, None])
        self.mock_devices(mouse)
        self.assertEqual(self.invoke("switch", "2"), (0, f"{PRODUCT}: switched -> channel 2\n", ""))
        self.assertEqual(mouse.send_and_recv.mock_calls, [LOOKUP, LOOKUP, SEND])

    def test_switch_failures_are_not_skips(self):
        for replies, message, expected_calls in [
            ([None, None], "lookup timed out", [LOOKUP, LOOKUP]),
            ([HID_ERROR], "lookup failed", [LOOKUP]),
            ([FEATURE, OSError("set report failed")], "set report failed", [LOOKUP, SEND]),
        ]:
            with self.subTest(message=message):
                mouse = self.device(replies=replies)
                keys = self.device("Keyboard", replies=[FEATURE, None])
                self.mock_devices(mouse, keys)
                code, stdout, stderr = self.invoke("switch", "2")
                self.assertEqual((code, stderr), (1, ""))
                self.assertIn(f"{PRODUCT}: error:", stdout)
                self.assertIn(message, stdout)
                self.assertIn("Keyboard: switched -> channel 2", stdout)
                self.assertEqual(mouse.send_and_recv.mock_calls, expected_calls)

    def yield_then(self, after_yield):
        mouse = self.device()

        def respond(*args, **kwargs):
            if mouse.send_and_recv.call_count == 1:
                raise SEIZED
            if kwargs["expect_reply"]:
                return FEATURE
            self.assertTrue(self.recovery.is_file())
            self.assertTrue(json.loads(self.config.read_bytes())["profiles"][0]["devices"][0]["ignore"])
            after_yield()

        mouse.send_and_recv.side_effect = respond
        self.mock_devices(mouse)
        return mouse

    def test_normal_restore_writes_exact_original_bytes(self):
        mouse = self.yield_then(lambda: None)
        self.assertEqual(self.invoke("switch", "2"), (
            0, f"{PRODUCT}: switched -> channel 2 (via Karabiner yield)\n", "",
        ))
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertFalse(self.recovery.exists())
        self.assertEqual(mouse.send_and_recv.mock_calls, [LOOKUP, LOOKUP, SEND])

    def test_restore_preserves_concurrent_karabiner_save(self):
        def save():
            cfg = json.loads(self.config.read_bytes())
            cfg["global"] = {"show_in_menu_bar": False}
            cfg["profiles"].reverse()
            work = cfg["profiles"][1]
            work["devices"].reverse()
            work["devices"][1]["disable_built_in_keyboard_if_exists"] = True
            self.config.write_text(json.dumps(cfg))

        self.yield_then(save)
        self.assertEqual(self.invoke("switch", "2")[0], 0)
        expected = json.loads(self.original)
        expected["global"] = {"show_in_menu_bar": False}
        expected["profiles"].reverse()
        expected["profiles"][1]["devices"].reverse()
        expected["profiles"][1]["devices"][1]["disable_built_in_keyboard_if_exists"] = True
        self.assertEqual(json.loads(self.config.read_bytes()), expected)
        self.assertFalse(self.recovery.exists())

    def test_restore_failure_keeps_state_and_aborts_next_switch(self):
        for replacement in (None, b"{broken"):
            with self.subTest(replacement=replacement):
                def damage_config():
                    if replacement is None:
                        self.config.unlink()
                    else:
                        self.config.write_bytes(replacement)

                self.yield_then(damage_config)
                code, stdout, stderr = self.invoke("switch", "2")
                self.assertEqual((code, stderr), (1, ""))
                self.assertIn(f"{PRODUCT}: error: could not restore Karabiner configuration", stdout)
                journal = self.recovery.read_bytes()
                self.enumerate.reset_mock()
                code, stdout, stderr = self.invoke("switch", "2")
                self.assertEqual((code, stdout), (1, ""))
                self.assertIn("could not restore Karabiner configuration", stderr)
                self.enumerate.assert_not_called()
                self.assertEqual(self.recovery.read_bytes(), journal)
                if replacement is None:
                    self.assertFalse(self.config.exists())
                else:
                    self.assertEqual(self.config.read_bytes(), replacement)

                self.config.write_bytes(self.original)
                self.mock_devices(self.device(replies=[FEATURE, None]))
                self.assertEqual(self.invoke("switch", "2")[0], 0)
                self.assertFalse(self.recovery.exists())

    def test_recovers_killed_switch_before_probing_and_serializes_switches(self):
        reader, writer = os.pipe()

        def wait_to_be_killed():
            os.write(writer, b"1")
            signal.pause()

        self.yield_then(wait_to_be_killed)
        child = os.fork()
        if child == 0:
            os.close(reader)
            try:
                self.invoke("switch", "2")
            finally:
                os._exit(1)

        os.close(writer)
        try:
            self.assertTrue(select.select([reader], [], [], 5)[0], "child did not reach Karabiner yield")
            self.assertEqual(os.read(reader, 1), b"1")
            yielded = self.config.read_bytes()
            journal = self.recovery.read_bytes()
            code, stdout, stderr = self.invoke("switch", "2")
            self.assertEqual((code, stdout), (1, ""))
            self.assertIn("a switch is already running", stderr)
            self.assertEqual(self.config.read_bytes(), yielded)
            self.assertEqual(self.recovery.read_bytes(), journal)
            self.enumerate.assert_not_called()
        finally:
            os.close(reader)
            os.kill(child, signal.SIGKILL)
            _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), -signal.SIGKILL)

        def enumerate_after_recovery(**kwargs):
            self.assertEqual(self.config.read_bytes(), self.original)
            self.assertFalse(self.recovery.exists())
            return 1, None, [self.device(replies=[FEATURE, None])]

        self.enumerate.side_effect = enumerate_after_recovery
        self.assertEqual(self.invoke("switch", "2"), (0, f"{PRODUCT}: switched -> channel 2\n", ""))


if __name__ == "__main__":
    unittest.main()
