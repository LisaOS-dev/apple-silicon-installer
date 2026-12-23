# SPDX-License-Identifier: MIT
"""What macOS's own tools say, as they said it on macOS 27.2.1 on 2026-12-23,
and what they are asked for."""
import json, os, pathlib, subprocess, sys, tempfile, time, types, unittest, unittest.mock
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import lisa_mac
from lisa_mac import RealMac, backup_age, filevault, power
from lisa_preflight import Refused
from lisa_record import Unexplained

def part(name, uuid, type, offset, size, container=None, free=False):
    return types.SimpleNamespace(name=name, uuid=uuid, type=type, offset=offset, size=size, container=container, free=free)

class FakeDiskUtil:
    def __init__(self, parts): self.parts, self.asked, self.looks, self.told = parts, [], 0, []
    def get_info(self): raise AssertionError("every disk of the Mac was asked for")
    def get_list(self):
        self.looks += 1
        self.disk_parts = {"disk0": dict(Partitions=[dict(DeviceIdentifier=n) for n in ("disk0s1", "disk0s2", "disk0s5", "disk0s6", "disk0s3")]),
                           "disk3": dict(APFSPhysicalStores=[dict(DeviceIdentifier="disk0s2")]), "disk7": dict(APFSPhysicalStores=[dict(DeviceIdentifier="disk0s5")]),
                           "disk8": dict(Partitions=[dict(DeviceIdentifier="disk8s1")]), "disk9": dict(APFSPhysicalStores=[dict(DeviceIdentifier="disk8s1")])}
    def get_apfs_list(self, name): self.told.append(name)
    def get(self, *args): assert args == ("info", "-plist", "disk0"), args; return {"Size": 1000, "MediaName": "APPLE SSD"}
    def get_partitions(self, disk): return list(self.parts)
    def action(self, *args, **kw): self.asked.append(args)
    def resizeContainer(self, name, size): self.asked.append(("resize", name, size))
    def mount(self, name): return self.mounted

PARTS = [part("disk0s1", "ISC", "Apple_APFS_ISC", 1, 10), part("disk0s2", "MAC", "Apple_APFS", 20, 400, {"ContainerReference": "disk3"}),
         part("disk0s5", "STUB", "Apple_APFS", 420, 25, {"ContainerReference": "disk7"}), part("disk0s2", None, None, 445, 5, free=True),
         part("disk0s6", "EFI", "EFI", 450, 5), part("disk0s3", "REC", "Apple_APFS_Recovery", 900, 5)]

class Said(unittest.TestCase):
    def test_power(self):
        self.assertEqual(power("Now drawing from 'AC Power'\n"), "none")
        self.assertEqual(power("Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t80%; charging; 1:02 remaining present: true\n"), "adapter")
        self.assertEqual(power("Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t80%; discharging\n"), "battery")

    def test_filevault(self):
        self.assertEqual(filevault("FileVault is On.\n"), "on"); self.assertEqual(filevault("FileVault is Off.\n"), "off")
        self.assertEqual(filevault("FileVault is On.\nEncryption in progress: Percent completed = 12.3\n"), "changing")
        self.assertEqual(filevault("FileVault is Off.\nDecryption in progress: Percent completed = 3\n"), "changing")
        self.assertEqual(filevault("fdesetup: could not"), "unknown")

    def test_backup(self):
        now = time.mktime((2026, 12, 23, 23, 0, 0, 0, 0, -1))
        self.assertEqual(backup_age("/Volumes/.timemachine/X/2026-12-23-220000.backup/2026-12-23-220000.backup\n", now), 3600)
        self.assertEqual(backup_age("/Volumes/TM/Backups.backupdb/Mac/2026-12-23-210000\n", now), 7200)
        self.assertIsNone(backup_age("Failed to mount backup destination, error: Error Domain=com.apple.backupd.ErrorDomain Code=17\n", now))
        self.assertIsNone(backup_age("", now))

