# SPDX-License-Identifier: MIT
"""The power goes before, in the middle of and after every act; the install
is then finished or undone, and macOS's own partitions are as they were."""
import copy, os, pathlib, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
from lisa_flow import Flow
from lisa_preflight import Refused
from lisa_record import Record, Unexplained

G = 1_000_000_000
def row(uuid, type, offset, size): return dict(uuid=uuid, type=type, offset=offset, size=size)
BEFORE = [row("ISC", "Apple_APFS_ISC", 24576, G // 2), row("MAC", "Apple_APFS", G, 494 * G), row("REC", "Apple_APFS_Recovery", 495 * G, 5 * G)]
PARTS = [dict(name="Lisa", type="Apple_APFS", size=5 * G // 2), dict(name="EFI", type="EFI", size=G // 2),
         dict(name="Boot", type="Linux Filesystem", size=G), dict(name="Root", type="Linux Filesystem", size=60 * G)]
PLAN = dict(container="MAC", size=400 * G, parts=PARTS)

class PowerCut(BaseException): pass

class FakeMac:
    def __init__(self, cut=None):
        self.rows, self.cut, self.acts, self.made = copy.deepcopy(BEFORE), cut, 0, 0
        self.startup, self.healthy, self.files, self.room = "macOS", True, True, True
        self.written, self.copy, self.booter, self.grows, self.log = None, None, False, True, []
        self.stores, self.marks, self.leaves, self.blank = {}, {}, 0, "empty"

    def _act(self, name, *halves):
        self.log.append(name)
        for half in halves:
            if self.acts == self.cut: raise PowerCut(name)
            self.acts += 1; half()
        if self.acts == self.cut: raise PowerCut(name)
        self.acts += 1

    def _row(self, uuid): return next(r for r in self.rows if r["uuid"] == uuid)
    def disk(self): return {"uuid": "DISK", "size": 500 * G}
    def end(self): return 500 * G
    def table(self): return copy.deepcopy(sorted(self.rows, key=lambda r: r["offset"]))
    def check_health(self, uuid):
        if not self.healthy: raise Refused("macOS finds something wrong with this Mac's disk.", "Run First Aid.")
    def check_kept(self):
        if not self.files: raise Refused("A downloaded file changed.", "Run this line again.")
    def check_room(self, uuid, size):
        if not self.room: raise Refused("There is not enough free space.", "Free some.")
    def shrink(self, uuid, size): self._act("shrink", lambda: self._row(uuid).update(size=size))
    def grow(self, uuid, size):
        if not self.grows: raise OSError("diskutil")
        self._act("grow", lambda: self._row(uuid).update(size=size))
    def create(self, after, part):
        at = self._row(after); self.made += 1
        new = row(f"U{self.made}", part["type"], at["offset"] + at["size"], part["size"])
        halves = [lambda: (self.rows.append(new), self.marks.update({new["uuid"]: "old " + new["uuid"]}))]
        if part["type"] == "Apple_APFS":
            halves.append(lambda: self.stores.update({new["uuid"]: dict(container="C-" + new["uuid"], stores=[new["uuid"]], groups=[], volumes=[["V-" + new["uuid"], part["label"]]])}))
        self._act("create " + part["name"], *halves)
        if self.booter: self.rows.append(row(f"B{self.made}", "Apple_Boot", new["offset"] + new["size"], 134217728))
    def identity(self, row): return self.inside(row["uuid"]) if row["type"] == "Apple_APFS" else self.mark(row["uuid"])
    def _judged(self, row, seen):
        if self.identity(row) != seen: raise Unexplained(f"{row['uuid']} is not what was judged")
    def remove(self, gone, seen):
        self._judged(gone, seen); r = self._row(gone["uuid"])
        if self.leaves and r["type"] == "Apple_APFS":
            # Measured in rehearsal 10: diskutil ends well and the emptied
            # partition is still there, grown over the free space after it.
            self.leaves -= 1; self.stores.pop(gone["uuid"])
            r.update(type="Apple_KFS", uuid="K-" + r["uuid"], size=min(x["offset"] for x in self.rows if x["offset"] > r["offset"]) - r["offset"])
            self.marks[r["uuid"]] = self.blank
            return self._act("remove")
        halves = [lambda: (self.rows.remove(r), r["type"] == "EFI" and setattr(self, "copy", None))]
        # Measured on macOS 27.2.1 (probe 7): emptied, then for a moment another
        # type under another identity, then gone.
        if r["type"] == "Apple_APFS": halves[:0] = [lambda: self.stores.pop(gone["uuid"], None), lambda: (r.update(type="Apple_KFS", uuid="K-" + r["uuid"]), self.marks.update({r["uuid"]: "empty"}))]
        self._act("remove", *halves)
    def inside(self, uuid): return copy.deepcopy(self.stores.get(uuid))
    def data_volume(self, row, seen, volume): self._judged(row, seen); self._act("data", lambda: None)
    def add_volume(self, row, seen, label, role, beside):
        self._judged(row, seen); uuid = row["uuid"]
        def add():
            s = self.stores[uuid]; s["volumes"].append(["V-" + role + uuid, label])
            if beside: s["groups"].append(["G-" + uuid, sorted([beside, "V-" + role + uuid])])
        self._act("volume " + role, add)
    def name_volumes(self, row, seen, names):
        self._judged(row, seen); uuid = row["uuid"]
        def name():
            for v in self.stores[uuid]["volumes"]: v[1] = names[v[0]]
        self._act("names", name)
    def name_of(self, uuid): return "disk0s9"
    def mark(self, uuid): return self.marks[uuid]
    def expected(self, created, install): return {r["uuid"]: "new" for r in created if r["type"] != "Apple_APFS"}
    def write(self, created, record, seen):
        for r in created: self._judged(r, seen[r["uuid"]])
        def half():
            self.written = None; self.copy = copy.deepcopy(record)
            for u in [r["uuid"] for r in created if r["type"] != "Apple_APFS"][:2]: self.marks[u] = "new"
        self._act("write", half, lambda: (self.marks.update({r["uuid"]: "new" for r in created if r["type"] != "Apple_APFS"}), setattr(self, "written", [c["uuid"] for c in created])))
    def choose_start(self, created, seen): self._act("start", lambda: setattr(self, "startup", "Lisa"))
    def macos_is_startup(self): return self.startup == "macOS"
    def efi_copy(self, created): return self.copy

class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup); self.n = self.asked = 0
    def flow(self, mac, fresh=True):
        self.n += fresh
        return Flow(mac, Record(os.path.join(self.dir.name, str(self.n)), owner=os.getuid()))
    def installed(self, mac, flow):
        self.assertEqual([(r["type"], r["size"]) for r in mac.table()],
                         [("Apple_APFS_ISC", G // 2), ("Apple_APFS", 400 * G), *((p["type"], p["size"]) for p in PARTS), ("Apple_APFS_Recovery", 5 * G)])
        self.assertEqual(mac.written, [r["uuid"] for r in mac.table()[2:-1]]); self.assertEqual(mac.startup, "Lisa")
        self.assertEqual([r["uuid"] for r in flow.record.load()["created"]], mac.written)
        self.assertIsNone(flow.record.stopped_at())

    def by_hand(self, mac, flow):
        """In the instant between macOS making a partition and the record of it
        nothing proves whose it is: the program changes nothing, names it and
        the person, who knows, takes it out."""
        try: flow.going()
        except Refused as said:
            self.assertNotIn("diskutil", str(said).replace("Disk Utility", "")); self.assertIn("not yours", said.todo); log = list(mac.log)
            for act in (flow.resume, flow.undo):
                with self.assertRaises(Refused): act([])
            self.assertEqual(mac.log, log); known = {r["uuid"] for r in flow.record.load()["created"] + BEFORE}
            stray = [r for r in mac.rows if r["uuid"] not in known]; self.assertEqual(len(stray), 1); mac.rows.remove(stray[0]); self.asked += 1

class Install(Base):
    def test_an_install_runs_to_its_end(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); self.installed(mac, flow)

    def test_an_installed_mac_is_undone(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN)
        with self.assertRaises(Refused): flow.undo(flow.going())
        self.assertEqual(len(mac.table()), 7)
        mac.startup = "macOS"; flow.undo(flow.going())
        self.assertEqual(mac.table(), BEFORE); self.assertFalse(flow.record.exists())
        flow.install("II", PLAN); self.installed(mac, flow)

    def cuts(self):
        probe = FakeMac(); self.flow(probe).install("I", PLAN); return range(probe.acts)

    def test_a_cut_anywhere_is_finished(self):
        self.assertGreater(len(self.cuts()), 12)
        for cut in self.cuts():
            with self.subTest(cut):
                mac = FakeMac(cut); flow = self.flow(mac)
                with self.assertRaises(PowerCut): flow.install("I", PLAN)
                mac.cut = None; flow = self.flow(mac, fresh=False); self.by_hand(mac, flow); flow.resume(flow.going()); self.installed(mac, flow)
        self.assertEqual(self.asked, 4)  # one instant for each partition; a container with its first volume says whose it is

    def test_a_second_cut_while_finishing_is_finished_or_undone(self):
        for cut in self.cuts():
            for undone in (False, True):
                again = 0
                while True:
                    mac = FakeMac(cut); flow = self.flow(mac); ended = True
                    with self.assertRaises(PowerCut): flow.install("I", PLAN)
                    mac.cut = None; self.by_hand(mac, flow); mac.cut = mac.acts + again
                    with self.subTest(cut=cut, again=again, undone=undone):
                        try: flow.resume(flow.going()); ended = True
                        except PowerCut: ended = False
                        mac.cut = None; flow = self.flow(mac, fresh=False); self.by_hand(mac, flow)
                        if undone:
                            mac.startup = "macOS"; flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)
                        else:
                            flow.resume(flow.going()); self.installed(mac, flow)
                    if ended: break
                    again += 1

    def test_a_cut_anywhere_is_undone_and_the_undo_survives_its_own_cut(self):
        for cut in self.cuts():
            again = 0
            while True:
                mac = FakeMac(cut); flow = self.flow(mac); ended = True
                with self.assertRaises(PowerCut): flow.install("I", PLAN)
                self.by_hand(mac, flow) if not setattr(mac, "cut", None) else None
                mac.startup, mac.cut = "macOS", mac.acts + again
                with self.subTest(cut=cut, again=again):
                    try: flow.undo(flow.going()); ended = True
                    except PowerCut: ended = False
                    mac.cut = None
                    if not ended: self.by_hand(mac, flow); (lambda f: f.undo(f.going()))(self.flow(mac, fresh=False))
                    self.assertEqual(mac.table(), BEFORE); self.assertFalse(flow.record.exists())
                if ended: break
                again += 1

    def test_nothing_is_shrunk_when_a_last_look_refuses(self):
        for what in ("healthy", "files", "room"):
            with self.subTest(what):
                mac = FakeMac(); setattr(mac, what, False); flow = self.flow(mac)
                with self.assertRaises(Refused): flow.install("I", PLAN)
                self.assertEqual((mac.table(), mac.log), (BEFORE, []))
                self.assertFalse(flow.record.exists())

    def test_the_disk_that_changed_after_the_word_is_left_alone(self):
        mac = FakeMac(); seen = mac.table(); mac.rows.append(row("USB", "EFI", 499 * G, 4096))
        with self.assertRaises(Unexplained): self.flow(mac).install("I", dict(PLAN, seen=seen))
        self.assertEqual(mac.log, [])

    def test_a_container_that_is_not_whole_after_a_cut_shrink_stops_both_ways(self):
        for cut in (0, 1):
            mac = FakeMac(cut); flow = self.flow(mac)
            with self.assertRaises(PowerCut): flow.install("I", PLAN)
            mac.cut, mac.healthy, log = None, False, list(mac.log)
            for act in (flow.resume, flow.undo):
                with self.assertRaises(Refused): act(flow.going())
            self.assertEqual(mac.log, log)

    def test_a_partition_nobody_asked_for_stops_it(self):
        mac = FakeMac(); mac.booter = True
        with self.assertRaises(Unexplained): self.flow(mac).install("I", PLAN)
        self.assertEqual(mac.log, ["shrink", "create Lisa"])

    def test_a_stranger_in_the_freed_space_is_never_removed(self):
        mac = FakeMac(5); flow = self.flow(mac)
        with self.assertRaises(PowerCut): flow.install("I", PLAN)
        mac.cut = None; mac.rows.append(row("OTHER", "Linux Filesystem", 450 * G, G))
        with self.assertRaises(Unexplained): flow.resume(flow.going())
        self.assertIn("OTHER", [r["uuid"] for r in mac.table()])

    def test_a_container_that_will_not_grow_is_said_and_can_be_tried_again(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.grows = "macOS", False
        with self.assertRaises(OSError): flow.undo(flow.going())
        self.assertEqual(mac.table(), [BEFORE[0], dict(BEFORE[1], size=400 * G), BEFORE[2]]); self.assertTrue(flow.record.exists())
        mac.grows = True; flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)

    def test_a_begun_undo_is_not_turned_into_an_install(self):
        mac = FakeMac(6); flow = self.flow(mac)
        with self.assertRaises(PowerCut): flow.install("I", PLAN)
        mac.cut = mac.acts + 1
        with self.assertRaises(PowerCut): flow.undo(flow.going())
        mac.cut = None
        with self.assertRaises(Refused): flow.resume(flow.going())
        flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)

    def test_resume_of_a_finished_install_does_nothing(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); log = list(mac.log)
        flow.resume(flow.going()); self.assertEqual(mac.log, log)

class NotOurs(Base):
    """ASTRA's cases of 23 December: nothing leaves the disk on a guess."""
    def stopped(self, cut):
        mac = FakeMac(cut); flow = self.flow(mac)
        with self.assertRaises(PowerCut): flow.install("INSTALL-1", PLAN)
        mac.cut = None; return mac, flow

    def left_alone(self, mac, flow, uuid):
        rows, log = mac.table(), list(mac.log)
        for act in (lambda: flow.resume(flow.going()), lambda: flow.undo(flow.going()), lambda: flow.undo(rows), lambda: flow.resume(rows)):
            with self.assertRaises((Unexplained, Refused)): act()
        self.assertEqual((mac.table(), mac.log), (rows, log)); self.assertIn(uuid, [r["uuid"] for r in rows])

    def at(self, name, after=0):
        probe = FakeMac(); self.flow(probe).install("INSTALL-1", PLAN); n = 0
        for cut in range(probe.acts):
            mac = FakeMac(cut); flow = self.flow(mac)
            with self.assertRaises(PowerCut) as cutting: flow.install("INSTALL-1", PLAN)
            if str(cutting.exception) == name:
                if n == after: mac.cut = None; return mac, flow
                n += 1
        self.fail(name)

    def test_a_partition_of_the_same_place_type_and_size_is_not_taken_on_its_looks(self):
        for name, place, other in (("create Lisa", 401 * G, "Apple_APFS"), ("create Boot", 404 * G, "Linux Filesystem")):
            size = next(p["size"] for p in PARTS if "create " + p["name"] == name); mac, flow = self.at(name)
            mac.rows.append(row("OTHER", other, place, size)); mac.marks["OTHER"] = "x"; self.left_alone(mac, flow, "OTHER")

    def test_macos_or_recovery_under_another_identity_is_never_named_for_removal(self):
        for name in ("create Lisa", "create Boot"):
            for uuid in ("MAC", "REC", "ISC"):
                mac, flow = self.at(name); mac._row(uuid)["uuid"] = "CHANGED"
                with self.assertRaises(Unexplained): flow.going()
                self.left_alone(mac, flow, "CHANGED")

    def test_two_unknown_partitions(self):
        mac, flow = self.at("create Boot"); mac.rows += [row("A", "Linux Filesystem", 404 * G, G), row("B", "Linux Filesystem", 406 * G, G)]
        with self.assertRaises(Unexplained): flow.going()
        self.left_alone(mac, flow, "A")

    def test_a_volume_group_with_other_members(self):
        for keep in (["V-U1"], ["V-SU1"], ["V-RU1"], ["V-SU1", "V-U1", "V-RU1"], []):
            mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup = "macOS"; mac.stores["U1"]["groups"][0][1] = keep; log = list(mac.log)
            for act in (flow.start_again, lambda: flow.undo(flow.going())):
                with self.assertRaises(Unexplained): act()
            self.assertEqual((mac.log, mac.startup), (log, "macOS")); self.assertFalse(flow.record.load().get("undoing"))

    def test_the_data_volume_may_come_with_a_group_of_its_own(self):
        class Grouped(FakeMac):
            def data_volume(self, row, seen, volume): uuid = row["uuid"]; self._act("data", lambda: self.stores[uuid]["groups"].append(["G-" + uuid, ["V-" + uuid]]))
            def add_volume(self, row, seen, label, role, beside):
                uuid = row["uuid"]
                def add():
                    self.stores[uuid]["volumes"].append(["V-" + role + uuid, label])
                    if beside: self.stores[uuid]["groups"][0][1] = sorted([beside, "V-" + role + uuid])
                self._act("volume " + role, add)
        probe = Grouped(); self.flow(probe).install("I", PLAN)
        for cut in range(probe.acts):
            mac = Grouped(cut); flow = self.flow(mac)
            with self.assertRaises(PowerCut): flow.install("I", PLAN)
            mac.cut = None; self.by_hand(mac, flow); mac.startup = "macOS"; flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)

    def test_a_swap_between_the_check_and_the_act(self):
        """The record is written after the check and before the act; what was
        judged goes with the act, and the act asks for nothing else."""
        def swap(mac, flow, name, change):
            step = flow.record.step
            def then(what, state, **kw):
                step(what, state, **kw)
                if (what, state) == (name, "started"): change(mac); mac.log.append("swapped")
            flow.record.step = then
        other = dict(container="X", stores=["OTHER"], groups=[], volumes=[["V", "Other"]])
        for name, change in (("undo:U1", lambda m: m.stores.update(U1=other)), ("undo:U1", lambda m: m.stores.pop("U1")),
                             ("undo:U3", lambda m: m.marks.update(U3="other")), ("undo:U2", lambda m: m.marks.update(U2="empty"))):
            mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup = "macOS"; swap(mac, flow, name, change); going = flow.going()
            with self.assertRaises(Unexplained): flow.undo(going)
            self.assertEqual(mac.log[-1], "swapped", name); self.assertIn(name[5:], [r["uuid"] for r in mac.table()])
        for name in ("volumes", "volume:Preboot", "volume:Lisa", "volume:Recovery"):
            mac = FakeMac(); flow = self.flow(mac); swap(mac, flow, name, lambda m: m.stores.update(U1=other))
            with self.assertRaises(Unexplained): flow.install("I", PLAN)
            self.assertEqual(mac.log[-1], "swapped", name)
        for change in (lambda m: m.stores.update(U1=other), lambda m: m.marks.update(U4="other"), lambda m: m.marks.update(U4="new")):
            mac = FakeMac(); flow = self.flow(mac); swap(mac, flow, "write", change)
            with self.assertRaises(Unexplained): flow.install("I", PLAN)
            self.assertEqual(mac.log[-1], "swapped")

    def test_a_same_sized_partition_elsewhere_in_the_gap(self):
        mac, flow = self.at("create Lisa"); mac.rows.append(row("OTHER", "Apple_APFS", 402 * G, G * 5 // 2)); self.left_alone(mac, flow, "OTHER")

    def test_a_same_sized_container_in_the_same_place_with_another_name(self):
        mac, flow = self.at("create Lisa"); mac.rows.append(row("OTHER", "Apple_APFS", 401 * G, G * 5 // 2))
        mac.stores["OTHER"] = dict(container="X", stores=["OTHER"], groups=[], volumes=[["V", "Photos"]]); self.left_alone(mac, flow, "OTHER")

    def test_a_container_under_this_installs_name_is_its_own(self):
        mac, flow = self.at("create Lisa", 2); self.assertEqual(mac.stores["U1"]["volumes"][0][1], "Lisa INSTALL-")
        self.assertEqual([r["uuid"] for r in flow.going()], ["U1"]); flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)

    def test_a_partition_filled_with_something_else(self):
        for name in ("write", "start"):
            for uuid in ("U2", "U3", "U4"):
                mac, flow = self.at(name); mac.marks[uuid] = "photos"; self.left_alone(mac, flow, uuid)

    def test_volumes_replaced_while_lisa_was_being_copied(self):
        for name in ("volume B", "write", "start"):
            for change in (lambda s: s.update(groups=[["OTHER", ["OTHER"]]], volumes=[["OTHER", "Lisa"]]), lambda s: s["volumes"].pop(0),
                           lambda s: s["volumes"].append(["OTHER", "Preboot"]), lambda s: s.update(groups=[["OTHER", [s["volumes"][0][0]]]])):
                mac, flow = self.at(name); change(mac.stores["U1"]); self.left_alone(mac, flow, "U1")

    def test_the_last_look_is_never_skipped(self):
        for what in ("room", "healthy", "files"):
            mac = FakeMac(); flow = self.flow(mac); flow.record.begin("I", mac.disk(), mac.table(), "MAC", PLAN); setattr(mac, what, False)
            with self.assertRaises(Refused): flow.resume([])
            self.assertEqual(mac.log, [])

    def test_what_is_shown_is_what_is_there(self):
        for n in range(60):
            mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.cut = "macOS", mac.acts + n
            with self.assertRaises(PowerCut): flow.undo(flow.going())
            mac.cut = None
            if any(r["type"] == "Apple_KFS" for r in mac.rows): break
        # Nobody saw it become this one: it is left, and named to the person.
        with self.assertRaisesRegex(Refused, "macOS removed a partition"): flow.going()
        self.by_hand(mac, flow); flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)

    def test_what_was_not_on_the_confirmed_list_stays(self):
        mac, flow = self.at("volume S"); self.assertEqual([r["uuid"] for r in flow.going()], ["U1"]); rows = mac.table()
        for act in (flow.resume, flow.undo):
            with self.assertRaises(Unexplained): act([])
        self.assertEqual(mac.table(), rows); flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)

    def test_an_emptied_partition_macos_leaves_behind_goes_too(self):
        for cut in [None, *range(16)]:
            mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.leaves = "macOS", 1
            mac.cut = None if cut is None else mac.acts + cut
            try: flow.undo(flow.going())
            except PowerCut: mac.cut = None; self.by_hand(mac, flow); flow.undo(flow.going())
            self.assertEqual(mac.table(), BEFORE)

    def test_somebody_elses_partition_where_ours_was_is_left_alone(self):
        for size in (4 * G, 94 * G):
            for cut in range(40):  # to right after ours went, before the record says so
                mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.cut = "macOS", mac.acts + cut
                with self.assertRaises(PowerCut): flow.undo(flow.going())
                if flow.record.stopped_at() == "undo:U1" and len(mac.rows) == len(BEFORE): break
            mac.cut = None
            mac.rows.append(row("OTHER", "Apple_KFS", 401 * G, size)); rows, log = mac.table(), list(mac.log)
            for mac.marks["OTHER"] in ("ext4 other", "empty"):  # a blank beginning says nothing of the rest
                with self.assertRaisesRegex(Refused, "whose this one is"): flow.undo(flow.going())
                self.assertEqual((mac.table(), mac.log), (rows, log))

    def test_a_leftover_is_in_the_record_before_it_is_taken_out(self):
        def left():
            mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.leaves, mac.cut = "macOS", 1, None
            real = mac.remove
            def remove(gone, seen):
                if gone["type"] == "Apple_KFS": raise PowerCut("before the leftover")
                real(gone, seen)
            mac.remove = remove
            with self.assertRaises(PowerCut): flow.undo(flow.going())
            mac.remove = real
            return mac, flow
        mac, flow = left(); self.assertEqual([r["uuid"] for r in flow.going()], ["K-U1"])
        flow.undo(flow.going()); self.assertEqual(mac.table(), BEFORE)
        for change in (dict(uuid="OTHER"), dict(size=G), dict(type="EFI"), dict(offset=402 * G)):
            mac, flow = left(); mac._row("K-U1").update(change); mac.marks["OTHER"] = "empty"; rows, log = mac.table(), list(mac.log)
            with self.subTest(change), self.assertRaises((Unexplained, Refused)): flow.undo(flow.going())
            self.assertEqual((mac.table(), mac.log), (rows, log))
        mac, flow = left(); mac.marks["K-U1"] = "ext4 other"; rows = mac.table()
        with self.assertRaises(Unexplained): flow.undo(flow.going())
        self.assertEqual(mac.table(), rows)

    def test_a_leftover_that_is_not_blank_is_not_taken_out(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.leaves, mac.blank = "macOS", 1, "other 1"
        with self.assertRaises(Unexplained): flow.undo(flow.going())
        self.assertIn("K-U1", [r["uuid"] for r in mac.table()])

    def test_a_partition_that_became_another_kind_during_an_undo(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup, mac.cut = "macOS", mac.acts
        with self.assertRaises(PowerCut): flow.undo(flow.going())
        mac.cut = None; mac._row("U4")["type"] = "Apple_APFS"
        with self.assertRaises(Unexplained): flow.undo(flow.going())
        self.assertIn("U4", [r["uuid"] for r in mac.table()])

    def test_a_container_that_is_not_the_one_made_or_holds_more(self):
        for change in (lambda s: s.update(container="OTHER"), lambda s: s["volumes"].append(["V-NEW", "Photos"]), lambda s: s["volumes"].pop(),
                       lambda s: s.update(groups=[["OTHER", []]]), lambda s: s["stores"].append("SECOND"), lambda s: s["volumes"][0].__setitem__(0, "V-OTHER")):
            mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup = "macOS"; change(mac.stores["U1"]); log = list(mac.log)
            for act in (flow.undo, lambda going: flow.start_again()):
                with self.assertRaises(Unexplained): act(flow.going())
            self.assertEqual(mac.log, log)
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup = "macOS"; mac.stores.pop("U1")
        with self.assertRaises(Unexplained): flow.undo(flow.going())

    def test_a_replaced_startup_after_the_copy_is_not_started(self):
        probe = FakeMac(); self.flow(probe).install("I", PLAN)
        mac, flow = self.stopped(probe.acts - 2); self.assertEqual(flow.record.stopped_at(), "start"); mac.stores["U1"]["container"] = "OTHER"
        with self.assertRaises(Unexplained): flow.resume(flow.going())
        self.assertEqual(mac.startup, "macOS")

    def test_starting_again_needs_the_whole_install(self):
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup = "macOS"; flow.start_again(); self.assertEqual(mac.startup, "Lisa")
        mac.startup, mac.cut = "macOS", mac.acts + 2
        with self.assertRaises(PowerCut): flow.undo(flow.going())
        mac.cut = None
        with self.assertRaises(Refused): flow.start_again()
        mac = FakeMac(); flow = self.flow(mac); flow.install("I", PLAN); mac.startup = "macOS"; mac.rows.remove(mac._row("U3"))
        with self.assertRaises(Unexplained): flow.start_again()
        self.assertEqual(mac.startup, "macOS")

if __name__ == "__main__":
    unittest.main()
