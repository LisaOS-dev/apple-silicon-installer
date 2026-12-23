# SPDX-License-Identifier: MIT
"""The Mac itself: what it says and what is done to it
(docs /system/install, M1 Macs). Every act finds its partition by its own
identity at that moment; a name like disk0s4 is never kept."""
import json, os, plistlib, re, subprocess, time

import lisa_apple
from lisa_preflight import KEPT_FREE, Refused, Space
from lisa_record import Unexplained

# What diskutil is asked for, by what it then calls the partition. `%Linux%`
# and no other spelling: macOS 27.2 answers `%Linux Filesystem%` and the type's
# own number with an extra Apple_Boot partition taken out of the space.
ASKED = {"Apple_APFS": None, "EFI": "%EFI%", "Linux Filesystem": "%Linux%"}


def run(*args, **kw):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)


def power(said):
    """`pmset -g batt`."""
    if "InternalBattery" not in said:
        return "none"
    return "adapter" if "'AC Power'" in said else "battery"


def filevault(said):
    """`fdesetup status`."""
    if re.search(r"in progress|deferred", said, re.I):
        return "changing"
    found = re.search(r"^FileVault is (On|Off)\.", said, re.M)
    return found.group(1).lower() if found else "unknown"


def backup_age(said, now):
    """`tmutil latestbackup`: the seconds since it, or None when it says none."""
    found = re.findall(r"(\d{4}-\d\d-\d\d-\d{6})(?:\.backup)?/?\s*$", said.strip())
    if not found:
        return None
    return now - time.mktime(time.strptime(found[0], "%Y-%m-%d-%H%M%S"))


class RealMac:
    """The acts of lisa_flow on one disk of this Mac."""

    def __init__(self, dutil, disk, end=None, contents=None, kept=(), say=print):
        self.dutil, self.name, self.contents, self.kept, self.say = dutil, disk, contents, kept, say

    # -- what it says -----------------------------------------------------

    def _parts(self):
        self.dutil.get_info()
        return [p for p in self.dutil.get_partitions(self.name) if not p.free]

    def part(self, uuid):
        found = [p for p in self._parts() if p.uuid == uuid]
        if len(found) != 1:
            raise Unexplained(f"partition {uuid} is not on this disk")
        return found[0]

    def table(self):
        return [dict(uuid=p.uuid, type=p.type, offset=p.offset, size=p.size)
                for p in sorted(self._parts(), key=lambda p: p.offset)]

    def disk(self):
        """Apple gives its internal disk no identity of its own; its first
        partition's is made with the disk and never remade by an install."""
        parts = self._parts()
        info = self.dutil.disks[self.name]
        return {"uuid": parts[0].uuid, "size": info["Size"], "model": info["MediaName"]}

    def end(self):
        return self.dutil.get_disk_usable_range(self.name)[1]

    def space(self, uuid):
        part = self.part(uuid)
        return Space(size=part.size, free=part.container["CapacityFree"],
                     smallest=self.dutil.get_resize_limits(part.name)["MinimumSizePreferred"])

    def inside(self, uuid):
        """The container in a partition and its volumes, or None."""
        c = self.part(uuid).container
        return c and dict(container=c["APFSContainerUUID"], stores=sorted(s["DiskUUID"] for s in c["PhysicalStores"]),
                          groups=sorted(g["APFSVolumeGroupUUID"] for g in c["VolumeGroups"]),
                          volumes=sorted([v["APFSVolumeUUID"], v["Name"]] for v in c["Volumes"]))

    # -- the last looks ---------------------------------------------------

    def healthy(self, uuid):
        return run("diskutil", "verifyVolume", self.part(uuid).name).returncode == 0

    def check_health(self, uuid):
        if not self.healthy(uuid):
            raise Refused("macOS finds something wrong with this Mac's disk.",
                          "Run First Aid in Disk Utility, then run this line again.")

    def check_room(self, uuid, size):
        space = self.space(uuid)
        if size < max(space.smallest, space.size - space.free + KEPT_FREE):
            raise Refused("The free space changed since you confirmed.", "Run this line again.")

    def check_kept(self):
        for check in self.kept:
            check()

    # -- the acts ---------------------------------------------------------

    def shrink(self, uuid, size):
        self.dutil.resizeContainer(self.part(uuid).name, size)

    grow = shrink

    def create(self, after, part):
        kind = ASKED[part["type"]]
        how = ("apfs", part["label"]) if kind is None else (kind, "%noformat%")
        self.dutil.action("addPartition", self.part(after).name, *how, str(part["size"]))

    def remove(self, row):
        part = self.part(row["uuid"])
        if (part.type, part.offset, part.size) != (row["type"], row["offset"], row["size"]):
            raise Unexplained(f"partition {part.uuid} changed right before it was to be removed")
        if part.container is not None:
            self.dutil.action("apfs", "deleteContainer", part.container["ContainerReference"])
        else:
            self.dutil.action("eraseVolume", "free", "free", part.name)

    def write(self, created, record):
        self.contents.write(self, created, record)

    def choose_start(self, created):
        self.contents.choose_start(self, created)

    def macos_is_startup(self):
        chosen = run("bless", "--getBoot").stdout.decode().strip()
        if not re.fullmatch(r"/dev/disk\d+s\d+(s\d+)?", chosen):
            return False
        group = [self.dutil.get("info", "-plist", v).get("APFSVolumeGroupID") for v in (chosen, "/")]
        return group[0] is not None and group[0] == group[1]

    def efi_copy(self, created):
        """The copy for reading; one that cannot be read says nothing."""
        efi = [r for r in created if r["type"] == "EFI"]
        if not efi or efi[0]["uuid"] not in {r["uuid"] for r in self.table()}:
            return None
        try:
            with open(os.path.join(self.dutil.mount(self.part(efi[0]["uuid"]).name), "lisa", "install.json")) as f:
                value = json.load(f)
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError, plistlib.InvalidFileException):
            return None
        return value if isinstance(value, dict) else {}


class Facts:
    """What `lisa_preflight.local` judges, each read or asked only when it
    comes to it: a Mac that is refused early is asked nothing."""
    def __init__(self, sysinfo, owners, mac, container, firmware_known, ask):
        self.board, self.chip = sysinfo.device_class, sysinfo.chip_id
        self.macos = tuple(int(n) for n in sysinfo.macos_ver.split("."))
        self.firmware_known, self.started, self.person = firmware_known, sysinfo.boot_mode, sysinfo.login_user
        self.owner = self.person in (owners or ())
        self._mac, self._container, self._ask = mac, container, ask

    power = property(lambda self: power(run("pmset", "-g", "batt").stdout.decode()))
    backup_age = property(lambda self: backup_age(run("tmutil", "latestbackup").stdout.decode(), time.time()))
    has_backup = property(lambda self: self._ask())
    partitions = property(lambda self: len(self._mac.table()))
    healthy = property(lambda self: self._mac.healthy(self._container))
    filevault = property(lambda self: filevault(run("fdesetup", "status").stdout.decode()))
