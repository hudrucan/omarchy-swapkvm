from contextlib import redirect_stderr, redirect_stdout
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader("swapkvm", str(ROOT / "bin" / "swapkvm"))
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)

MOUSE = "MX Anywhere 3"
KEYBOARD = "MX Keys Mini"


class SimulatedDesk(unittest.TestCase):
    def setUp(self):
        self.fake_root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.connector = self.fake_root / "card1-HDMI-A-1"
        self.connector.mkdir()
        (self.connector / "enabled").write_text("enabled\n")
        (self.connector / "dpms").write_text("On\n")
        self.enterContext(patch.dict(cli.os.environ, {
            "XDG_CONFIG_HOME": str(self.fake_root),
            "HYPRLAND_INSTANCE_SIGNATURE": "fixture",
        }))
        self.enterContext(patch.object(cli, "DRM", self.fake_root))
        self.enterContext(patch.object(cli, "RUNTIME", self.fake_root))
        self.config = self.fake_root / "omarchy" / "swapkvm.json"

        self.here = {MOUSE: "/mouse", KEYBOARD: "/keyboard"}
        self.stuck = set()
        self.monitor = "0x11"
        self.commands = []
        self.sends = []
        self.elapsed = 0
        self.enterContext(patch.object(cli.time, "monotonic", lambda: self.elapsed))
        self.enterContext(patch.object(cli.time, "sleep", self.advance))
        self.enterContext(patch.object(cli, "run", side_effect=self.command))
        self.enterContext(patch.object(cli.SwapKVM, "connected", side_effect=lambda: self.here.copy()))
        self.enterContext(patch.object(cli.SwapKVM, "send_to_mac", side_effect=self.send))

    def advance(self, seconds):
        self.elapsed += seconds

    def command(self, args, **kwargs):
        self.commands.append(args)
        if args[:4] == ["ddcutil", "--bus", "3", "getvcp"]:
            return subprocess.CompletedProcess(args, 0, f"VCP code 0x60: sl={self.monitor}\n", "")
        if args[:5] == ["ddcutil", "--bus", "3", "--noverify", "setvcp"]:
            if "ViewSonic" not in self.stuck:
                self.monitor = args[-1]
        elif args[0] == "hyprctl":
            (self.connector / "dpms").write_text("On\n")
        elif args[0] != "notify-send":
            self.fail(f"unexpected external command {args}")
        return subprocess.CompletedProcess(args, 0, "", "")

    def send(self, name, path):
        self.assertEqual(path, self.here[name])
        self.sends.append(name)
        if name not in self.stuck:
            del self.here[name]

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def writes(self):
        return [args[-1] for args in self.commands if "setvcp" in args]

    def test_switches_all_three(self):
        self.assertEqual(self.invoke("mac"), (0, "", ""))
        self.assertEqual(self.monitor, "0x12")
        self.assertEqual(self.writes(), ["0x12"])
        self.assertEqual(self.sends, [MOUSE, KEYBOARD])
        self.assertEqual(self.here, {})

    def test_retries_only_the_device_left_behind(self):
        for stuck in (MOUSE, KEYBOARD, "ViewSonic"):
            with self.subTest(stuck=stuck):
                self.stuck = {stuck}
                self.here = {MOUSE: "/mouse", KEYBOARD: "/keyboard"}
                self.monitor = "0x11"
                self.commands.clear()
                self.sends.clear()
                self.assertEqual(self.invoke("mac"), (1, "", f"still here: {stuck}\n"))
                self.assertEqual(len(self.writes()), 3 if stuck == "ViewSonic" else 1)
                self.assertEqual(self.sends.count(MOUSE), 3 if stuck == MOUSE else 1)
                self.assertEqual(self.sends.count(KEYBOARD), 3 if stuck == KEYBOARD else 1)

    def test_duplicate_trigger(self):
        with (self.fake_root / "swapkvm.lock").open("a") as lock:
            cli.fcntl.flock(lock, cli.fcntl.LOCK_EX)
            self.assertEqual(self.invoke("mac"), (1, "", "already switching\n"))
            self.assertEqual(self.invoke("omarchy"), (1, "", "already switching\n"))
            self.assertEqual(self.commands, [])
            self.assertEqual(self.sends, [])

    def test_check_skips_monitor_recovery_while_mac_holds_lock(self):
        def switching_to_mac():
            self.assertEqual(self.invoke("check"), (1, "ViewSonic\n", ""))

        self.monitor = "0x12"
        with patch.object(cli.SwapKVM, "to_mac", side_effect=switching_to_mac):
            self.assertEqual(self.invoke("mac"), (0, "", ""))
        self.assertEqual(self.commands, [["ddcutil", "--bus", "3", "getvcp", "60"]])

    def test_mac_gets_lock_while_check_waits_for_bluetooth(self):
        self.monitor = "0x12"
        del self.here[KEYBOARD]
        mac_results = []

        def sleep(seconds):
            if seconds == 0.3 and not mac_results:
                with patch.object(cli.time, "sleep", self.advance):
                    mac_results.append(self.invoke("mac"))
            self.advance(seconds)

        with patch.object(cli.time, "sleep", sleep):
            result = self.invoke("check")
        self.assertEqual(mac_results, [(0, "", f"{KEYBOARD}: not connected here, skipped\n")])
        self.assertEqual(result, (1, f"ViewSonic, {MOUSE}, {KEYBOARD}\n", ""))
        self.assertEqual(self.writes(), ["0x11", "0x12"])

    def test_disabled_hdmi(self):
        (self.connector / "enabled").write_text("disabled\n")
        for action in ("mac", "omarchy", "check"):
            with self.subTest(action=action):
                code, stdout, stderr = self.invoke(action)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "ViewSonic\n" if action == "check" else "")
                self.assertIn("HDMI-A-1 is disabled", stderr)
        self.assertTrue(all(args[0] == "notify-send" for args in self.commands))
        self.assertEqual(self.sends, [])

    def test_wakes_only_when_dpms_is_off(self):
        self.assertEqual(self.invoke("omarchy"), (0, "", ""))
        self.assertEqual([args[0] for args in self.commands], ["ddcutil"])
        self.commands.clear()
        (self.connector / "dpms").write_text("Off\n")
        self.assertEqual(self.invoke("omarchy"), (0, "", ""))
        self.assertEqual([args[0] for args in self.commands], ["hyprctl", "ddcutil"])
        self.assertEqual(self.writes(), ["0x11"])

    def sleep_output(self):
        (self.connector / "enabled").write_text("disabled\n")
        (self.connector / "dpms").write_text("Off\n")

    def test_wakes_sleeping_output_that_reads_disabled(self):
        def wake(kvm):
            (self.connector / "enabled").write_text("enabled\n")
            (self.connector / "dpms").write_text("On\n")

        with patch.object(cli.SwapKVM, "wake_display", autospec=True, side_effect=wake) as woken:
            for action, output in (("omarchy", ""), ("check", "\n")):
                with self.subTest(action=action):
                    self.monitor = "0x12"
                    self.commands.clear()
                    self.sleep_output()
                    self.assertEqual(self.invoke(action), (0, output, ""))
                    self.assertEqual(self.writes(), ["0x11"])
            self.assertEqual(woken.call_count, 2)

    def test_output_that_stays_disabled_after_wake(self):
        self.sleep_output()
        with patch.object(cli.SwapKVM, "wake_display"):
            code, _, stderr = self.invoke("omarchy")
        self.assertEqual(code, 1)
        self.assertIn("HDMI-A-1 is disabled", stderr)
        self.assertEqual(self.writes(), [])

    def test_check_legacy_output(self):
        self.assertEqual(self.invoke("check"), (0, "\n", ""))
        self.assertEqual(self.writes(), [])
        self.monitor = "0x12"
        self.assertEqual(self.invoke("check"), (0, "\n", ""))
        self.assertEqual(self.writes(), ["0x11"])

        self.monitor = "0x12"
        self.stuck = {"ViewSonic"}
        self.here = {}
        self.assertEqual(self.invoke("check"), (1, f"ViewSonic, {MOUSE}, {KEYBOARD}\n", ""))
        self.monitor = "0x11"
        self.here = {MOUSE: "/mouse"}
        self.assertEqual(self.invoke("check"), (1, f"{KEYBOARD}\n", ""))

    def test_status_is_read_only(self):
        self.monitor = "0x12"
        del self.here[KEYBOARD]
        for args in [("status", "--json"), ("status", "--json", "--monitor-only")]:
            with self.subTest(args=args):
                self.commands.clear()
                code, stdout, stderr = self.invoke(*args)
                self.assertEqual((code, stderr), (0, ""))
                status = json.loads(stdout)
                self.assertEqual(status["monitor"], {"host": "mac", "source": "0x12"})
                self.assertEqual(status["devices"]["mouse"]["name"], MOUSE)
                if len(args) == 2:
                    self.assertIs(status["devices"]["mouse"]["connected"], True)
                    self.assertIs(status["devices"]["keyboard"]["connected"], False)
                else:
                    self.assertNotIn("connected", status["devices"]["mouse"])
                self.assertEqual(self.commands, [["ddcutil", "--bus", "3", "getvcp", "60"]])
                self.assertEqual(self.sends, [])
                self.assertFalse((self.fake_root / "swapkvm.lock").exists())

    def test_invalid_settings(self):
        self.config.parent.mkdir()
        invalid = {
            "unknown_key": 1, "connector": "../HDMI-A-1", "ddc_bus": True,
            "omarchy_source": "0x12", "mac_source": "HDMI", "mouse_name": "",
            "mouse_feature_index": 0, "keyboard_name": MOUSE,
            "keyboard_feature_index": 256, "mac_channel": 4,
        }
        for key, value in invalid.items():
            with self.subTest(key=key):
                self.config.write_text(json.dumps({key: value}))
                code, stdout, stderr = self.invoke("status", "--json")
                self.assertEqual((code, stderr), (1, ""))
                self.assertIn(key, json.loads(stdout)["errors"]["settings"])
        self.assertEqual(self.commands, [])
        self.assertEqual(self.sends, [])

    def test_ddc_error_reports_the_command_and_bus(self):
        failed = subprocess.CompletedProcess([], 1, "", "Permission denied")
        with patch.object(cli, "run", return_value=failed):
            code, stdout, stderr = self.invoke("status", "--json")
        self.assertEqual((code, stderr), (1, ""))
        self.assertEqual(json.loads(stdout)["errors"]["monitor"], "ddcutil getvcp (bus 3): Permission denied")


if __name__ == "__main__":
    unittest.main()
