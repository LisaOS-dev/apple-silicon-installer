# SPDX-License-Identifier: MIT
"""The step only the person can do: macOS lets nobody else approve a second
system, and only from the Recovery the power button opens."""

STEPS = """
  *{name} is on this Mac. One step is left, and only you can do it.*

  Take a photo of this page now: it closes with the Mac.

    *1*  Press Return here. This Mac shuts down.
    *2*  Wait until the screen has been dark for *25 seconds*.
    *3*  *Press and hold the power button from the first touch.*
         Do not tap it first: that opens another Recovery, where this
         step is not allowed.
    *4*  Let go when you read *"Loading startup options"*.
    *5*  Choose *{name}*, then *Continue*.
         If you are asked for a volume to recover, choose your macOS.
    *6*  A window opens. Follow it, and give your
         macOS name and password when it asks.

  If Lisa does not start: shut down, wait, and hold the power button again.
  To get back to macOS, hold it and choose macOS. There you can run the
  same line again to repeat this step. macOS is unchanged.

"""


def say(screen, name, wait, off):
    screen.page(STEPS.format(name=name))
    screen.say("Took the photo? Press Return to shut down this Mac.")
    wait()
    screen.say("This Mac is shutting down.")
    off()
