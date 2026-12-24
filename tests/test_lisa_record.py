# SPDX-License-Identifier: MIT
"""The installer changes only what it made, and undoes only what its own
record on macOS says it made (docs /system/install, M1 Macs)."""
import copy, json, os, pathlib, sys, tempfile, types, unittest
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
import lisa_record
from lisa_record import Record, Unexplained, grow_limit, leftover, only_these_changed, table, undo_plan

G = 1_000_000_000
def row(uuid, type, offset, size): return dict(uuid=uuid, type=type, offset=offset, size=size)
ISC, MAC, REC = row("ISC", "Apple_APFS_ISC", 24576, G // 2), row("MAC", "Apple_APFS", G, 400 * G), row("REC", "Apple_APFS_Recovery", 495 * G, 5 * G)
STUB, EFI = row("STUB", "Apple_APFS", 401 * G, 2 * G), row("EFI", "EFI", 403 * G, G // 2)
BOOT, ROOT = row("BOOT", "Linux Filesystem", 404 * G, G), row("ROOT", "Linux Filesystem", 405 * G, 90 * G)
FULL = dict(MAC, size=494 * G)
BEFORE = [ISC, FULL, REC]
AFTER = [ISC, MAC, STUB, EFI, BOOT, ROOT, REC]
MADE = [STUB, EFI, BOOT, ROOT]
DISK = {"uuid": "DISK", "size": 500 * G}

def record(**kw):
    return dict(dict(install="I-1", disk=DISK, before=BEFORE, container="MAC", shrunk=400 * G, created=copy.deepcopy(MADE), steps=[]), **kw)

class Changes(unittest.TestCase):
    def test_a_blank_beginning_is_a_cut_format_only_while_writing(self):
        from lisa_record import same_mark
        made, marks = dict(uuid="EFI"), {"EFI": ["other old", "fat 1"]}
        same_mark(dict(marks=marks, steps=[["write", "started"]]), made, "empty")
        same_mark(dict(marks=marks, steps=[["write", "started"], ["undo:Root", "started"]]), made, "empty")
        for steps in ([["create:Root", "done"]], [["write", "started"], ["write", "done"]]):
            with self.assertRaises(Unexplained): same_mark(dict(marks=marks, steps=steps), made, "empty")
        with self.assertRaises(Unexplained): same_mark(dict(marks=marks, steps=[["write", "started"]]), made, "other torn")

    def test_each_step_of_an_install_is_explained(self):
        shrunk = [ISC, MAC, REC]
        only_these_changed(BEFORE, BEFORE)
        only_these_changed(BEFORE, shrunk, shrunk=("MAC", 400 * G))
        only_these_changed(shrunk, [ISC, MAC, STUB, REC], created=[STUB])
        only_these_changed(AFTER, [ISC, MAC, STUB, EFI, BOOT, REC], removed=["ROOT"])
        only_these_changed(shrunk, BEFORE, grown=("MAC", 494 * G))

    def test_anything_else_stops_it(self):
        shrunk = [ISC, MAC, REC]
        for name, before, after, said in (
            ("recovery gone", BEFORE, [ISC, FULL], {}),
            ("recovery moved", BEFORE, [ISC, FULL, dict(REC, offset=REC["offset"] - 4096)], {}),
            ("recovery made again", BEFORE, [ISC, FULL, dict(REC, uuid="NEW")], {}),
            ("a type changed", BEFORE, [ISC, dict(FULL, type="EFI"), REC], {}),
            ("an unannounced shrink", BEFORE, shrunk, {}),
            ("another size than confirmed", BEFORE, shrunk, dict(shrunk=("MAC", 399 * G))),
            ("another container", BEFORE, shrunk, dict(shrunk=("REC", 400 * G))),
            ("a shrink that grew", shrunk, BEFORE, dict(shrunk=("MAC", 494 * G))),
            ("the shrink moved its start", BEFORE, [ISC, dict(MAC, offset=2 * G), REC], dict(shrunk=("MAC", 400 * G))),
            ("one more partition", shrunk, [ISC, MAC, STUB, EFI, REC], dict(created=[STUB])),
            ("a partition of the same place, not ours", shrunk, [ISC, MAC, dict(STUB, uuid="X"), REC], dict(created=[STUB])),
            ("not created", shrunk, shrunk, dict(created=[STUB])),
            ("not removed", AFTER, AFTER, dict(removed=["ROOT"])),
            ("one too many removed", AFTER, [ISC, MAC, STUB, EFI, REC], dict(removed=["ROOT"])),
            ("grown further than said", shrunk, [ISC, dict(MAC, size=450 * G), REC], dict(grown=("MAC", 494 * G))),
            ("two of one uuid", shrunk, [ISC, MAC, MAC, REC], {})):
            with self.subTest(name), self.assertRaises(Unexplained):
                only_these_changed(before, after, **said)

    def test_free_space_is_no_row(self):
        free = types.SimpleNamespace(free=True, uuid=None, type=None, offset=1, size=2)
        self.assertEqual(table([types.SimpleNamespace(free=False, **ISC), free]), [ISC])

class Undo(unittest.TestCase):
    def refused(self, *args, **kw):
        with self.assertRaises(Unexplained):
            undo_plan(*args, **kw)

    def test_it_removes_what_it_made_last_first(self):
        self.assertEqual([r["uuid"] for r in undo_plan(record(), AFTER, DISK)], ["ROOT", "BOOT", "EFI", "STUB"])

    def test_a_stopped_undo_is_finished(self):
        self.assertEqual([r["uuid"] for r in undo_plan(record(steps=[["undo:ROOT", "started"]]), [r for r in AFTER if r != ROOT], DISK)],
                         ["BOOT", "EFI", "STUB"])
        self.assertEqual(undo_plan(record(steps=[[f"undo:{r['uuid']}", "started"] for r in MADE]), [ISC, MAC, REC], DISK), [])

    def test_a_container_stopped_halfway_out_is_still_ours(self):
        # diskutil gives an emptied container another type and another identity
        # before it takes the partition out (measured on macOS 27.2.1, probe 7).
        out = dict(STUB, type="Apple_KFS", uuid="NEW")
        half = [ISC, MAC, out, REC]
        steps = [[f"undo:{r['uuid']}", "started"] for r in MADE]
        def seen(row): return dict(left={"STUB": dict(row=row, mark="empty")}, steps=steps)
        self.assertEqual(undo_plan(record(**seen(out)), half, DISK), [out])
        self.refused(record(steps=steps), half, DISK)  # not seen to come from ours
        # Left behind, it can have grown over what was free after it (rehearsal 10).
        space = next(r for r in record()["before"] if r["uuid"] == MAC["uuid"])
        end = space["offset"] + space["size"]
        grown = dict(out, size=end - out["offset"])
        alone = record(created=[STUB], **seen(grown))
        self.assertEqual(undo_plan(alone, [ISC, MAC, grown, REC], DISK), [grown])
        for other in (dict(grown, uuid="OTHER"), dict(grown, type="Apple_HFS"), dict(grown, offset=out["offset"] + 4096), out, dict(grown, size=grown["size"] + 4096)):
            self.refused(alone, [ISC, MAC, other, REC], DISK)
        # Right after the removal, what can be it at all.
        plain = record(created=[STUB], steps=steps)
        for row in (out, grown): self.assertEqual(leftover(plain, STUB, [ISC, MAC, row, REC]), row)
        for other in (dict(out, type="Apple_HFS"), dict(out, offset=out["offset"] + 4096), dict(out, size=out["size"] - 4096), dict(grown, size=grown["size"] + 4096), dict(out, uuid="REC")):
            self.assertIsNone(leftover(plain, STUB, [ISC, MAC, other]))
        self.assertIsNone(leftover(plain, ROOT, [ISC, MAC, dict(ROOT, type="Apple_KFS", uuid="NEW")]))
        self.refused(record(steps=steps), [ISC, MAC, dict(ROOT, type="Apple_KFS", uuid="NEW"), REC], DISK)
        self.refused(record(steps=steps), [ISC, MAC, dict(ROOT, type="Apple_APFS"), REC], DISK)

    def test_a_partition_gone_without_a_word_of_it_stops_it(self):
        self.refused(record(), [r for r in AFTER if r != ROOT], DISK)

    def test_a_reused_moved_or_resized_partition_stops_it(self):
        for change in (dict(type="Apple_APFS"), dict(offset=ROOT["offset"] + 4096), dict(size=ROOT["size"] - 4096)):
            with self.subTest(change):
                self.refused(record(), [dict(r, **change) if r is ROOT else r for r in AFTER], DISK)
        self.refused(record(steps=[["undo:ROOT", "started"]]), [dict(r, uuid="OTHER") if r is ROOT else r for r in AFTER], DISK)

    def test_another_disk_stops_it(self):
        self.refused(record(), AFTER, dict(DISK, uuid="OTHER"))
        self.refused(record(), AFTER, dict(DISK, size=DISK["size"] + 4096))

    def test_an_edited_efi_copy_decides_nothing_and_a_contradiction_stops_it(self):
        self.assertEqual(len(undo_plan(record(), AFTER, DISK, efi_copy=record())), 4)
        self.refused(record(), AFTER, DISK, efi_copy=record(install="I-2"))
        self.refused(record(), AFTER, DISK, efi_copy=record(created=[*MADE, MAC]))
        self.refused(record(created=[STUB]), AFTER, DISK, efi_copy=record())

    def test_a_record_that_names_macos_or_apples_partitions_is_no_record(self):
        for r in (MAC, ISC, REC):
            with self.subTest(r["uuid"]):
                self.refused(record(created=[*MADE, r]), AFTER, DISK)
        self.refused(record(created=[dict(ROOT, type="Apple_APFS_Recovery")]), [ISC, MAC, dict(ROOT, type="Apple_APFS_Recovery"), REC], DISK)

    def test_macos_itself_changed_since_stops_it(self):
        self.refused(record(), [ISC, dict(MAC, offset=2 * G), *MADE, REC], DISK)
        self.refused(record(), [MAC, *MADE, REC], DISK)

    def test_macos_grows_only_into_its_own_old_space(self):
        self.assertEqual(grow_limit(record(), [ISC, MAC, REC], 500 * G), 494 * G)
        other = row("OTHER", "Linux Filesystem", 450 * G, G)
        self.assertEqual(grow_limit(record(), [ISC, MAC, other, REC], 500 * G), 449 * G)
        with self.assertRaises(Unexplained):
            grow_limit(record(), [ISC, REC], 500 * G)

class Kept(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "Lisa Installer")
        self.record = Record(self.path, owner=os.getuid())
        self.record.begin("I-1", DISK, BEFORE, "MAC")

    def test_only_its_owner_reads_it(self):
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(self.record.path).st_mode & 0o777, 0o600)

    def test_a_record_someone_else_could_write_is_refused(self):
        os.chmod(self.record.path, 0o666)
        with self.assertRaises(Unexplained): self.record.load()
        os.chmod(self.record.path, 0o600); os.chmod(self.path, 0o777)
        with self.assertRaises(Unexplained): self.record.load()
        os.chmod(self.path, 0o700)
        with self.assertRaises(Unexplained): Record(self.path, owner=os.getuid() + 1).load()
        os.rename(self.record.path, self.record.path + ".old"); os.symlink(self.record.path + ".old", self.record.path)
        with self.assertRaises(Unexplained): self.record.load()

    def test_a_second_install_does_not_write_over_the_first(self):
        with self.assertRaises(Unexplained): self.record.begin("I-2", DISK, BEFORE, "MAC")
        self.assertEqual(self.record.load()["install"], "I-1")

    def test_it_says_which_step_stopped(self):
        self.assertIsNone(self.record.stopped_at())
        self.record.step("shrink", "started"); self.assertEqual(self.record.stopped_at(), "shrink")
        self.record.step("shrink", "done"); self.assertIsNone(self.record.stopped_at())
        self.record.step("stub", "started"); self.record.step("stub", "done", created=STUB)
        self.assertEqual(self.record.load()["created"], [STUB])
        with self.assertRaises(Unexplained): self.record.step("efi", "done")

    def test_a_torn_or_foreign_file_is_no_record(self):
        for text in ("", "{", "[]", '{"install": "I-1"}'):
            with self.subTest(text):
                with open(self.record.path, "w") as f: f.write(text)
                with self.assertRaises(Unexplained): self.record.load()

if __name__ == "__main__":
    unittest.main()