class Acts(unittest.TestCase):
    def setUp(self): self.d = FakeDiskUtil(list(PARTS)); self.mac = RealMac(self.d, "disk0")

    def test_the_table_is_the_disk_without_its_gaps(self):
        self.assertEqual([r["uuid"] for r in self.mac.table()], ["ISC", "MAC", "STUB", "EFI", "REC"])
        self.assertEqual(self.mac.disk(), {"uuid": "ISC", "size": 1000, "model": "APPLE SSD"})

    def test_only_this_disk_and_its_containers_are_asked_for(self):
        self.mac.table(); self.assertEqual(self.d.told, ["disk3", "disk7"])

    def test_one_check_judges_one_look_and_an_act_ends_it(self):
        self.mac.table(); self.mac.name_of("EFI"); self.mac.name_of("STUB"); self.assertEqual(self.d.looks, 1)
        self.mac.part("EFI"); self.assertEqual(self.d.looks, 2)
        self.mac.shrink("MAC", 300); self.assertEqual(self.d.looks, 3); self.mac.name_of("EFI"); self.assertEqual(self.d.looks, 4)
        def refused(*a): raise RuntimeError
        self.d.resizeContainer = refused
        with self.assertRaises(RuntimeError): self.mac.shrink("MAC", 200)
        self.mac.name_of("EFI"); self.assertEqual(self.d.looks, 6)

    def test_an_emptied_partition_is_given_a_moment_to_go(self):
        # deleteContainer can end while the emptied partition still shows (probe 7), or for good (rehearsal 10).
        stub = next(p for p in PARTS if p.uuid == "STUB"); rest = [p for p in PARTS if p is not stub]
        self.mac.identity = lambda row: "it"
        for looks in (2, 10 ** 6):
            self.d.parts, left, slept = list(PARTS), [looks], []
            def answer(disk):
                if self.d.parts is not rest: return list(self.d.parts)
                left[0] -= 1
                return rest + ([part("disk0s5", "NEW", "Apple_KFS", stub.offset, 455)] if left[0] >= 0 else [])
            self.d.get_partitions = answer
            self.d.action = lambda *a, **kw: setattr(self.d, "parts", rest)
            with unittest.mock.patch.object(lisa_mac.time, "sleep", slept.append):
                self.mac.remove(dict(uuid="STUB", type=stub.type, offset=stub.offset, size=stub.size), "it")
            self.assertTrue(slept and sum(slept) <= 15)
            self.assertEqual("NEW" in [r["uuid"] for r in self.mac.table()], looks > 2)

    def test_a_disk_macos_leaves_out_for_a_moment_is_looked_for_again(self):
        # Measured on macOS 27.2.1 (probe 9): 4 of 1071 lists had no word of a disk that was there.
        whole, info, lost = self.d.get_list, self.d.get, []
        def left_out():
            whole()
            if lost: lost.pop(); self.d.disk_parts.clear()
        def failing(*a):
            if lost: lost.pop(); raise subprocess.CalledProcessError(1, a)
            return info(*a)
        self.d.get_list, self.d.get = left_out, failing; waited = []
        with unittest.mock.patch.object(lisa_mac.time, "sleep", waited.append):
            expected = self.mac.table(); lost[:] = [1, 1]; self.assertEqual(self.mac.table(), expected); self.assertEqual(len(waited), 2)
            self.d.get_list = whole; self.mac.table(); lost[:] = [1]; self.assertEqual(self.mac.disk()["size"], 1000)
            self.d.get_list, lost[:] = left_out, [1] * 99
            with self.assertRaises(Unexplained): self.mac.table()
            self.assertLess(len(waited), 40); self.assertEqual(self.d.asked, [])

    def test_partitions_are_asked_for_in_the_one_spelling_that_makes_one(self):
        self.mac.create("STUB", dict(name="Boot", type="Linux Filesystem", size=9)); self.mac.create("MAC", dict(name="Lisa", type="Apple_APFS", size=8, label="Lisa 12345678"))
        self.assertEqual(self.d.asked, [("addPartition", "disk0s5", "%Linux%", "%noformat%", "9"), ("addPartition", "disk0s2", "apfs", "Lisa 12345678", "8")])
        with self.assertRaises(KeyError): self.mac.create("MAC", dict(name="x", type="Apple_HFS", size=1))

    def test_a_container_is_deleted_as_one_and_the_rest_as_partitions(self):
        self.container(); self.mac.mark = lambda uuid: "fat 1"
        self.mac.remove(self.STUB, self.mac.inside("STUB")); self.mac.remove(self.EFI, "fat 1")
        self.assertEqual(self.d.asked, [("apfs", "deleteContainer", "disk7"), ("eraseVolume", "free", "free", "disk0s6")])

    STUB, EFI = dict(uuid="STUB", type="Apple_APFS", offset=420, size=25), dict(uuid="EFI", type="EFI", offset=450, size=5)

    def test_what_was_judged_is_what_is_removed(self):
        self.container(); self.mac.mark = lambda uuid: "fat 1"; seen = self.mac.inside("STUB")
        for change in (dict(APFSContainerUUID="X"), dict(PhysicalStores=[{"DiskUUID": "X"}]), dict(VolumeGroups=[]), dict(Volumes=[])):
            self.d.parts[2].container = {**self.kept, **change}
            with self.assertRaises(Unexplained): self.mac.remove(self.STUB, seen)
        self.d.parts[2].container = None
        with self.assertRaises(Unexplained): self.mac.remove(self.STUB, seen)
        with self.assertRaises(Unexplained): self.mac.remove(self.EFI, "fat 2")
        self.assertEqual(self.d.asked, [])
        self.mac.remove(self.STUB, None); self.assertEqual(self.d.asked, [("eraseVolume", "free", "free", "disk0s5")])

    def test_what_was_judged_is_what_is_written(self):
        self.container(); marks = {"EFI": "a"}; self.mac.mark = marks.get; done = []
        self.mac.contents = types.SimpleNamespace(write=lambda *a: done.append(a)); seen = {"STUB": self.mac.inside("STUB"), "EFI": "a"}
        self.mac.write([self.STUB, self.EFI], {}, seen); self.assertEqual(len(done), 1)
        marks["EFI"] = "b"
        with self.assertRaises(Unexplained): self.mac.write([self.STUB, self.EFI], {}, seen)
        self.assertEqual(len(done), 1)

    def test_what_was_judged_is_what_gets_its_volumes(self):
        for name in ("changeVolumeRole", "addVolume", "rename"): setattr(self.d, name, lambda *a, _n=name, **kw: self.d.asked.append((_n, *a, kw)))
        self.container(); seen = self.mac.inside("STUB")
        acts = (lambda: self.mac.data_volume(self.STUB, seen, "V2"), lambda: self.mac.add_volume(self.STUB, seen, "Preboot 1", "B", None),
                lambda: self.mac.add_volume(self.STUB, seen, "Lisa 1", "S", "V2"), lambda: self.mac.name_volumes(self.STUB, seen, {"V2": "Lisa"}))
        for act in acts: act()
        self.assertEqual(self.d.asked, [("changeVolumeRole", "disk7s2", "D", {}), ("addVolume", "disk7", "Preboot 1", dict(role="B")),
                                        ("addVolume", "disk7", "Lisa 1", dict(role="S", groupWith="disk7s2")), ("rename", "disk7s2", "Lisa", {})])
        other = [{"APFSVolumeUUID": "X", "Name": "Photos", "DeviceIdentifier": "disk10s1"}]
        for change in (dict(APFSContainerUUID="X"), dict(APFSContainerUUID="X", ContainerReference="disk10", VolumeGroups=[], Volumes=other), dict(VolumeGroups=[]), dict(Volumes=self.kept["Volumes"] + other)):
            self.d.parts[2].container = {**self.kept, **change}; self.d.asked = []
            for act in acts:
                with self.assertRaises(Unexplained): act()
            self.assertEqual(self.d.asked, [])

    def test_what_a_container_is(self):
        self.container()
        self.assertEqual(self.mac.inside("STUB"), dict(container="C", stores=["STUB"], groups=[["G", ["V2"]]], volumes=[["V1", "Preboot"], ["V2", "Lisa"]]))
        self.d.parts[2].container = None; self.assertIsNone(self.mac.inside("STUB"))

    def container(self):
        self.d.parts[2] = part("disk0s5", "STUB", "Apple_APFS", 420, 25, {"ContainerReference": "disk7"}); self.kept = self.d.parts[2].container
        self.kept.update(APFSContainerUUID="C", PhysicalStores=[{"DiskUUID": "STUB"}], VolumeGroups=[{"APFSVolumeGroupUUID": "G", "Volumes": [{"DeviceIdentifier": "disk7s2"}]}],
                                         Volumes=[{"APFSVolumeUUID": "V2", "Name": "Lisa", "DeviceIdentifier": "disk7s2"}, {"APFSVolumeUUID": "V1", "Name": "Preboot", "DeviceIdentifier": "disk7s1"}])

    def test_a_partition_that_changed_right_before_is_not_removed(self):
        for row in (dict(uuid="EFI", type="EFI", offset=450, size=6), dict(uuid="GONE", type="EFI", offset=1, size=1)):
            with self.assertRaises(Unexplained): self.mac.remove(row, "a")
        self.assertEqual(self.d.asked, [])

    def test_a_name_that_moved_is_found_again(self):
        self.d.parts[4] = part("disk0s9", "EFI", "EFI", 450, 5)
        self.mac.mark = lambda uuid: "a"; self.mac.remove(self.EFI, "a"); self.assertEqual(self.d.asked[-1][-1], "disk0s9")

    def test_the_efi_copy_says_what_it_can(self):
        efi = [dict(uuid="EFI", type="EFI", offset=450, size=5)]
        with tempfile.TemporaryDirectory() as mount:
            self.d.mounted = mount; self.assertIsNone(self.mac.efi_copy(efi)); self.assertIsNone(self.mac.efi_copy([]))
            os.mkdir(os.path.join(mount, "lisa")); path = os.path.join(mount, "lisa", "install.json")
            for text, says in (('{"install": "I"}', {"install": "I"}), ("{", None), ("[]", {})):
                with open(path, "w") as f: f.write(text)
                self.assertEqual(self.mac.efi_copy(efi), says)

