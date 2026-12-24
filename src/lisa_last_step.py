# SPDX-License-Identifier: MIT
"""The step only the person can do: macOS lets nobody else approve a second
system, and only from the Recovery the power button opens."""

STEPS = """
Lisa is on this Mac. One step is left, and only you can do it.

When you press Return, this Mac shuts down. Then:

  1. Wait until the screen has been dark for 25 seconds.
  2. Press and hold the power button. Do not let go.
  3. Let go when you read "Loading startup options".
  4. Choose {name}, then Continue.
  5. If you are asked for a volume to recover, choose your macOS.
  6. A window opens. Follow it, and give your
     macOS name and password when it asks.

Take a photo of these steps: this window closes with the Mac.

If Lisa does not start: shut down, wait, and hold the power button again. To
get back to macOS, hold it and choose macOS. There you can
run the same line again to repeat this step. macOS is unchanged.
"""


def say(name, wait, off):
    print(STEPS.format(name=name))
    print("Press Return to shut down this Mac.")
    wait()
    off()
