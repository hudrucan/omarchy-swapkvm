import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FAKES = {
    "ssh": 'for a; do last=$a; done; echo "ssh $last" >> "$LOG"\n'
           '[ "$last" = omarchy ] && exit "$MONITOR_RC"\n'
           'n=$(grep -c "ssh check" "$LOG"); [ "$n" -ge "$ARRIVES" ] && { echo; exit 0; }\n'
           'echo "MX Keys Mini"; exit 1\n',
    "fakepy": 'echo "helper $1 $2 $3" >> "$LOG"; exit 1\n',
    "osascript": 'echo "notify $2" >> "$LOG"\n',
}


class MacSwitchTest(unittest.TestCase):
    def run_switch(self, monitor_rc=0, arrives=1, **extra):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in FAKES.items():
                path = Path(tmp, name)
                path.write_text("#!/bin/sh\n" + body)
                path.chmod(0o755)
            log = Path(tmp, "log")
            log.touch()
            env = {"PATH": f"{tmp}:{os.environ['PATH']}", "LOG": str(log), "MONITOR_RC": str(monitor_rc),
                   "ARRIVES": str(arrives), "SWAPKVM_HOST": "desk", "SWAPKVM_PYTHON": "fakepy", **extra}
            done = subprocess.run([REPO / "mac/desk-switch"], env=env, capture_output=True, text=True)
            return done.returncode, log.read_text().splitlines()

    helper = f"helper {REPO}/third_party/softkvm/logi_hidpp.py switch 2"

    def test_all_arrive_even_if_helper_reports_failure(self):
        self.assertEqual(self.run_switch(), (0, ["ssh omarchy", self.helper, "ssh check"]))

    def test_unreachable_omarchy_keeps_devices(self):
        self.assertEqual(self.run_switch(monitor_rc=255), (1, ["ssh omarchy"]))

    def test_retry_then_success(self):
        self.assertEqual(self.run_switch(arrives=2), (0, ["ssh omarchy"] + [self.helper, "ssh check"] * 2))

    def test_gives_up_with_notification(self):
        code, log = self.run_switch(arrives=9)
        self.assertEqual(code, 1)
        self.assertEqual(log.count("ssh check"), 3)
        self.assertIn("Did not move to Omarchy: MX Keys Mini", log[-1])

    def test_host_is_required(self):
        code, log = self.run_switch(SWAPKVM_HOST="")
        self.assertNotEqual(code, 0)
        self.assertEqual(log, [])


if __name__ == "__main__":
    unittest.main()
