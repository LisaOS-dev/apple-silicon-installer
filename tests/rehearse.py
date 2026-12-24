#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The install and the undo by macOS's own diskutil, on a disk image this
script makes, never on a Mac's disk (docs /system/install, M1 Macs, The proof).

    python3 tests/rehearse.py <empty folder> [<part>/<of>]

It ends the program before and after every act and in the middle of the long
ones, starts it again to finish or to undo, and compares the partition table.
The startup volumes are made as an install makes them and stay empty; each
other partition gets only what tells its filesystem from another. The stops can be shared
between runs, 1/3, 2/3 and 3/3, each on an image of its own.
"""
import json, os, pathlib, signal, subprocess, sys, threading, uuid, zipfile
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import diskutil
from lisa_flow import Flow
from lisa_mac import RealMac
from lisa_record import Record

MIB = 1 << 20
PARTS = [dict(name="Lisa", type="Apple_APFS", size=2384 * MIB), dict(name="EFI", type="EFI", size=500 * MIB),
         dict(name="Boot", type="Linux Filesystem", size=1024 * MIB), dict(name="Root", type="Linux Filesystem", size=9000 * MIB)]


def image_disk(image):
    """The disk of exactly this image, or nothing at all."""
    said = subprocess.run(["hdiutil", "attach", "-nomount", image], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout.decode()
    name = said.split()[0].removeprefix("/dev/")
    info = diskutil.DiskUtil().get("info", "-plist", name)
    if info["VirtualOrPhysical"] != "Virtual" or info["Internal"] or info["MediaName"] != "Disk Image":
        raise SystemExit(f"{name} is not a disk image")
    return name


class Rehearsal(RealMac):
    cut, acts, during = None, 0, False

    def _act(self, act):
        if self.acts == self.cut and not self.during: os._exit(9)
        self.acts += 1
        if self.acts - 1 == self.cut: threading.Timer(1.0, lambda: os.kill(0, signal.SIGKILL)).start()
        act()
        if self.acts == self.cut and not self.during: os._exit(9)
        self.acts += 1

    def shrink(self, *a): self._act(lambda: RealMac.shrink(self, *a))
    def grow(self, *a): self._act(lambda: RealMac.shrink(self, *a))
    def create(self, *a): self._act(lambda: RealMac.create(self, *a))
    def remove(self, *a): self._act(lambda: RealMac.remove(self, *a))
    def data_volume(self, *a): self._act(lambda: RealMac.data_volume(self, *a))
    def add_volume(self, *a): self._act(lambda: RealMac.add_volume(self, *a))
    def name_volumes(self, *a): self._act(lambda: RealMac.name_volumes(self, *a))
    def write(self, created, record, seen): self._act(lambda: self._fill(created, record, seen))
    def _fill(self, created, record, seen):
        """What tells each filesystem from another, as an install writes it."""
        c = self.contents
        with zipfile.ZipFile(c.package) as kept:
            for part, row in zip(c.template["partitions"], created[1:]):
                info = self.judged(row, seen[row["uuid"]])
                if part.get("format"):
                    c._fat(part, info, c.volume_id(part, record["install"]))
                else:
                    with open(f"/dev/r{info.name}", "r+b", buffering=0) as f:
                        f.write(kept.read(part["image"]))
    def choose_start(self, created, seen): self._act(lambda: None)
    def macos_is_startup(self): return True
    def check_room(self, uuid, size): assert self.space(uuid).smallest <= size


def contents(folder):
    """The installer's own reader of a package, on one with two small images."""
    from lisa_contents import Contents
    path = os.path.join(folder, "package.zip")
    if not os.path.exists(path):
        boot, root = bytearray(1 << 20), bytearray(1 << 20)
        boot[1080:1082], boot[1128:1144] = b"\x53\xef", uuid.uuid4().bytes
        root[65600:65608], root[65568:65584] = b"_BHRfS_M", uuid.uuid4().bytes
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("boot.img", bytes(boot))
            z.writestr("root.img", bytes(root))
    template = {"partitions": [dict(name="EFI", type="EFI", format="fat"), dict(name="Boot", image="boot.img"), dict(name="Root", image="root.img")]}
    made = Contents.__new__(Contents)
    made.template, made.package = template, path
    return made


