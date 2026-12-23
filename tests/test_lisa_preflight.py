# SPDX-License-Identifier: MIT
import pathlib, sys, unittest
from dataclasses import replace
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
from lisa_preflight import ENDING, GB, M1, Mac, Refused, Space, local, package, shrink

AIR = Mac(board="j313ap", chip=M1, macos=(26, 1), firmware_known=True, started="macOS", person="ana", owner=True,
          power="adapter", backup_age=3600, has_backup=False, partitions=3, healthy=True, filevault="on")
PACKAGE = {"name": "lisa-mac.zip", "length": 5, "sha256": "a" * 64, "installed": 20 * GB}

def provenance(*models, **kw):
    return {"macInstaller": dict({"package": PACKAGE, "models": list(models)}, **kw)}
def model(board, state="open", chip="t8103"): return {"board": board, "chip": chip, "state": state}

class Local(unittest.TestCase):
    def test_a_ready_mac_passes(self):
        for change in ({}, dict(power="none"), dict(filevault="off"), dict(backup_age=None, has_backup=True), dict(macos=(13, 5))):
            with self.subTest(change): self.assertIsNone(local(replace(AIR, **change)))

    def test_each_thing_in_the_way_is_said(self):
        for change, says in (
            (dict(board="j773gap", chip=0x8132), "not an M1 Mac"), (dict(chip=0x8112), "not an M1 Mac"),
            (dict(board="vma2macosap"), "not an M1 Mac"),
            (dict(macos=(13, 4, 1)), "13.5"), (dict(macos=(12, 7)), "13.5"), (dict(firmware_known=False), "macOS"),
            (dict(started="one true recoveryOS"), "Recovery"), (dict(started="Unknown"), "started"),
            (dict(person=None), "signed in"), (dict(owner=False), "administrator"),
            (dict(power="battery"), "power adapter"),
            (dict(backup_age=3 * 86400), "backup"), (dict(backup_age=None), "backup"), (dict(backup_age=-5), "backup"),
            (dict(partitions=125), "partitions"), (dict(healthy=False), "First Aid"),
            (dict(filevault="changing"), "FileVault"), (dict(filevault="unknown"), "FileVault")):
            with self.subTest(change):
                with self.assertRaises(Refused) as caught: local(replace(AIR, **change))
                self.assertIn(says, str(caught.exception)); self.assertTrue(str(caught.exception).endswith(ENDING))

    def test_the_first_thing_in_the_way_is_the_one_said(self):
        with self.assertRaises(Refused) as caught: local(replace(AIR, chip=0, healthy=False, power="battery"))
        self.assertIn("not an M1 Mac", str(caught.exception))

class Model(unittest.TestCase):
    def refused(self, *args, **kw):
        with self.assertRaises(Refused): package(*args, **kw)

    def test_an_open_model_gets_the_signed_package(self):
        self.assertEqual(package(provenance(model("j313ap"), model("j457ap")), "j313ap", M1), PACKAGE)

    def test_a_closed_model_is_refused_on_the_public_line(self):
        self.refused(provenance(model("j457ap")), "j313ap", M1)
        self.refused(provenance(model("j313ap", "test")), "j313ap", M1)
        self.refused(provenance(), "j313ap", M1); self.refused({}, "j313ap", M1)

    def test_a_test_release_is_for_the_one_board_it_names(self):
        self.assertEqual(package(provenance(model("j313ap", "test")), "j313ap", M1, test=True), PACKAGE)
        self.refused(provenance(model("j457ap", "test")), "j313ap", M1, test=True)
        self.refused(provenance(model("j313ap", "test"), model("j457ap", "test")), "j313ap", M1, test=True)
        self.refused(provenance(model("j313ap")), "j313ap", M1, test=True)

    def test_the_chip_must_agree(self):
        self.refused(provenance(model("j313ap", chip="t8112")), "j313ap", M1)
        self.refused(provenance(model("j313ap")), "j313ap", 0x8112)

    def test_a_name_is_only_a_name(self):
        for name in ("a?b", "a#b", "a%2fb", "a b", "a/b", ".a", "", "é.zip"):
            self.refused(provenance(model("j313ap"), package=dict(PACKAGE, name=name)), "j313ap", M1)

    def test_a_malformed_word_opens_nothing(self):
        for p in ([], {"macInstaller": []}, provenance("j313ap"), provenance(model("j313ap"), package=None),
                  provenance(model("j313ap"), package=dict(PACKAGE, sha256="x")), provenance(model("j313ap"), package=dict(PACKAGE, name="../x")),
                  provenance(model("j313ap"), package=dict(PACKAGE, length=True)), provenance(model("j313ap"), models="j313ap")):
            with self.subTest(p): self.refused(p, "j313ap", M1)

class Room(unittest.TestCase):
    MAC = Space(size=250 * GB, free=150 * GB, smallest=110 * GB)

    def test_macos_keeps_its_38_gb_beside_the_downloads(self):
        # 100 used + 38 kept + 6 downloaded = 144 at the least
        mib = 1 << 20
        self.assertEqual(shrink(self.MAC, 30 * GB, 6 * GB), 220 * GB // mib * mib)
        # All that can be given: macOS's part is rounded up, never down.
        self.assertEqual(shrink(self.MAC, 30 * GB, 6 * GB, wanted=106 * GB), -(-144 * GB // mib) * mib)
        for wanted in (106 * GB + 1048576, 29 * GB):
            with self.subTest(wanted), self.assertRaises(Refused): shrink(self.MAC, 30 * GB, 6 * GB, wanted=wanted)

    def test_a_snapshot_that_holds_the_space_is_said(self):
        held = replace(self.MAC, smallest=230 * GB)
        with self.assertRaises(Refused) as caught: shrink(held, 30 * GB, 6 * GB)
        self.assertIn("snapshot", str(caught.exception))

    def test_a_full_mac_is_told_how_much_to_free(self):
        with self.assertRaises(Refused) as caught: shrink(replace(self.MAC, free=60 * GB), 30 * GB, 6 * GB)
        self.assertIn("14 GB", str(caught.exception))

    def test_the_new_size_is_whole_mebibytes_and_never_takes_more(self):
        size = shrink(replace(self.MAC, size=250 * GB + 4096), 30 * GB, 6 * GB)
        self.assertEqual(size % (1 << 20), 0); self.assertLessEqual(size, 220 * GB + 4096)
        self.assertGreaterEqual(250 * GB + 4096 - size, 30 * GB)

if __name__ == "__main__":
    unittest.main()
