# SPDX-License-Identifier: MIT
"""The Mac itself: what it says and what is done to it
(docs /system/install, M1 Macs). Every act finds its partition by its own
identity at that moment; a name like disk0s4 is never kept."""
import contextlib, functools, hashlib, json, os, plistlib, re, subprocess, time, uuid as uuids

import lisa_apple
from lisa_preflight import KEPT_FREE, Refused, Space
from lisa_record import EMPTIED, Unexplained

# What diskutil is asked for, by what it then calls the partition. `%Linux%`
# and no other spelling: macOS 27.2 answers `%Linux Filesystem%` and the type's
# own number with an extra Apple_Boot partition taken out of the space.
ASKED = {"Apple_APFS": None, "EFI": "%EFI%", "Linux Filesystem": "%Linux%"}


HEAD = 1 << 17


def mark(head):
    """What a partition begins with: its filesystem's own number, or a digest
    of its first 128 KiB."""
    if head[1080:1082] == b"\x53\xef":
        return f"ext4 {uuids.UUID(bytes=head[1128:1144])}"
    if head[65600:65608] == b"_BHRfS_M":
        return f"btrfs {uuids.UUID(bytes=head[65568:65584])}"
    if head[510:512] == b"\x55\xaa" and head[82:87] == b"FAT32":
        return f"fat {int.from_bytes(head[67:71], 'little'):08x}"
    return "empty" if not any(head) else "other " + hashlib.sha256(head).hexdigest()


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


def act(change):
    """An act on the disk: it looks for itself, and no look outlives it."""
    @functools.wraps(change)
    def done(self, *args):
        self._seen = None
        try:
            return change(self, *args)
        finally:
            self._seen = None
    return done