def child(name, folder, what, cut, during):
    mac = Rehearsal(diskutil.DiskUtil(), name, contents=contents(folder))
    mac.cut, mac.during = (None if cut == "-" else int(cut)), during == "during"
    flow = Flow(mac, Record(os.path.join(folder, "record"), owner=os.getuid()))
    if what == "install":
        now = mac.table()
        macos = max((r for r in now if r["type"] == "Apple_APFS"), key=lambda r: r["size"])
        size = (macos["size"] - sum(p["size"] for p in PARTS) - 5 * MIB) // MIB * MIB
        flow.install(str(uuid.uuid4()), dict(container=macos["uuid"], size=size, parts=PARTS, seen=now))
    else:
        getattr(flow, what)(flow.going())
    print("ACTS", mac.acts)


def start(name, folder, what, cut="-", during="-"):
    p = subprocess.run([sys.executable, __file__, "--child", name, folder, what, str(cut), during],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    return p.returncode, p.stdout.decode()


def by_hand(name, folder, before):
    """In the instant between macOS making a partition, or leaving an emptied
    one, and the record of it nothing proves the maker, and the program leaves
    it. This script knows its own disk image: it takes out the one partition
    that neither it nor the record knows."""
    path = os.path.join(folder, "record", "install.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        value = json.load(f)
    if not (value["steps"] and value["steps"][-1][0].startswith(("create:", "undo:")) and value["steps"][-1][1] == "started"):
        return None
    known = {r["uuid"] for r in before + value["created"]}
    mac = RealMac(diskutil.DiskUtil(), name)
    new = [r for r in mac.table() if r["uuid"] not in known]
    if len(new) != 1:
        return None
    subprocess.run(["diskutil", "eraseVolume", "free", "free", mac.name_of(new[0]["uuid"])], check=True, stdout=subprocess.DEVNULL)
    return new[0]["type"]


def again(name, folder, what, before):
    code, said = start(name, folder, what)
    if code and "whose this one is" in said and (removed := by_hand(name, folder, before)):
        code, said = start(name, folder, what)
        print("  left alone by the program, taken out by this script:", removed, flush=True)
    return code, said


def main(folder, share="1/1"):
    if os.listdir(folder): raise SystemExit("give an empty folder")
    image = os.path.join(folder, "rehearsal.sparseimage")
    subprocess.run(["hdiutil", "create", "-size", "80g", "-type", "SPARSE", "-layout", "NONE", "-o", image], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    name = image_disk(image)
    try:
        subprocess.run(["diskutil", "partitionDisk", name, "2", "GPT", "APFS", "RehearsalMac", "70g", "APFS", "RehearsalRecovery", "0"], check=True, stdout=subprocess.DEVNULL)
        mac = RealMac(diskutil.DiskUtil(), name)
        before, wrong = mac.table(), 0
        print("BEFORE", json.dumps(before), flush=True)
        shape = None

        def expect(label, ok, said):
            nonlocal wrong
            wrong += not ok
            print("PASS" if ok else "FAIL", label, "" if ok else said + json.dumps(mac.table()), flush=True)

        def installed():
            return [(r["type"], r["size"]) for r in mac.table()]

        code, said = start(name, folder, "install")
        shape, acts = installed(), int(said.split("ACTS ")[1]) if code == 0 else 0
        expect(f"install, {acts} points", code == 0 and [s for s in shape if s in [(p["type"], p["size"]) for p in PARTS]] == [(p["type"], p["size"]) for p in PARTS], said)
        code, said = start(name, folder, "undo")
        expect("undo", code == 0 and mac.table() == before, said)
        if wrong: return wrong
        points = [(c, "-") for c in range(acts)] + [(c, "during") for c in range(0, 2 * acts, 2) if c < acts]
        mine, of = map(int, share.split("/"))
        for i, (cut, during) in enumerate(points):
            if i % of != mine - 1:
                continue
            code, _ = start(name, folder, "install", cut, during)
            if i % 2:
                ended, said = again(name, folder, "resume", before)
                expect(f"stopped {during} at {cut} ({code}), finished", ended == 0 and installed() == shape, said)
            code, said = start(name, folder, "undo", (i * 3) % 10, "during" if i % 3 == 0 else "-")
            if "whose this one is" in said: by_hand(name, folder, before)
            ended, said = again(name, folder, "undo", before) if os.path.exists(os.path.join(folder, "record", "install.json")) else (code, "")
            expect(f"stopped {during} at {cut}, undone after a stopped undo ({code})", ended == 0 and mac.table() == before, said)
            if wrong: return wrong
        return wrong
    finally:
        subprocess.run(["hdiutil", "detach", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(*sys.argv[2:])
    else:
        bad = main(os.path.abspath(sys.argv[1]), *sys.argv[2:3])
        print("REHEARSAL-FAIL" if bad else "REHEARSAL-PASS", *sys.argv[2:3])
        sys.exit(bool(bad))
