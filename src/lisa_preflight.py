# SPDX-License-Identifier: MIT
"""Everything that can refuse, before the first change to the disk
(docs /system/install, M1 Macs). It judges facts it is given; lisa_mac reads them."""
from dataclasses import dataclass, field, replace

ENDING = "No partitions were changed."
GB = 1000 ** 3
KEPT_FREE = 38 * GB
OLDEST_MACOS = (13, 5)
BACKUP_AGE = 24 * 3600
MOST_PARTITIONS = 128
M1 = 0x8103
BOARDS = {"j313ap": "MacBook Air (M1, 2020)", "j457ap": "iMac (24-inch, two ports, M1, 2021)",
          "j456ap": "iMac (24-inch, four ports, M1, 2021)", "j293ap": "MacBook Pro (13-inch, M1, 2020)",
          "j274ap": "Mac mini (M1, 2020)"}


class Refused(Exception):
    """What stands in the way and what to do, for the person."""
    def __init__(self, why, todo):
        super().__init__(f"{why} {todo} {ENDING}")
        self.why, self.todo = why, todo


@dataclass(frozen=True)
class Mac:
    board: str
    chip: int
    macos: tuple
    firmware_known: bool
    started: str            # "macOS", or a recovery
    person: str             # signed in at the Mac's own screen, or None
    owner: bool             # that person administers and owns the startup volume
    power: str              # "none" (no battery), "adapter" or "battery"
    backup_age: float       # seconds, or None when macOS does not say
    has_backup: bool        # the person's own word
    partitions: int
    healthy: bool
    filevault: str          # "on", "off", "changing" or "unknown"


@dataclass(frozen=True)
class Space:
    """The macOS container, in bytes, as diskutil says it."""
    size: int
    free: int
    smallest: int           # what `resizeContainer … limits` says it can shrink to


def local(mac):
    return None


def package(provenance, board, chip, test=False):
    return provenance["macInstaller"]["package"]


def shrink(space, install, downloads, wanted=None):
    return space.size - install
