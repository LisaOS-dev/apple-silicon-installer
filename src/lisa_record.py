# SPDX-License-Identifier: MIT
"""What the installer did to this Mac's disk, and what may be undone.

docs /system/install, M1 Macs: the record on macOS is root's alone and is the
only word that lets a partition be removed; the copy on the EFI partition is
for reading. Nothing here runs a command: it judges tables it is given.

A table is the disk's partitions in order, each a dict of `uuid`, `type`,
`offset` and `size`; free space is not a row.
"""
import fcntl, json, os, stat

DIRECTORY = "/Library/Application Support/Lisa Installer"
FIELDS = ("uuid", "type", "offset", "size")
# What a Mac starts and recovers with: never made, moved or removed here.
APPLE_ONLY = ("Apple_APFS_ISC", "Apple_APFS_Recovery")

EMPTIED = "Apple_KFS"

class Unexplained(Exception):
    """The disk is not as the record says; nothing further is done to it."""


def table(partitions):
    """The rows of a diskutil partition list, free space left out."""
    return [{k: getattr(p, k) for k in FIELDS} for p in partitions if not p.free]


def _need(ok, detail):
    if not ok:
        raise Unexplained(detail)


def _by_uuid(rows, what):
    try:
        found = {r["uuid"]: {k: r[k] for k in FIELDS} for r in rows}
    except (KeyError, TypeError) as error:
        raise Unexplained(f"{what} is malformed: {error!r}")
    _need(len(found) == len(rows) and None not in found, f"{what} has a partition without an identity of its own")
    return found


def _resized(expected, change, larger):
    if change is None:
        return
    uuid, size = change
    row = expected.get(uuid)
    _need(row and row["type"] == "Apple_APFS", f"{uuid} is not a macOS container on this disk")
    _need(size > row["size"] if larger else 0 < size < row["size"], f"{uuid} was not to be {size} bytes")
    row["size"] = size


def only_these_changed(before, after, *, shrunk=None, created=(), removed=(), grown=None):
    """Raise Unexplained unless `after` is `before` with exactly these changes.

    `shrunk` and `grown` are (uuid, new size), `created` rows, `removed` uuids.
    """
    expected, found = _by_uuid(before, "the table before"), _by_uuid(after, "the table after")
    _resized(expected, shrunk, larger=False)
    _resized(expected, grown, larger=True)
    for uuid in removed:
        _need(uuid in expected and expected[uuid]["type"] not in APPLE_ONLY, f"{uuid} was not to be removed")
        del expected[uuid]
    for uuid, row in _by_uuid(created, "the new partitions").items():
        _need(uuid not in expected and row["type"] not in APPLE_ONLY, f"{uuid} was not to be created")
        expected[uuid] = row
    for uuid in sorted(expected.keys() | found.keys()):
        _need(expected.get(uuid) == found.get(uuid),
              f"partition {uuid} should be {expected.get(uuid)} and is {found.get(uuid)}")


def _macos(record, now):
    """The macOS container's row now; everything that was there before the
    install must still be, and only that container may have another size."""
    before, found = _by_uuid(record["before"], "the record's table"), _by_uuid(now, "the disk")
    _need(record["container"] in before, "the record names no container it shrunk")
    for uuid, row in before.items():
        here = found.get(uuid)
        _need(here is not None, f"partition {uuid} was there before the install and is gone")
        if uuid == record["container"]:
            _need(here["size"] <= row["size"], "the macOS container is larger than before the install")
            row = dict(row, size=here["size"])
        _need(here == row, f"partition {uuid} changed since the install")
    return found[record["container"]]


def _overlaps(a, b):
    return a["offset"] < b["offset"] + b["size"] and b["offset"] < a["offset"] + a["size"]


def begun(record, uuid):
    return any(name == f"undo:{uuid}" for name, _ in record["steps"])


def still_here(record, made, now):
    """The partition `made` as the disk has it now, or None.

    An emptied container can stay behind as another type under another identity
    (`leftover`); it is known only by what the record says of it.
    """
    left = record.get("left", {}).get(made["uuid"], {}).get("row")
    return next((row for row in now if row["uuid"] == made["uuid"] or row == left), None)


