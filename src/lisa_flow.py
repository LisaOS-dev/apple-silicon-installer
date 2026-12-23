# SPDX-License-Identifier: MIT
"""The install and the undo, one journalled step at a time
(docs /system/install, M1 Macs). `mac` does the acts; this decides them.

A stop is never finished halfway: what a stopped install had created is
removed by the record and made again, so an install that ends is one that
ran from its first partition to its last without a break.

What is removed is what `going` found and the person then confirmed; a
partition that is not on that list stays, and the program stops.
"""
from lisa_preflight import Refused
from lisa_record import Unexplained, grow_limit, only_these_changed, same_inside, still_here, undo_plan


class Flow:
    def __init__(self, mac, record, say=lambda text: None):
        self.mac, self.record, self.say = mac, record, say

    # -- the install -----------------------------------------------------

    def install(self, install, plan):
        """`plan`: the container's uuid, its new size, and the parts to make in
        order, each a name, a type and a size. `seen` is the table the person
        confirmed; another one now stops here."""
        now = self.mac.table()
        if now != plan.get("seen", now):
            raise Unexplained("the disk changed after it was confirmed")
        self._last_look(plan)
        self.record.begin(install, self.mac.disk(), now, plan["container"], plan)
        self._go()

    def resume(self, confirmed):
        self._go(confirmed)

    def start_again(self):
        """The last step of a finished install, on the install it was made for."""
        self.ready()
        if not self._done("start"):
            raise Unexplained("the install never came to its last step")
        self.mac.choose_start(self._whole())

    def ready(self):
        value = self.record.load()
        if value["disk"] != self.mac.disk():
            raise Unexplained("the record is of another disk")
        if value.get("undoing"):
            raise Refused("Lisa is being removed from this Mac.", "Run the undo line again to finish that first.")
        return value

    def _whole(self):
        """The four partitions as they were made, with what was put in them."""
        value, now = self.record.load(), self.mac.table()
        self._ours(value, now)
        macos = next(r for r in now if r["uuid"] == value["container"])
        if len(value["created"]) != len(value["plan"]["parts"]) or macos["size"] != value["plan"]["size"] \
                or any(row not in now for row in value["created"]):
            raise Unexplained("the install is not whole")
        return value["created"]

    def _ours(self, value, now):
        undo_plan(value, now, self.mac.disk(), self.mac.efi_copy(value["created"]))
        for made in value["created"]:
            here = still_here(value, made, now)
            if made["type"] == "Apple_APFS" and here:
                same_inside(value, made, self.mac.inside(here["uuid"]))

    def _last_look(self, plan):
        self.mac.check_health(plan["container"])
        self.mac.check_room(plan["container"], plan["size"])
        self.mac.check_kept()

    def _go(self, confirmed=()):
        value = self.ready()
        plan = value["plan"]
        self._shrink(value, plan)
        if not self._done("write"):
            self._clear(confirmed)
            self.mac.check_kept()
            after = plan["container"]
            for part in plan["parts"]:
                after = self._create(after, part)
            value = self.record.load()
            self.record.step("write", "started")
            self.say("Copying Lisa")
            self.mac.write(value["created"], value)
            self.record.step("write", "done", inside=self._filled(value))
        if not self._done("start"):
            created = self._whole()
            self.record.step("start", "started")
            self.mac.choose_start(created)
            self.record.step("start", "done")

    def _filled(self, value):
        """What the container holds once Lisa is in it; still the same one."""
        found = {}
        for made in value["created"]:
            if made["type"] == "Apple_APFS":
                now, was = self.mac.inside(made["uuid"]), value["inside"][made["uuid"]]
                if not now or not was or (now["container"], now["stores"]) != (was["container"], was["stores"]):
                    raise Unexplained(f"{made['uuid']} holds another container")
                found[made["uuid"]] = now
        return found

    def _done(self, name):
        return [name, "done"] in self.record.load()["steps"]

    def _shrink(self, value, plan):
        if self._done("shrink"):
            return
        uuid, size, before = plan["container"], plan["size"], value["before"]
        now = self.mac.table()
        if value["steps"]:
            self.mac.check_health(uuid)
        if now == before:
            if value["steps"]:
                self._last_look(plan)
            self.record.step("shrink", "started")
            self.say("Making room beside macOS")
            self.mac.shrink(uuid, size)
            now = self.mac.table()
        only_these_changed(before, now, shrunk=(uuid, size))
        self.record.step("shrink", "done")

    def _create(self, after, part):
        before = self.mac.table()
        self.record.step(f"create:{part['name']}", "started")
        self.say(f"Making the {part['name']} partition")
        self.mac.create(after, dict(part, label=self._label(part)))
        return self._made(part, self._new(before, part))["uuid"]

    def _label(self, part):
        """The container's first name says which install made it."""
        return f"{part['name']} {self.record.load()['install'][:8]}"

    def _made(self, part, new):
        inside = {new["uuid"]: self.mac.inside(new["uuid"])} if new["type"] == "Apple_APFS" else {}
        self.record.step(f"create:{part['name']}", "done", created=new, inside=inside)
        return new

    def _new(self, before, part):
        """The one partition that `part` became, in the space macOS gave."""
        value, now = self.record.load(), self.mac.table()
        known = {r["uuid"] for r in before}
        new = [r for r in now if r["uuid"] not in known]
        if len(new) != 1 or (new[0]["type"], new[0]["size"]) != (part["type"], part["size"]):
            raise Unexplained(f"making {part['name']} left {new}")
        old = next(r for r in value["before"] if r["uuid"] == value["container"])
        start = old["offset"] + value["plan"]["size"]
        if not start <= new[0]["offset"] <= old["offset"] + old["size"] - new[0]["size"]:
            raise Unexplained(f"{part['name']} is outside the space macOS gave")
        only_these_changed(before, now, created=new)
        return new[0]

    # -- taking away what was made ----------------------------------------

    def going(self):
        """What this install has on the disk, for the person to confirm."""
        value, now = self.record.load(), self.mac.table()
        made = [r for r in value["created"] if still_here(value, r, now)]
        part, stray = self._stray()
        return made + ([stray] if stray else [])

    def _clear(self, confirmed):
        """Remove what this install created and the person confirmed, each one
        looked at again right before it goes."""
        sure = {row["uuid"] for row in confirmed}
        unasked = [r["uuid"] for r in self.going() if r["uuid"] not in sure]
        if unasked:
            raise Unexplained(f"{unasked} were not on the list that was confirmed")
        part, stray = self._stray()
        if stray:
            self._made(part, stray)
        for made in reversed(self.record.load()["created"]):
            value, now = self.record.load(), self.mac.table()
            self._ours(value, now)
            here = still_here(value, made, now)
            self.record.step(f"undo:{made['uuid']}", "started")
            if here:
                self.mac.remove(here)
                only_these_changed(now, self.mac.table(), removed=[here["uuid"]])
            self.record.step(f"undo:{made['uuid']}", "done", removed=made["uuid"])

    def _stray(self):
        """A partition made right before a stop is not in the record yet. It is
        this install's only in the very place, type and size being made, and a
        container only when empty or under this install's own name."""
        value, stopped = self.record.load(), self.record.stopped_at()
        if not (stopped or "").startswith("create:"):
            return None, None
        part = next(p for p in value["plan"]["parts"] if "create:" + p["name"] == stopped)
        old = next(r for r in value["before"] if r["uuid"] == value["container"])
        before = [dict(r, size=value["plan"]["size"]) if r == old else r for r in value["before"]] + value["created"]
        if len(self.mac.table()) <= len(before):
            return None, None
        new, last = self._new(before, part), (value["created"] or [dict(old, size=value["plan"]["size"])])[-1]
        if not 0 <= new["offset"] - last["offset"] - last["size"] < 1 << 20:
            raise Unexplained(f"{new['uuid']} is not where {part['name']} was being made")
        inside = self.mac.inside(new["uuid"]) if part["type"] == "Apple_APFS" else None
        if inside and [name for _, name in inside["volumes"]] not in ([], [self._label(part)]):
            raise Unexplained(f"{new['uuid']} holds {inside['volumes']}")
        return part, new

    def undo(self, confirmed):
        value = self.record.load()
        if not self.mac.macos_is_startup():
            raise Refused("This Mac is set to start Lisa.",
                          "Choose macOS in System Settings, General, Startup Disk, then run this line again.")
        if self.record.stopped_at() in ("shrink", "grow"):
            self.mac.check_health(value["container"])
        self.going()
        self._ours(value, self.mac.table())  # said before the undo is begun
        self.record.undoing()
        self._clear(confirmed)
        now = self.mac.table()
        size = grow_limit(value, now, self.mac.end())
        if size > next(r["size"] for r in now if r["uuid"] == value["container"]):
            self.record.step("grow", "started")
            self.say("Giving the space back to macOS")
            self.mac.grow(value["container"], size)
            only_these_changed(now, self.mac.table(), grown=(value["container"], size))
            self.record.step("grow", "done")
        self.record.retire()