class Marks(unittest.TestCase):
    def head(self, *puts):
        b = bytearray(1 << 17)
        for at, what in puts: b[at:at + len(what)] = what
        return bytes(b)
    def test_each_filesystem_is_known_by_its_own_number(self):
        from lisa_mac import mark
        u = bytes(range(16)); told = "00010203-0405-0607-0809-0a0b0c0d0e0f"
        self.assertEqual(mark(self.head((1080, b"\x53\xef"), (1128, u))), "ext4 " + told)
        self.assertEqual(mark(self.head((65536 + 64, b"_BHRfS_M"), (65536 + 32, u))), "btrfs " + told)
        self.assertEqual(mark(self.head((510, b"\x55\xaa"), (82, b"FAT32   "), (67, b"\x78\x56\x34\x12"))), "fat 12345678")
        self.assertEqual(mark(self.head()), "empty")
        one, two = mark(self.head((9, b"a"))), mark(self.head((9, b"b"))); self.assertTrue(one.startswith("other ")); self.assertNotEqual(one, two)

class LazyFacts(unittest.TestCase):
    def test_nothing_slow_or_asked_before_the_first_refusal(self):
        from lisa_preflight import local
        asked = []
        info = types.SimpleNamespace(device_class="j773gap", chip_id=0x8132, macos_ver="27.2.1", boot_mode="macOS", login_user="ana")
        facts = lisa_mac.Facts(info, ["ana"], None, "MAC", True, lambda: asked.append(1))
        with self.assertRaises(Refused): local(facts)
        self.assertEqual(asked, [])

if __name__ == "__main__":
    unittest.main()