def leftover(record, made, now):
    """What can be the emptied container of `made`, or None: in its own place,
    and it can have grown over what was free after it, to the end of the space
    macOS gave (measured on macOS 27.2.1). Whose it is, only a look right after
    the removal can say."""
    macos = next((r for r in record["before"] if r["uuid"] == record["container"]), None)
    known = {r["uuid"] for r in record["before"] + record["created"]}
    for row in now:
        if made["type"] == "Apple_APFS" and row["type"] == EMPTIED and row["uuid"] not in known \
                and row["offset"] == made["offset"] and row["size"] >= made["size"] \
                and macos and row["offset"] + row["size"] <= macos["offset"] + macos["size"]:
            return row
    return None


def label(record, name):
    """What the installer calls something until the record holds its identity:
    no other install, and nobody by accident, gives it this name."""
    return f"{name} {record['install'][:8]}"


def same_inside(record, made, inside):
    """Raise Unexplained unless the container in `made` is the one this
    install made there, holding what it put in and nothing else."""
    uuid = made["uuid"]
    known, going = record.get("inside", {}).get(uuid), begun(record, uuid)
    _need(known is not None, f"the record does not say what is in {uuid}")
    if inside is None:
        return _need(going, f"the container in {uuid} is gone")
    _need((inside["container"], inside["stores"]) == (known["container"], known["stores"]), f"{uuid} holds another container")
    made_in, here = {v for v, _ in known["volumes"]}, {v for v, _ in inside["volumes"]}
    # A volume made right before a stop is not in the record; its name says whose it is.
    steps = [s for s in record["steps"] if not s[0].startswith("undo:")]
    at = steps[-1] if steps else ["", ""]
    making = label(record, at[0][7:]) if at[0].startswith("volume:") and at[1] == "started" else None
    changing = making or at == ["volumes", "started"]
    new = [v for v, name in inside["volumes"] if v not in made_in and making and name == making]
    ours, groups = made_in | set(new[:1]), {g: set(members) for g, members in known["groups"]}
    _need(here <= ours and (going or made_in <= here), f"the volumes in {uuid} are not the ones made there")
    for group, members in inside["groups"]:
        members, was = set(members), groups.get(group, set())
        _need(members and (members == was or (going and members <= was) or (changing and was <= members <= ours)),
              f"{uuid} holds another volume group")
    _need(going or set(groups) <= {g for g, _ in inside["groups"]}, f"a volume group in {uuid} is gone")


def same_mark(record, made, mark):
    """Raise Unexplained unless what a partition begins with is what was there
    when it was made, or what this install writes into it."""
    allowed = record.get("marks", {}).get(made["uuid"], [])
    steps = [s for s in record["steps"] if not s[0].startswith("undo:")]
    # A format blanks the beginning before it writes its own: a cut there leaves nothing to know it by.
    blank = begun(record, made["uuid"]) or steps[-1:] == [["write", "started"]]
    _need(mark in allowed or (mark == "empty" and blank), f"{made['uuid']} begins with {mark}, not {allowed}")


def undo_plan(record, now, disk, efi_copy=None):
    """The partitions to remove, last made first; Unexplained when any of them
    is not exactly what the record says this installer made.

    `efi_copy` can only stop an undo: it may be older than the record, never
    say anything the record does not.
    """
    _need(record["disk"] == disk, "the record is of another disk")
    created, before = _by_uuid(record["created"], "the record"), _by_uuid(record["before"], "the record's table")
    for uuid, row in created.items():
        _need(uuid not in before and row["type"] not in APPLE_ONLY, f"the record claims {uuid}, which it did not make")
    if efi_copy is not None:
        try:
            made = record["created"] + record.get("gone", [])
            agrees = efi_copy["install"] == record["install"] and all(row in made for row in efi_copy["created"])
        except (KeyError, TypeError):
            agrees = False
        _need(agrees, "the copy on the EFI partition contradicts the record")
    _macos(record, now)
    found = _by_uuid(now, "the disk")
    going = []
    for uuid, row in reversed(created.items()):
        here = still_here(record, row, found.values())
        if here is None:
            _need(begun(record, uuid), f"partition {uuid} is gone and this installer did not remove it")
        else:
            _need(here["uuid"] != uuid or here == row, f"partition {uuid} is not as it was made")
            going.append(here)
        for other in found.values():
            _need(other is here or not _overlaps(row, other), f"{other['uuid']} is where {uuid} was made")
    return going


