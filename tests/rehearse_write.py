#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One whole install on a disk image this script makes: the real package, the
real files from Apple for one named model, the installer's own writers.

    python3 tests/rehearse_write.py <empty folder> <package.zip> <folder for Apple's files> [board]

Not done here, and only on a Mac: `bless`, which names the startup disk of the
machine it runs on. No account of this Mac is copied: the owner is invented.
A disk image owned by a person cannot set root's lock (schg), so uchg stands
for it. Then every byte written is compared with the package, and the undo runs.

A folder where an earlier run stopped is gone on with, as the line run again
does: the install is resumed, read and undone. With `undo` as a fifth word it
is only undone.
"""
import hashlib, json, os, pathlib, plistlib, signal, subprocess, sys, types, uuid, zipfile
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import diskutil, lisa_apple, lisa_contents, lisa_main, lisa_stage, osenum, stub, system, urlcache
from lisa_flow import Flow
from lisa_mac import RealMac
from lisa_record import Record
from lisa_signed import read_json
from rehearse import image_disk

GB, MIB = 1000 ** 3, 1 << 20

class NoBless(RealMac):
    def macos_is_startup(self): return True

def main(folder, package, apple, board="j313ap", only=None):
    stopped = os.path.exists(os.path.join(folder, "record/install.json"))
    if (os.listdir(folder) and not stopped) or only not in (None, "undo") or (only and not stopped):
        raise SystemExit("give an empty folder, or one where a run stopped; `undo` needs a stopped one")
    with open("lisa_apple.json") as f: pins = json.load(f)
    want = {n: pins["files"][n] for n in pins["boards"][board]}
    kept = os.path.join(apple, board + ".ipsw")
    if not os.path.exists(kept):
        lisa_apple.keep(zipfile.ZipFile(urlcache.URLCache(pins["url"])), want, kept)
    lisa_apple.check(kept, want)
    print("PASS Apple's files, fetched and checked", flush=True)
    with zipfile.ZipFile(package) as z:
        template = read_json(z.read("installer_data.json"))
        stage = lisa_stage.preflight(template, z)
    given = sum(p["size"] for p in template["partitions"]) + lisa_main.STUB + 10 * GB

    lock = stub.StubInstaller.chflags
    stub.StubInstaller.chflags = lambda self, flags, path: lock(self, flags.replace("schg", "uchg"), path)
    stub.fsctl_set_bootable = lambda path, val: print("NOT DONE HERE the bootable mark, which is root's", path, flush=True)
    lisa_contents.Contents.bless = lambda self: print("NOT DONE HERE bless", flush=True)
    owner = types.SimpleNamespace(preboot=os.path.join(folder, "owner"), vgid=os.listdir(os.path.join(folder, "owner"))[0] if stopped else str(uuid.uuid4()).upper())
    db = os.path.join(owner.preboot, owner.vgid, "var/db")
    os.makedirs(db, exist_ok=True)
    with open(os.path.join(db, "AdminUserRecoveryInfo.plist"), "wb") as f:
        plistlib.dump({"rehearsal": {"GeneratedUID": str(uuid.uuid4()).upper(), "RealName": "Rehearsal"}}, f)

    image = os.path.join(folder, "write.sparseimage")
    if not stopped:
        subprocess.run(["hdiutil", "create", "-size", "150g", "-type", "SPARSE", "-layout", "NONE", "-o", image], check=True, stdout=subprocess.DEVNULL)
    name = image_disk(image)
    try:
        if not stopped:
            subprocess.run(["diskutil", "partitionDisk", name, "2", "GPT", "APFS", "RehearsalMac", "120g", "APFS", "RehearsalRecovery", "0"], check=True, stdout=subprocess.DEVNULL)
        sysinfo, dutil = system.SystemInfo(), diskutil.DiskUtil()
        with zipfile.ZipFile(kept) as z:
            ids, = {(i["ApBoardID"], i["ApChipID"]) for i in plistlib.loads(z.read("BuildManifest.plist"))["BuildIdentities"] if i["Info"]["DeviceClass"] == board}
        sysinfo.device_class, (sysinfo.board_id, sysinfo.chip_id) = board, (int(n, 16) for n in ids)
        dutil.get_info()
        contents = lisa_contents.Contents(sysinfo, dutil, osenum.OSEnum(sysinfo, dutil, name), owner, template, package,
                                          {"version": pins["version"], "path": kept}, stage)
        mac = NoBless(dutil, name, contents=contents, kept=(lambda: lisa_apple.check(kept, want), lisa_stage.reader))
        record = Record(os.path.join(folder, "record"), owner=os.getuid())
        flow = Flow(mac, record, lambda text: print("SAYS", text, flush=True))
        if stopped:
            before = record.load()["before"]
            going = flow.going()
            print("STOPPED at", record.stopped_at(), "with", len(going), "partitions", flush=True)
            if not only: flow.resume(going)
        else:
            before = mac.table()
            macos = max((r for r in before if r["type"] == "Apple_APFS"), key=lambda r: r["size"])
            size = (macos["size"] - given) // MIB * MIB
            plan = dict(container=macos["uuid"], size=size, parts=lisa_main.parts(template, macos["size"] - size), seen=before)
            flow.install(str(uuid.uuid4()), plan)
        if not only:
            created, _ = flow.whole()
            print("PASS installed", json.dumps(mac.table()), flush=True)
            read(mac, contents, template, package, created)
        flow.undo(flow.going())
        if mac.table() != before: raise SystemExit("FAIL the undo left another table")
        print("PASS undone, the table is the one before", flush=True)
    finally:
        subprocess.run(["hdiutil", "detach", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def read(mac, contents, template, package, created):
    """What is on the partitions, against the package's own bytes."""
    with zipfile.ZipFile(package) as z:
        for part, row in zip(template["partitions"], created[1:]):
            device = mac.name_of(row["uuid"])
            if "image" in part:
                with z.open(part["image"]) as want, open(f"/dev/r{device}", "rb", buffering=0) as have:
                    while block := want.read(4 * MIB):
                        if have.read(len(block)) != block: raise SystemExit(f"FAIL {part['name']} is not the package's")
            else:
                esp = pathlib.Path(contents.dutil.mount(device))
                for info in z.infolist():
                    if info.filename.startswith("esp/") and not info.is_dir() and info.filename != "esp/" + lisa_stage.PRIMARY:
                        if (esp / info.filename[4:]).read_bytes() != z.read(info): raise SystemExit(f"FAIL {info.filename}")
                lisa_stage.verify(esp, contents.stage)
                for path in sorted(p for p in esp.rglob("*") if p.is_file()):
                    print(f"ESP {path.stat().st_size:>10} {hashlib.sha256(path.read_bytes()).hexdigest()[:12]} {path.relative_to(esp)}")
            print("PASS", part["name"], "is the package's", flush=True)
    ins = contents.ins
    for label, root in (("System", ins.osi.system), ("Preboot", ins.osi.preboot), ("Recovery", ins.osi.recovery)):
        files = [p for p in pathlib.Path(root).rglob("*") if p.is_file() and not p.is_symlink()]
        print("STARTUP", label, len(files), "files", sum(p.stat().st_size for p in files), "bytes", flush=True)

if __name__ == "__main__":
    signal.signal(signal.SIGHUP, lisa_main.closed)  # as the program has it: the window can be closed
    main(*map(os.path.abspath, sys.argv[1:4]), *sys.argv[4:6])
    print("WRITE-REHEARSAL-PASS")
