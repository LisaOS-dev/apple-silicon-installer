# SPDX-License-Identifier: MIT
"""What the install needs from Apple's restore image, fetched and checked
before the disk changes (docs /system/install, M1 Macs).

`lisa_apple.json` pins each file by size and sha256. It is made by
`python3 lisa_apple.py pin <out.json> <version> <url>` and travels in the installer; the files
themselves come from Apple and are nowhere in Lisa's release.
"""
import hashlib, json, os, plistlib, sys, zipfile

CHUNK = 1 << 20
FIXED = ("BuildManifest.plist", "SystemVersion.plist", "RestoreVersion.plist", "PlatformSupport.plist",
         "usr/standalone/bootcaches.plist", "BootabilityBundle/Restore/Firmware/Bootability.dmg.trustcache")
VARIANT = "macOS Customer"
TREES = ("BootabilityBundle/Restore/Bootability/", f"Firmware/Manifests/restore/{VARIANT}/")
UNUSED = ("OS", "Ap,SystemVolumeCanonicalMetadata", "RestoreRamDisk", "RestoreTrustCache")


class NotApples(Exception):
    """A file from Apple is missing or is not the one that was pinned."""


def needed(image, board):
    """The members of an open restore image the install reads for `board`."""
    manifest = plistlib.loads(image.read("BuildManifest.plist"))
    rows = [i for i in manifest["BuildIdentities"]
            if (i["Info"]["DeviceClass"], i["Info"]["RestoreBehavior"], i["Info"]["Variant"]) == (board, "Erase", VARIANT)]
    if len(rows) != 1:
        raise NotApples(f"{len(rows)} identities for {board}")
    names = set(FIXED)
    names.update(n for n in image.namelist() if n.startswith(TREES))
    names.update(v["Info"]["Path"] for k, v in rows[0]["Manifest"].items()
                 if k not in UNUSED and not k.startswith("Cryptex"))
    return sorted(names)


def keep(image, pins, out, tell=lambda done, total: None):
    """Write the pinned members of `image` to the zip `out`, each checked as
    it is read; `out` appears only when every one of them is right."""
    fresh, done, total = out + ".new", 0, sum(size for size, _ in pins.values())
    with zipfile.ZipFile(fresh, "w", zipfile.ZIP_STORED, allowZip64=True) as kept:
        for name, (size, sha256) in sorted(pins.items()):
            try:
                info = image.getinfo(name)
            except KeyError:
                raise NotApples(f"{name} is missing")
            if info.file_size != size:
                raise NotApples(f"{name} is {info.file_size} bytes, pinned {size}")
            copy = zipfile.ZipInfo(name, info.date_time)
            copy.external_attr, copy.file_size = info.external_attr, size
            digest = hashlib.sha256()
            with image.open(info) as source, kept.open(copy, "w", force_zip64=size > 1 << 30) as target:
                while block := source.read(CHUNK):
                    digest.update(block)
                    target.write(block)
                    done += len(block)
                    tell(done, total)
            if digest.hexdigest() != sha256:
                raise NotApples(f"{name} is not the pinned file")
    os.replace(fresh, out)


def check(path, pins):
    """Read a kept zip again, whole."""
    try:
        with zipfile.ZipFile(path) as kept:
            if sorted(kept.namelist()) != sorted(pins):
                raise NotApples("the kept files are not the pinned ones")
            for name, (size, sha256) in pins.items():
                with kept.open(name) as source:
                    if hashlib.file_digest(source, "sha256").hexdigest() != sha256:
                        raise NotApples(f"{name} is not the pinned file")
    except (OSError, zipfile.BadZipFile) as error:
        raise NotApples(str(error))


def pin(out, boards, version, url):
    import urlcache
    remote = urlcache.URLCache(url)
    image = zipfile.ZipFile(remote)
    want = {b: needed(image, b) for b in boards}
    files = {}
    for name in sorted(set().union(*want.values())):
        with image.open(name) as source:
            files[name] = [image.getinfo(name).file_size, hashlib.file_digest(source, "sha256").hexdigest()]
    with open(out, "w") as f:
        json.dump({"version": version, "url": url, "length": remote.size, "files": files,
                   "boards": want}, f, indent=1, sort_keys=True)
        f.write("\n")
    for board in boards:
        print(board, len(want[board]), "files", sum(files[n][0] for n in want[board]), "bytes")


if __name__ == "__main__" and sys.argv[1:2] == ["pin"]:
    pin(sys.argv[2], ["j274ap", "j293ap", "j313ap", "j456ap", "j457ap"], *sys.argv[3:5])
