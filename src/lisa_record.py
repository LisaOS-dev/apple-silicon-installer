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
    begun = {name for name, _ in record["steps"]}
    for uuid, row in created.items():
        if uuid in found:
            # diskutil changes a container's type before it takes it out of the table.
            half_out = f"undo:{uuid}" in begun and found[uuid]["type"] not in APPLE_ONLY
            _need(found[uuid] == (dict(row, type=found[uuid]["type"]) if half_out else row),
                  f"partition {uuid} is not as it was made")
        else:
            _need(f"undo:{uuid}" in begun, f"partition {uuid} is gone and this installer did not remove it")
        for other in found.values():
            _need(other["uuid"] == uuid or not _overlaps(row, other), f"{other['uuid']} is where {uuid} was made")
    return [found[row["uuid"]] for row in reversed(record["created"]) if row["uuid"] in found]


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

    def step(self, name, state, created=None, removed=None):
        value = self.load()
        last = value["steps"][-1] if value["steps"] else None
        _need(state == "started" or (state == "done" and last == [name, "started"]), f"{name} was never started")
        value["steps"].append([name, state])
        if created:
            value["created"].append({k: created[k] for k in FIELDS})
        if removed:
            value["gone"] = value.get("gone", []) + [r for r in value["created"] if r["uuid"] == removed]
            value["created"] = [r for r in value["created"] if r["uuid"] != removed]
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
