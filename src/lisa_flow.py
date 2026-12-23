# SPDX-License-Identifier: MIT
"""The install and the undo, one journalled step at a time
(docs /system/install, M1 Macs). `mac` does the acts; this decides them.

A stop is never finished halfway: what a stopped install had created is
removed by the record and made again, so an install that ends is one that
ran from its first partition to its last without a break.
"""
from lisa_preflight import Refused
from lisa_record import Unexplained, grow_limit, only_these_changed, undo_plan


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

    def resume(self):
        self._go()

    def _last_look(self, plan):
        self.mac.check_health(plan["container"])
        self.mac.check_room(plan["container"], plan["size"])
        self.mac.check_kept()

    def _go(self):
        value = self.record.load()
        if value["disk"] != self.mac.disk():
            raise Unexplained("the record is of another disk")
        if any(name == "grow" or (name.startswith("undo:") and self._done("write")) for name, _ in value["steps"]):
            raise Refused("Lisa is being removed from this Mac.", "Run the undo line again to finish that first.")
        plan = value["plan"]
        self._shrink(value, plan)
        if not self._done("write"):
            self._clear()
            self.mac.check_kept()
            after = plan["container"]
            for part in plan["parts"]:
                after = self._create(after, part)
            value = self.record.load()
            self.record.step("write", "started")
            self.say("Copying Lisa")
            self.mac.write(value["created"], value)
            self.record.step("write", "done")
        if not self._done("start"):
            self.record.step("start", "started")
            self.mac.choose_start(self.record.load()["created"])
            self.record.step("start", "done")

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
        self.mac.create(after, part)
        new = self._new(before, part)
        self.record.step(f"create:{part['name']}", "done", created=new)
        return new["uuid"]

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

    def _clear(self):
        """Remove everything this install created, and nothing else."""
        self._adopt()
        value, now = self.record.load(), self.mac.table()
        going = undo_plan(value, now, self.mac.disk(), self.mac.efi_copy(value["created"]))
        there = {r["uuid"] for r in now}
        for row in value["created"]:
            if row["uuid"] not in there:  # gone in the step that was stopped
                self._removed(row["uuid"])
        for row in going:
            before = self.mac.table()
            self.record.step(f"undo:{row['uuid']}", "started")
            self.mac.remove(row)
            only_these_changed(before, self.mac.table(), removed=[row["uuid"]])
            self.record.step(f"undo:{row['uuid']}", "done", removed=row["uuid"])

    def _removed(self, uuid):
        self.record.step(f"undo:{uuid}", "started")
        self.record.step(f"undo:{uuid}", "done", removed=uuid)

    def _adopt(self):
        """A partition made right before a stop is not in the record yet."""
        value, stopped = self.record.load(), self.record.stopped_at()
        if not (stopped or "").startswith("create:"):
            return
        part = next(p for p in value["plan"]["parts"] if "create:" + p["name"] == stopped)
        old = next(r for r in value["before"] if r["uuid"] == value["container"])
        before = [dict(r, size=value["plan"]["size"]) if r == old else r for r in value["before"]] + value["created"]
        if len(self.mac.table()) > len(before):
            self.record.step(stopped, "done", created=self._new(before, part))

    def undo(self):
        value = self.record.load()
        if not self.mac.macos_is_startup():
            raise Refused("This Mac is set to start Lisa.",
                          "Choose macOS in System Settings, General, Startup Disk, then run this line again.")
        if self.record.stopped_at() in ("shrink", "grow"):
            self.mac.check_health(value["container"])
        self._clear()
        now = self.mac.table()
        size = grow_limit(value, now, self.mac.end())
        if size > next(r["size"] for r in now if r["uuid"] == value["container"]):
            self.record.step("grow", "started")
            self.say("Giving the space back to macOS")
            self.mac.grow(value["container"], size)
            only_these_changed(now, self.mac.table(), grown=(value["container"], size))
            self.record.step("grow", "done")
        self.record.retire()
