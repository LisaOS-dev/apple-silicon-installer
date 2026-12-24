# SPDX-License-Identifier: MIT
"""The M1 reader and its two EFI copies (/system/install, Two copies for startup)."""
import hashlib
import os
from pathlib import Path
import stat
import struct

from lisa_signed import NotSigned

# stage1/build.sh on 809541515659, and Assembly tools/m1_start.py's bare STAGE.
READER_SHA256 = "f87c630e796d79e54ded8577e945a4bebe59fb57a546e16a004172afdbb02b62"
STAGE_SHA256 = "0d612166d6794733ed25b17e758a33faf33fac7de954e4f9e5c21e00a7276114"
READER = Path("boot/m1n1.bin")  # the exact path osinstall uses
PRIMARY = "m1n1/boot.bin"
SPARE = "m1n1/boot.prev"
HEADER = struct.Struct("<8sQ32s16x")
MAX = 32 << 20


def require(ok):
    if not ok:
        raise NotSigned("The M1 startup files do not match this installer.")


def reader(path=READER):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= MAX)
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == READER_SHA256)
    return data


def preflight(template, archive, first=READER):
    """Run before any partition change, including when resuming."""
    reader(first)
    require(isinstance(template, dict) and isinstance(template.get("partitions"), list))
    require(all(isinstance(row, dict) for row in template["partitions"]))
    require(template.get("boot_object") == "m1n1.bin" and template.get("next_object") == PRIMARY)
    efi = [p for p in template["partitions"] if p.get("type") == "EFI"]
    require(len(efi) == 1 and efi[0].get("source") == "esp" and efi[0].get("format") == "fat")
    names = set()
    for info in archive.infolist():
        name = info.filename
        require(name.casefold() not in names and not stat.S_ISLNK(info.external_attr >> 16))
        require(not any(piece in ("", ".", "..") for piece in name.split("/")) and "\\" not in name)
        names.add(name.casefold())
    require("esp/" + PRIMARY in names and "esp/" + SPARE not in names)
    info = archive.getinfo("esp/" + PRIMARY)
    require(0 < info.file_size <= MAX)
    data = archive.read(info)
    digest = hashlib.sha256(data).digest()
    require(digest.hex() == STAGE_SHA256)
    return HEADER.pack(b"LISAM1V1", len(data), digest) + data


def same(path, expected):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == len(expected))
    require(path.read_bytes() == expected)


def verify_boot_object(path, uuid):
    """osinstall builds this file on the startup volume for Recovery."""
    uuid = uuid.lower()
    variables = (f"chosen.asahi,efi-system-partition={uuid}\nchainload={uuid};{PRIMARY}\n").encode("ascii")
    same(Path(path), reader() + variables + bytes(4))


def verify(esp, blob):
    esp = Path(esp)
    require(not (esp/"m1n1").is_symlink())
    for name in (PRIMARY, SPARE):
        same(esp/name, blob)


def install(esp, blob):
    """Only on a newly formatted ESP. Undo retires this whole recorded partition."""
    esp = Path(esp)
    require(not (esp/"m1n1").is_symlink())
    same(esp/PRIMARY, blob[HEADER.size:])
    require(not os.path.lexists(esp/SPARE))
    for name, flags in ((SPARE, os.O_CREAT | os.O_EXCL), (PRIMARY, os.O_TRUNC)):
        with os.fdopen(os.open(esp/name, os.O_WRONLY | os.O_NOFOLLOW | flags, 0o644), "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.sync()  # include the FAT directory entry before touching the other file
        same(esp/name, blob)
    verify(esp, blob)
