# SPDX-License-Identifier: MIT
import hashlib, io, json, os, pathlib, plistlib, stat, sys, tempfile, unittest, zipfile
SRC = pathlib.Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC))
import lisa_apple
from lisa_apple import NotApples, check, keep, needed

def image(**changed):
    manifest = {"BuildIdentities": [
        {"Info": {"DeviceClass": b, "RestoreBehavior": how, "Variant": v},
         "Manifest": {"BaseSystem": {"Info": {"Path": "base.dmg"}}, "OS": {"Info": {"Path": "os.dmg"}}, "KernelCache": {"Info": {"Path": f"kernel.{b}"}},
                      "Cryptex1,AppOS": {"Info": {"Path": "cryptex.dmg"}}}}
        for b in ("j313ap", "j457ap") for how, v in (("Erase", "macOS Customer"), ("Update", "macOS Customer"), ("Erase", "Recovery Customer"))]}
    files = {n: n.encode() for n in lisa_apple.FIXED}
    files.update({"BuildManifest.plist": plistlib.dumps(manifest), "base.dmg": b"base", "os.dmg": b"os", "cryptex.dmg": b"c",
                  "kernel.j313ap": b"k313", "kernel.j457ap": b"k457", "BootabilityBundle/Restore/Bootability/a": b"tree"})
    files.update(changed); raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            if data is not None: z.writestr(name, data)
        link = zipfile.ZipInfo("BootabilityBundle/Restore/Bootability/link"); link.external_attr = (stat.S_IFLNK | 0o755) << 16; z.writestr(link, "a")
    return zipfile.ZipFile(raw)

def pins(z, names): return {n: [len(z.read(n)), hashlib.sha256(z.read(n)).hexdigest()] for n in names}

class Apple(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup); self.out = os.path.join(self.dir.name, "a.ipsw")

    def test_only_this_boards_files_are_needed(self):
        names = needed(image(), "j313ap")
        self.assertIn("kernel.j313ap", names); self.assertIn("base.dmg", names); self.assertIn("BootabilityBundle/Restore/Bootability/link", names)
        for other in ("kernel.j457ap", "os.dmg", "cryptex.dmg"): self.assertNotIn(other, names)
        with self.assertRaises(NotApples): needed(image(), "j999ap")

    def test_kept_files_are_read_back_whole(self):
        z = image(); want = pins(z, needed(z, "j313ap")); keep(z, want, self.out); check(self.out, want)
        with zipfile.ZipFile(self.out) as kept:
            self.assertTrue(stat.S_ISLNK(kept.getinfo("BootabilityBundle/Restore/Bootability/link").external_attr >> 16))
        raw = pathlib.Path(self.out).read_bytes(); at = raw.index(b"k313"); pathlib.Path(self.out).write_bytes(raw[:at] + b"X" + raw[at + 1:])
        with self.assertRaises(NotApples): check(self.out, want)

    def test_a_missing_or_other_file_leaves_nothing_kept(self):
        want = pins(image(), needed(image(), "j313ap"))
        for changed in ({"base.dmg": None}, {"base.dmg": b"basE"}, {"base.dmg": b"longer"}):
            with self.subTest(changed):
                with self.assertRaises(NotApples): keep(image(**changed), want, self.out)
                self.assertFalse(os.path.exists(self.out))
        with self.assertRaises(NotApples): check(self.out, want)

    def test_the_pins_are_of_the_image_the_installer_names(self):
        pinned = json.load(open(SRC / "lisa_apple.json"))
        self.assertIn(pinned["url"], (SRC / "main.py").read_text())
        self.assertEqual(set(pinned["boards"]), {"j274ap", "j293ap", "j313ap", "j456ap", "j457ap"})
        for board, names in pinned["boards"].items():
            self.assertLess(sum(pinned["files"][n][0] for n in names), 2 * 10 ** 9)
            self.assertLessEqual(set(lisa_apple.FIXED), set(names))

if __name__ == "__main__":
    unittest.main()
