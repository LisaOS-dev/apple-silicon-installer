# SPDX-License-Identifier: MIT
"""Everything that can refuse, before the first change to the disk
(docs /system/install, M1 Macs). It judges facts it is given; lisa_mac reads them."""
from dataclasses import dataclass
import re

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


def _refuse_if(wrong, why, todo):
    if wrong:
        raise Refused(why, todo)


def local(mac):
    """What this Mac itself says, cheapest first; nothing is downloaded yet."""
    known(mac)
    attended(mac)
    age = mac.backup_age
    recent = age is not None and 0 <= age <= BACKUP_AGE
    _refuse_if(not (recent or mac.has_backup), "There is no Time Machine backup from the last day.",
               "Back up this Mac first.")
    _refuse_if(mac.partitions + 4 > MOST_PARTITIONS, "This Mac's disk has too many partitions.",
               "Four more do not fit.")
    _refuse_if(not mac.healthy, "macOS finds something wrong with this Mac's disk.",
               "Run First Aid in Disk Utility, then run this line again.")
    _refuse_if(mac.filevault not in ("on", "off"), "FileVault is not finished turning on or off.",
               "Wait until System Settings says it is done.")


def known(mac):
    """A Mac, a macOS and a firmware the installer has files for."""
    _refuse_if(mac.board not in BOARDS or mac.chip != M1,
               "This is not an M1 Mac this installer knows.", "Lisa for other Macs has its own installer.")
    _refuse_if(tuple(mac.macos) < OLDEST_MACOS, "Lisa needs macOS 13.5 or newer on this Mac.",
               "Update macOS in System Settings, then run this line again.")
    _refuse_if(not mac.firmware_known, "This macOS is not one the installer has firmware for.",
               "Update macOS in System Settings, then run this line again.")


def attended(mac):
    """Started into macOS, on power, with its owner at the screen; asked
    before every change, an undo's too."""
    _refuse_if("recovery" in mac.started.lower(), "This Mac is started in Recovery.",
               "Restart into macOS and run this line there.")
    _refuse_if(mac.started != "macOS", "The installer cannot tell how this Mac was started.",
               "Restart into macOS and run this line again.")
    _refuse_if(not mac.person, "Nobody is signed in at this Mac's own screen.",
               "Sign in there as an administrator, then run this line again.")
    _refuse_if(not mac.owner, f"{mac.person} is not an administrator who owns the startup volume.",
               "Sign in as the person who set up this Mac.")
    _refuse_if(mac.power not in ("none", "adapter"), "This Mac runs on its battery.",
               "Connect the power adapter.")


def _is_package(value):
    try:
        name, sha = value["name"], value["sha256"]
        return (isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", name)
                and isinstance(sha, str) and len(sha) == 64 and set(sha) <= set("0123456789abcdef")
                and all(type(value[k]) is int and value[k] > 0 for k in ("length", "installed")))
    except (KeyError, TypeError):
        return False


def package(provenance, board, chip, test=False):
    """The package the signed release holds for exactly this Mac.

    `provenance` is the release's own, already checked against its signed
    digest. A test release names one model and no open one; the public line
    installs open models only.
    """
    closed = Refused(f"Lisa is not open for the {BOARDS.get(board, board)} yet.",
                     "It opens after Lisa has been started and proved on one.")
    if test:
        closed = Refused(f"This test release is not for the {BOARDS.get(board, board)}.",
                         "A test release is for one model.")
    try:
        word = provenance["macInstaller"]
        rows = [(m["board"], m["chip"], m["state"]) for m in word["models"]]
        found = word["package"]
    except (KeyError, TypeError):
        raise closed
    mine = (board, f"t{chip:x}", "test" if test else "open")
    if mine not in rows or (test and len(rows) != 1) or not _is_package(found):
        raise closed
    return found


def shrink(space, install, downloads, wanted=None):
    """The macOS container's new size: `wanted` bytes given up for Lisa, or
    what the install needs. macOS keeps 38 GB free beside the downloads."""
    align = 1 << 20
    give = install if wanted is None else wanted
    keeps = space.size - space.free + KEPT_FREE + downloads
    short = keeps + install - space.size
    _refuse_if(short > 0, f"There is not enough free space: {-(-short // GB)} GB more is needed.",
               "Free that much in macOS, then run this line again.")
    _refuse_if(space.smallest + install > space.size, "macOS is holding the free space, usually for a snapshot.",
               "Finish any macOS update, delete local Time Machine snapshots in Disk Utility, then run this line again.")
    size = (space.size - give) // align * align
    _refuse_if(give < install, "That is too little for Lisa.", f"Give it at least {-(-install // GB)} GB.")
    least = -(-max(keeps, space.smallest) // align) * align
    if least - align <= size < least:
        size = least
    _refuse_if(size < least or space.size - size < install, "That leaves macOS too little.",
               f"Give Lisa at most {(space.size - least) // GB} GB.")
    return size
