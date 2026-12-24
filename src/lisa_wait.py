# SPDX-License-Identifier: MIT
"""One line that is seen to run while a step takes minutes
(docs /system/install, M1 Macs)."""
import sys, threading, time


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


class Wait:
    """`with Wait("Checking macOS's disk"):` writes the line at once, counts
    beside it until the step ends, and leaves it whole. A log gets one line."""
    def __init__(self, text, out=None, every=1):
        self.text, self.out, self.every = text, out or sys.stdout, every
        self.moving = self.out.isatty()

    def _line(self, end=""):
        self.out.write(f"\r{self.text}  {clock(time.monotonic() - self.began)}{end}")
        self.out.flush()

    def _run(self):
        while not self.ended.wait(self.every):
            self._line()

    def __enter__(self):
        self.began, self.ended = time.monotonic(), threading.Event()
        if not self.moving:
            self.out.write(self.text + "\n")
            self.out.flush()
            return self
        self._line()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *error):
        if self.moving:
            self.ended.set()
            self.thread.join()
            self._line("\n")
