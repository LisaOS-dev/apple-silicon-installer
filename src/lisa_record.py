# SPDX-License-Identifier: MIT
"""What the installer did to this Mac's disk, and what may be undone.

docs /system/install, M1 Macs: the record on macOS is root's alone and is the
only word that lets a partition be removed; the copy on the EFI partition is
for reading. Nothing here runs a command: it judges tables it is given.

A table is the disk's partitions in order, each a dict of `uuid`, `type`,
`offset` and `size`; free space is not a row.
"""
import json, os, stat

DIRECTORY = "/Library/Application Support/Lisa Installer"
FIELDS = ("uuid", "type", "offset", "size")
# What a Mac starts and recovers with: never made, moved or removed here.
APPLE_ONLY = ("Apple_APFS_ISC", "Apple_APFS_Recovery")


class Unexplained(Exception):
    """The disk is not as the record says; nothing further is done to it."""


def table(partitions):
    """The rows of a diskutil partition list, free space left out."""
    return [{k: getattr(p, k) for k in FIELDS} for p in partitions if not p.free]


def only_these_changed(before, after, *, shrunk=None, created=(), removed=(), grown=None):
    return None


def undo_plan(record, now, disk, efi_copy=None):
    return list(record["created"])


def grow_limit(record, now, disk_end):
    return disk_end


class Record:
    def __init__(self, directory=DIRECTORY, owner=0):
        self.directory, self.owner = directory, owner
        self.path = os.path.join(directory, "install.json")

    def load(self):
        with open(self.path) as f:
            return json.load(f)

    def save(self, value):
        os.makedirs(self.directory, exist_ok=True)
        with open(self.path, "w") as f:
            json.dump(value, f)

    def begin(self, install, disk, before, container):
        self.save(dict(install=install, disk=disk, before=before, container=container, created=[], steps=[]))

    def step(self, name, state, created=None):
        value = self.load()
        value["steps"].append([name, state])
        if created:
            value["created"].append(created)
        self.save(value)

    def stopped_at(self):
        return None