class RealMac:
    """The acts of lisa_flow on one disk of this Mac."""

    def __init__(self, dutil, disk, end=None, contents=None, kept=(), say=print):
        self.dutil, self.name, self.contents, self.kept, self.say = dutil, disk, contents, kept, say
        self._seen = None
        self.wait = lambda text: contextlib.nullcontext()  # shows a slow step to the person
        self.rest = lambda: None                           # ends the open row
        self.over = contextlib.nullcontext                 # keeps Asahi's own words inside it

    # -- what it says -----------------------------------------------------

    def _parts(self):
        """This disk and the containers in it, asked anew. macOS can say it of
        every disk at once, and takes seconds for each other one."""
        self._seen = self._asked(self._look)
        return self._seen

    def _asked(self, question):
        """Its answer. Now and then macOS says nothing of a disk that is there,
        and says it a moment later (4 of 1071 lists on 27.2.1); a question
        changes nothing, so it is asked again."""
        for _ in range(20):
            try:
                return question()
            except (KeyError, subprocess.CalledProcessError) as error:
                said = error
                time.sleep(0.5)
        raise Unexplained(f"macOS says nothing of {self.name}: {said!r}")

    def _look(self):
        d = self.dutil
        d.get_list()
        d.ctnr_by_ref, d.ctnr_by_store = {}, {}
        mine = {p["DeviceIdentifier"] for p in d.disk_parts[self.name].get("Partitions", [])}
        for name, disk in d.disk_parts.items():
            if mine & {s["DeviceIdentifier"] for s in disk.get("APFSPhysicalStores", [])}:
                d.get_apfs_list(name)
        return [p for p in d.get_partitions(self.name) if not p.free]

    @staticmethod
    def _one(parts, uuid):
        found = [p for p in parts if p.uuid == uuid]
        if len(found) != 1:
            raise Unexplained(f"partition {uuid} is not on this disk")
        return found[0]

    def part(self, uuid):
        """The partition as it is now; every act begins here."""
        return self._one(self._parts(), uuid)

    def _looked(self, uuid):
        """The partition in the look `table` just took: one check judges one look."""
        return self._one(self._seen or self._parts(), uuid)

    def table(self):
        return [dict(uuid=p.uuid, type=p.type, offset=p.offset, size=p.size)
                for p in sorted(self._parts(), key=lambda p: p.offset)]

    def disk(self):
        """Apple gives its internal disk no identity of its own; its first
        partition's is made with the disk and never remade by an install."""
        parts = self._parts()
        info = self._asked(lambda: self.dutil.get("info", "-plist", self.name))
        return {"uuid": parts[0].uuid, "size": info["Size"], "model": info["MediaName"]}

    def end(self):
        return self.dutil.get_disk_usable_range(self.name)[1]

    def space(self, uuid):
        part = self.part(uuid)
        limits = self._asked(lambda: self.dutil.get_resize_limits(part.name))
        return Space(size=part.size, free=part.container["CapacityFree"], smallest=limits["MinimumSizePreferred"])

    def inside(self, uuid):
        """The container in a partition and its volumes, or None."""
        c = self._looked(uuid).container
        ids = {v["DeviceIdentifier"]: v["APFSVolumeUUID"] for v in c["Volumes"]} if c else {}
        return c and dict(container=c["APFSContainerUUID"], stores=sorted(s["DiskUUID"] for s in c["PhysicalStores"]),
                          groups=sorted([g["APFSVolumeGroupUUID"], sorted(ids.get(v["DeviceIdentifier"], "?") for v in g["Volumes"])]
                                        for g in c["VolumeGroups"]),
                          volumes=sorted([v["APFSVolumeUUID"], v["Name"]] for v in c["Volumes"]))

    def name_of(self, uuid):
        return self._looked(uuid).name

    def mark(self, uuid):
        with open(f"/dev/r{self._looked(uuid).name}", "rb", buffering=0) as f:
            head = f.read(HEAD)
        if len(head) < HEAD:
            raise Unexplained(f"{uuid} cannot be read")
        return mark(head)

    def identity(self, row):
        """What tells a partition from another in its place."""
        return self.inside(row["uuid"]) if row["type"] == "Apple_APFS" else self.mark(row["uuid"])

    def judged(self, row, seen):
        """The partition, looked at anew right before it is touched: the one
        in the record, and what was judged to be in it."""
        part = self.part(row["uuid"])
        if (part.type, part.offset, part.size) != (row["type"], row["offset"], row["size"]) or self.identity(row) != seen:
            raise Unexplained(f"partition {part.uuid} changed right before it was to be touched")
        return part

    def expected(self, created, install):
        """What each partition begins with once Lisa is in it."""
        return self.contents.marks(created, install)

    # -- the last looks ---------------------------------------------------

    def healthy(self, uuid):
        name = self.part(uuid).name
        with self.wait("Checking macOS's disk. This takes a few minutes."):
            return run("diskutil", "verifyVolume", name).returncode == 0

    def check_health(self, uuid):
        if not self.healthy(uuid):
            raise Refused("macOS finds something wrong with this Mac's disk.",
                          "Run First Aid in Disk Utility, then run this line again.")

    def check_room(self, uuid, size):
        space = self.space(uuid)
        if size < max(space.smallest, space.size - space.free + KEPT_FREE):
            raise Refused("The free space changed since you confirmed.", "Run this line again.")

    def check_kept(self):
        with self.wait("Checking the downloads once more"):
            for check in self.kept:
                check()

    # -- the acts ---------------------------------------------------------

    @act
    def shrink(self, uuid, size):
        self.dutil.resizeContainer(self.part(uuid).name, size)

    grow = shrink

    @act
    def create(self, after, part):
        kind = ASKED[part["type"]]
        how = ("apfs", part["label"]) if kind is None else (kind, "%noformat%")
        self.dutil.action("addPartition", self.part(after).name, *how, str(part["size"]))

    @staticmethod
    def _volume(part, uuid):
        found = [v for v in (part.container or {"Volumes": ()})["Volumes"] if v["APFSVolumeUUID"] == uuid]
        if len(found) != 1:
            raise Unexplained(f"volume {uuid} is not in {part.uuid}")
        return found[0]["DeviceIdentifier"]

    @act
    def data_volume(self, row, seen, volume):
        self.dutil.changeVolumeRole(self._volume(self.judged(row, seen), volume), "D")

    @act
    def add_volume(self, row, seen, label, role, beside):
        part = self.judged(row, seen)
        more = {"groupWith": self._volume(part, beside)} if beside else {}
        self.dutil.addVolume(part.container["ContainerReference"], label, role=role, **more)

    @act
    def name_volumes(self, row, seen, names):
        self.judged(row, seen)
        for volume, name in names.items():  # each new name makes the last look old
            self.dutil.rename(self._volume(self.part(row["uuid"]), volume), name)

    @act
    def remove(self, row, seen):
        part = self.judged(row, seen)
        if part.container is not None:
            self.dutil.action("apfs", "deleteContainer", part.container["ContainerReference"])
            # The emptied partition can still show, and go by itself.
            for _ in range(20):
                if (EMPTIED, row["offset"]) not in {(p.type, p.offset) for p in self._parts()}:
                    break
                time.sleep(0.5)
        else:
            self.dutil.action("eraseVolume", "free", "free", part.name)

    @act
    def write(self, created, record, seen):
        for row in created:
            self.judged(row, seen[row["uuid"]])
        with self.over():
            self.contents.write(self, created, record, seen)

    @act
    def choose_start(self, created, seen):
        self.rest()   # macOS asks for the password here
        self.contents.choose_start(self, created, seen)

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