def grow_limit(record, now, disk_end):
    """The largest size the macOS container may take back: its own old size,
    or less when something stands in the space beside it."""
    macos = _macos(record, now)
    original = _by_uuid(record["before"], "the record's table")[record["container"]]["size"]
    next_one = min([r["offset"] for r in now if r["offset"] > macos["offset"]] + [disk_end])
    return min(original, next_one - macos["offset"])


class Record:
    """The record on macOS. `owner` is the only account that may hold it."""
    SHAPE = {"install": str, "disk": dict, "before": list, "container": str, "created": list, "steps": list, "plan": dict}

    def __init__(self, directory=DIRECTORY, owner=0):
        self.directory, self.owner = directory, owner
        self.path = os.path.join(directory, "install.json")

    def exists(self):
        return os.path.lexists(self.path)

    def _held(self, path, kind):
        try:
            found = os.lstat(path)
        except OSError as error:
            raise Unexplained(f"there is no record at {path}: {error.strerror}")
        _need(kind(found.st_mode) and found.st_uid == self.owner and not found.st_mode & 0o077,
              f"{path} is not the installer's alone")

    def load(self):
        self._held(self.directory, stat.S_ISDIR)
        self._held(self.path, stat.S_ISREG)
        try:
            with open(self.path, encoding="utf-8") as f:
                value = json.load(f)
        except (OSError, ValueError) as error:
            raise Unexplained(f"the record cannot be read: {error}")
        _need(isinstance(value, dict) and all(isinstance(value.get(k), t) for k, t in self.SHAPE.items())
              and all(isinstance(s, list) and len(s) == 2 for s in value["steps"]), "the record is not whole")
        return value

    def _save(self, value):
        """The whole new record or the whole old one, whenever the power goes."""
        self._held(self.directory, stat.S_ISDIR)
        fresh = self.path + ".new"
        fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(value, f, sort_keys=True, indent=1)
            f.flush()
            _to_the_disk(f.fileno())
        os.replace(fresh, self.path)
        folder = os.open(self.directory, os.O_RDONLY)
        try:
            _to_the_disk(folder)
        finally:
            os.close(folder)

    def begin(self, install, disk, before, container, plan=None):
        _need(not self.exists(), "this Mac already has a record of an install; finish it or undo it first")
        if not os.path.lexists(self.directory):
            os.mkdir(self.directory, 0o700)
        self._save(dict(install=install, disk=disk, before=before, container=container, plan=plan or {}, created=[], steps=[]))

    def step(self, name, state, created=None, removed=None, inside=None, marks=None):
        value = self.load()
        last = value["steps"][-1] if value["steps"] else None
        _need(state == "started" or (state == "done" and last == [name, "started"]), f"{name} was never started")
        value["steps"].append([name, state])
        if created:
            value["created"].append({k: created[k] for k in FIELDS})
        if inside is not None:
            value["inside"] = dict(value.get("inside", {}), **inside)
        if marks is not None:
            value["marks"] = dict(value.get("marks", {}), **marks)
        if removed:
            value["gone"] = value.get("gone", []) + [r for r in value["created"] if r["uuid"] == removed]
            value["created"] = [r for r in value["created"] if r["uuid"] != removed]
        self._save(value)

    def left(self, made, row, mark):
        """What macOS left of `made`, seen right after its removal."""
        value = self.load()
        value["left"] = dict(value.get("left", {}), **{made["uuid"]: dict(row={k: row[k] for k in FIELDS}, mark=mark)})
        self._save(value)

    def undoing(self):
        """The person asked for the undo; from here an install only goes back."""
        self._save(dict(self.load(), undoing=True))

    def retire(self):
        """An undo that ended: the record is kept under another name, and the
        Mac may be installed again."""
        value = self.load()
        safe = "".join(c for c in value["install"] if c.isalnum() or c in "-.")
        os.replace(self.path, os.path.join(self.directory, f"undone-{safe}.json"))

    def stopped_at(self):
        steps = self.load()["steps"]
        return steps[-1][0] if steps and steps[-1][1] == "started" else None


def _to_the_disk(fd):
    # macOS's fsync stops at the drive's own cache; this one does not.
    full = getattr(fcntl, "F_FULLFSYNC", None)
    try:
        if full is not None:
            fcntl.fcntl(fd, full)
            return
    except OSError:
        pass
    os.fsync(fd)
