# SPDX-License-Identifier: MIT
"""The startup volume is judged where it is used, not where the step began.
Upstream's installers need macOS, so each is a stand-in that says when it ran;
its menu, with the password and `bless`, is the real one."""
import contextlib, io, pathlib, subprocess, sys, types, unittest, unittest.mock
sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "src")]
import lisa_screen
from lisa_mac import RealMac
from lisa_record import Unexplained
from test_lisa_mac import FakeDiskUtil, PARTS, part

class Installer:
    """Upstream's stub installer, by the calls Lisa makes of it."""
    def __init__(self, test): self.test, self.part, self.osi = test, None, types.SimpleNamespace(sys_volume="disk7s2")
    def __getattr__(self, name): return lambda *a: self.test.ran(name, *a)
    def check_volume(self, part=None): self.part = part or self.part; self.test.ran("check_volume", self.part.container["APFSContainerUUID"])

class Startup(unittest.TestCase):
    STUB, EFI = dict(uuid="STUB", type="Apple_APFS", offset=420, size=25), dict(uuid="EFI", type="EFI", offset=450, size=5)

    def setUp(self):
        fakes = {n: types.ModuleType(n) for n in ("stub", "osinstall", "asahi_firmware", "asahi_firmware.core", "m1n1", "bugs")}
        fakes["asahi_firmware"].core = fakes["asahi_firmware.core"]; fakes["stub"].StubInstaller = lambda *a: Installer(self)
        patch = unittest.mock.patch.dict(sys.modules, fakes); patch.start(); self.addCleanup(patch.stop); [sys.modules.pop(n, None) for n in ("lisa_contents", "main")]
        import lisa_contents, main
        self.contents = lisa_contents.Contents(types.SimpleNamespace(boot_mode="macOS", login_user="me"), None, None, None, {"partitions": []}, "none", dict(version=main.IPSW_VERSIONS[-1].version, path="kept"), b"wrapped")
        self.contents.dutil = types.SimpleNamespace(mount=lambda name: "/efi")
        for name in ("verify", "verify_boot_object"):
            check = unittest.mock.patch.object(lisa_contents.lisa_stage, name)
            setattr(self, name, check.start())
            self.addCleanup(check.stop)
        self.log, self.swap, self.password, self.fails = [], None, "secret", 0
        for what, by in ((main.getpass, dict(getpass=self.typed)), (main.subprocess, dict(run=self.run_))):
            p = unittest.mock.patch.multiple(what, **by); p.start(); self.addCleanup(p.stop)
        quiet = contextlib.redirect_stdout(io.StringIO()); quiet.__enter__(); self.addCleanup(quiet.__exit__, None, None, None)
        d = FakeDiskUtil(list(PARTS)); self.mac = RealMac(d, "disk0", contents=self.contents); self.mac.mark = lambda uuid: "fat 1"
        self.d = d; self.hold("C"); self.seen = {"STUB": self.mac.inside("STUB"), "EFI": "fat 1"}

    def hold(self, container):
        self.d.parts[2] = part("disk0s5", "STUB", "Apple_APFS", 420, 25, dict(ContainerReference="disk7", APFSContainerUUID=container, PhysicalStores=[], VolumeGroups=[], Volumes=[]))

    def typed(self, prompt): self.ran("password"); return self.password

    def run_(self, args, **kw):
        self.ran(args[0])
        if self.fails: self.fails -= 1; raise subprocess.CalledProcessError(1, args)

    def ran(self, name, *a):
        self.log.append(name)
        if name == self.swap: self.hold("OTHER")
        if name == "install_files": raise InterruptedError  # far enough

    def test_another_container_after_the_last_look_is_not_written(self):
        with self.assertRaises(InterruptedError): self.mac.write([self.STUB, self.EFI], {}, self.seen)
        self.log, self.swap = [], "load_ipsw"
        with self.assertRaises(Unexplained): self.mac.write([self.STUB, self.EFI], {}, self.seen)
        self.assertNotIn("install_files", self.log)

    def test_the_password_is_asked_in_plain_words_and_a_wrong_one_again(self):
        said, asked = [], []
        class Seen(lisa_screen.Quiet):
            start = say = error = lambda self, text: said.append(text)
            def password(self, question): asked.append(question); return "secret"
        self.mac.screen, self.fails = Seen(), 1
        self.mac.choose_start([self.STUB, self.EFI], self.seen)
        self.assertEqual(asked, ["macOS password for me"] * 2); text = " ".join(said)
        self.assertIn("may have been mistyped", text); self.assertIn("what this Mac starts", text)
        for words in ("credentials", "bless", "boot volume", "new OS"): self.assertNotIn(words, text)

    def test_another_container_is_not_started(self):
        self.mac.choose_start([self.STUB, self.EFI], self.seen); self.assertEqual(self.log[-2:], ["bless", "prepare_for_step2"])
        self.log = []; self.mac.choose_start([self.STUB, self.EFI], self.seen); self.assertIn("bless", self.log)
        for swap in ("prepare_for_bless", "password"):
            self.hold("C"); self.log, self.swap, self.contents.credentials_validated = [], swap, False
            with self.assertRaises(Unexplained): self.mac.choose_start([self.STUB, self.EFI], self.seen)
            self.assertNotIn("bless", self.log)
        self.hold("C"); self.log, self.swap, self.password, self.fails = [], None, "secret ", 1
        self.contents.credentials_validated = False
        self.mac.choose_start([self.STUB, self.EFI], self.seen); self.assertEqual(self.log.count("bless"), 2)
        self.log, self.swap, self.fails = [], "bless", 1  # another container came while the first try failed
        with self.assertRaises(Unexplained): self.mac.choose_start([self.STUB, self.EFI], self.seen)
        self.assertEqual(self.log.count("bless"), 1)
        self.log, self.swap = [], None
        with self.assertRaises(Unexplained): self.mac.choose_start([self.STUB, self.EFI], self.seen)
        self.assertEqual(self.log, [])


    def test_upstreams_system_installer_takes_the_packages_sizes(self):
        # 2026-12-24, the first whole install on a disk image: upstream reads "1GB", the package says 1073741824.
        import importlib, lisa_contents
        sys.modules.pop("osinstall"); real = importlib.import_module("osinstall")
        made = [dict(name="EFI", type="EFI", size=1 << 30), dict(name="Root", type="Linux", size=25769803776, expand=True)]
        self.contents.template = {"default_os_name": "Lisa", "partitions": made}
        with unittest.mock.patch.object(lisa_contents, "osinstall", real):
            self.assertEqual(self.contents.system().min_size, 26843545600)
        self.assertEqual(self.contents.template["partitions"], made)

    def test_both_copies_and_the_reader_are_checked_after_the_password(self):
        from lisa_signed import NotSigned
        for check in (self.verify, self.verify_boot_object):
            with self.subTest(name=check):
                self.contents.credentials_validated = False
                self.log = []
                check.side_effect = [None, NotSigned('changed during password entry')]
                with self.assertRaises(NotSigned):
                    self.mac.choose_start([self.STUB, self.EFI], self.seen)
                self.assertIn("password", self.log)
                self.assertNotIn("bless", self.log)
                check.side_effect = None

if __name__ == "__main__":
    unittest.main()
