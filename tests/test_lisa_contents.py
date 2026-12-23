# SPDX-License-Identifier: MIT
"""The startup volume is judged where it is used, not where the step began.
Upstream's own modules need macOS, so each is a stand-in that says when it ran."""
import pathlib, sys, types, unittest, unittest.mock
sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "src")]
from lisa_mac import RealMac
from lisa_record import Unexplained
from test_lisa_mac import FakeDiskUtil, PARTS, part

class Installer:
    """Upstream's stub installer, by the calls Lisa makes of it."""
    def __init__(self, test): self.test, self.part = test, None
    def __getattr__(self, name): return lambda *a: self.test.ran(name, *a)
    def check_volume(self, part=None): self.part = part or self.part; self.test.ran("check_volume", self.part.container["APFSContainerUUID"])

class Menu:
    """Upstream's bless asks for the password in its own loop."""
    def get_admin_credentials(self): self.test.ran("password")
    def bless(self): self.get_admin_credentials(); self.test.ran("bless")

class Startup(unittest.TestCase):
    STUB, EFI = dict(uuid="STUB", type="Apple_APFS", offset=420, size=25), dict(uuid="EFI", type="EFI", offset=450, size=5)

    def setUp(self):
        fakes = dict(main=types.SimpleNamespace(InstallerMain=Menu, IPSW_VERSIONS=[types.SimpleNamespace(version="1")]), osinstall=types.ModuleType("osinstall"),
                     stub=types.SimpleNamespace(StubInstaller=lambda *a: Installer(self)), asahi_firmware=types.ModuleType("asahi_firmware"))
        fakes["asahi_firmware.core"] = fakes["asahi_firmware"].core = types.ModuleType("asahi_firmware.core")
        patch = unittest.mock.patch.dict(sys.modules, fakes); patch.start(); self.addCleanup(patch.stop); sys.modules.pop("lisa_contents", None)
        import lisa_contents
        self.contents = lisa_contents.Contents(None, None, None, None, {"partitions": []}, "none", dict(version="1", path="kept"))
        self.contents.test = self; self.log, self.swap = [], None
        d = FakeDiskUtil(list(PARTS)); self.mac = RealMac(d, "disk0", contents=self.contents); self.mac.mark = lambda uuid: "fat 1"
        self.d = d; self.hold("C"); self.seen = {"STUB": self.mac.inside("STUB"), "EFI": "fat 1"}

    def hold(self, container):
        self.d.parts[2] = part("disk0s5", "STUB", "Apple_APFS", 420, 25, dict(ContainerReference="disk7", APFSContainerUUID=container, PhysicalStores=[], VolumeGroups=[], Volumes=[]))

    def ran(self, name, *a):
        self.log.append(name)
        if name == self.swap: self.hold("OTHER")
        if name == "install_files": raise InterruptedError  # far enough

    def test_another_container_after_the_last_look_is_not_written(self):
        with self.assertRaises(InterruptedError): self.mac.write([self.STUB, self.EFI], {}, self.seen)
        self.log, self.swap = [], "load_ipsw"
        with self.assertRaises(Unexplained): self.mac.write([self.STUB, self.EFI], {}, self.seen)
        self.assertNotIn("install_files", self.log)

    def test_another_container_is_not_started(self):
        self.mac.choose_start([self.STUB, self.EFI], self.seen); self.assertEqual(self.log[-2:], ["bless", "prepare_for_step2"])
        self.log = []; self.mac.choose_start([self.STUB, self.EFI], self.seen); self.assertIn("bless", self.log)
        for swap in ("prepare_for_bless", "password"):
            self.hold("C"); self.log, self.swap = [], swap
            with self.assertRaises(Unexplained): self.mac.choose_start([self.STUB, self.EFI], self.seen)
            self.assertNotIn("bless", self.log)
        self.log, self.swap = [], None
        with self.assertRaises(Unexplained): self.mac.choose_start([self.STUB, self.EFI], self.seen)
        self.assertEqual(self.log, [])

if __name__ == "__main__":
    unittest.main()
