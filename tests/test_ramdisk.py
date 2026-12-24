# SPDX-License-Identifier: MIT
"""Apple's recovery image is let go of however the work in it ends: while it is
attached macOS cannot remove the partition it lies on (agy, 2026-12-24)."""
import pathlib, subprocess, sys, unittest, unittest.mock
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import util


class Attached(unittest.TestCase):
    def go(self, raises=None, busy=False, refuse=False):
        log = []
        def run(args, check=False, **kw):
            log.append(args[1:]); bad = (args[1] == "attach" and refuse) or (busy and args[1] == "detach" and "-force" not in args)
            if bad and check: raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, int(bad))
        with unittest.mock.patch.object(util.subprocess, "run", run):
            with util.attached("base.dmg", "recovery"):
                log.append("work")
                if raises: raise raises
        return log

    def test_it_is_detached_after_the_work(self):
        self.assertEqual(self.go(), [["attach", "-quiet", "-readonly", "-mountpoint", "recovery", "base.dmg"], "work", ["detach", "-quiet", "recovery"]])
        self.assertEqual(self.go(busy=True)[-1], ["detach", "-quiet", "-force", "recovery"])

    def test_it_is_detached_when_the_work_stops(self):
        for error in (OSError("full"), KeyboardInterrupt()):
            log = []
            def run(args, check=False, **kw): log.append(args[1]); return subprocess.CompletedProcess(args, 0)
            with unittest.mock.patch.object(util.subprocess, "run", run), self.assertRaises(type(error)):
                with util.attached("base.dmg", "recovery"): raise error
            self.assertEqual(log, ["attach", "detach"])

    def test_the_firmware_is_collected_inside_it(self):
        text = (pathlib.Path(util.__file__).parent / "stub.py").read_text()
        self.assertTrue('with attached(img, "recovery"):' in text and '"attach"' not in text)


if __name__ == "__main__":
    unittest.main()
