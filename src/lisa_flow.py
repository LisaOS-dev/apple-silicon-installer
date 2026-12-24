# SPDX-License-Identifier: MIT
"""The install and the undo, one journalled step at a time
(docs /system/install, M1 Macs). `mac` does the acts; this decides them.

A stop is never finished halfway: what a stopped install had created is
removed by the record and made again, so an install that ends is one that
ran from its first partition to its last without a break.

What is removed is what `going` found, proved this install's and showed the
person. A partition's place, type and size prove nothing: the record holds its
identity, the container's and its volumes', and what it begins with. When a
stop left one that nothing proves, the program changes nothing and names it.
"""
from lisa_preflight import GB, Refused
from lisa_record import Unexplained, begun, grow_limit, label, leftover, only_these_changed, same_inside, same_mark, still_here, undo_plan


VOLUMES = (("Lisa", "S"), ("Preboot", "B"), ("Recovery", "R"))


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
        self.mac.choose_start(*self.whole())

    def ready(self):
        value = self.record.load()
        if value["disk"] != self.mac.disk():
            raise Unexplained("the record is of another disk")
        if value.get("undoing"):
            raise Refused("Lisa is being removed from this Mac.", "Run the undo line again to finish that first.")
        return value

    def whole(self):
        """The four partitions as they were made, and what was judged to be in them."""
        value, now = self.record.load(), self.mac.table()
        seen = self._ours(value, now)
        macos = next(r for r in now if r["uuid"] == value["container"])
        if len(value["created"]) != len(value["plan"]["parts"]) or macos["size"] != value["plan"]["size"] \
                or any(row not in now for row in value["created"]):
            raise Unexplained("the install is not whole")
        return value["created"], seen

    def _ours(self, value, now):
        """Judge every partition this install made; returns what each one is,
        for the act that follows to touch that and nothing else."""
        undo_plan(value, now, self.mac.disk(), self.mac.efi_copy(value["created"]))
        seen = {}
        for made in value["created"]:
            here = still_here(value, made, now)
            if not here:
                continue
            is_now = seen[here["uuid"]] = self.mac.identity(here)
            if here["type"] == "Apple_APFS":
                same_inside(value, made, is_now)
            elif made["type"] != "Apple_APFS":
                same_mark(value, made, is_now)
            elif is_now != value["left"][made["uuid"]]["mark"]:
                raise Unexplained(f"{here['uuid']} is where {made['uuid']} was made and begins with {is_now}")
        return seen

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
                made = self._create(after, part)
                if part["type"] == "Apple_APFS":
                    self._volumes(made)
                after = made["uuid"]
            value = self.record.load()
            seen = self._ours(value, self.mac.table())
            will = self.mac.expected(value["created"], value["install"])
            self.record.step("write", "started", marks={u: [*value["marks"][u], m] for u, m in will.items()})
            self.say("Preparing this Mac to start Lisa")
            self.mac.write(value["created"], value, seen)
            self.record.step("write", "done", marks={u: [m] for u, m in will.items()})
        if not self._done("start"):
            created, seen = self.whole()
            self.record.step("start", "started")
            self.mac.choose_start(created, seen)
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
        self.mac.create(after, dict(part, label=label(self.record.load(), part["name"])))
        return self._made(part, self._new(before, part))

    def _made(self, part, new):
        uuid = new["uuid"]
        if new["type"] == "Apple_APFS":
            inside = self.mac.inside(uuid)
            if not inside or [name for _, name in inside["volumes"]] != [label(self.record.load(), part["name"])]:
                raise Unexplained(f"{uuid} was made with {inside}")
            self.record.step(f"create:{part['name']}", "done", created=new, inside={uuid: inside})
        else:
            self.record.step(f"create:{part['name']}", "done", created=new, marks={uuid: [self.mac.mark(uuid)]})
        return new

    def _volumes(self, row):
        """A startup container's four volumes, each in the record before the
        next one is made; they get their own names last."""
        uuid = row["uuid"]
        inside = self.record.load()["inside"][uuid]
        data = inside["volumes"][0][0]
        self.record.step("volumes", "started")
        self.mac.data_volume(row, inside, data)
        inside = self.mac.inside(uuid)
        same_inside(self.record.load(), dict(uuid=uuid), inside)
        self.record.step("volumes", "done", inside={uuid: inside})
        names = {data: "Lisa - Data"}
        for name, role in VOLUMES:
            value = self.record.load()
            self.record.step(f"volume:{name}", "started")
            self.mac.add_volume(row, value["inside"][uuid], label(value, name), role, data if role == "S" else None)
            inside, known = self.mac.inside(uuid), {v for v, _ in value["inside"][uuid]["volumes"]}
            same_inside(self.record.load(), dict(uuid=uuid), inside)
            new = [v for v, _ in inside["volumes"] if v not in known]
            if len(new) != 1:
                raise Unexplained(f"making {name} left {inside}")
            names[new[0]] = name
            self.record.step(f"volume:{name}", "done", inside={uuid: inside})
        self.mac.name_volumes(row, inside, names)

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
        """What this install has on the disk now, for the person to confirm."""
        self._adopt()
        value, now = self.record.load(), self.mac.table()
        for made in value["created"]:
            if begun(value, made["uuid"]) and not still_here(value, made, now) and (row := leftover(value, made, now)):
                self._whose(row, "removed")
        return [here for r in value["created"] if (here := still_here(value, r, now))]

    def _clear(self, confirmed):
        """Remove what this install created and the person confirmed, each one
        looked at again right before it goes."""
        sure = {row["uuid"] for row in confirmed}
        unasked = [r["uuid"] for r in self.going() if r["uuid"] not in sure]
        if unasked:
            raise Unexplained(f"{unasked} were not on the list that was confirmed")
        for made in reversed(self.record.load()["created"]):
            value, now = self.record.load(), self.mac.table()
            seen = self._ours(value, now)
            here = still_here(value, made, now)
            self.record.step(f"undo:{made['uuid']}", "started")
            while here:
                self.mac.remove(here, seen[here["uuid"]])
                before, value, now = now, self.record.load(), self.mac.table()
                # macOS can end well and leave the emptied partition, once. This
                # look, right after, is the only one that can tell whose it is.
                left = leftover(value, made, now) if here["type"] == "Apple_APFS" else None
                only_these_changed(before, now, removed=[here["uuid"]], created=[left] if left else ())
                if left:
                    if self.mac.identity(left) != "empty":
                        raise Unexplained(f"removing {here['uuid']} left {left}, which is not empty")
                    self.record.left(made, left, "empty")
                    value = self.record.load()
                here, seen = left, self._ours(value, now)
            self.record.step(f"undo:{made['uuid']}", "done", removed=made["uuid"])

    def _adopt(self):
        """A partition made right before a stop is not in the record. A
        container under this install's own name is taken into it. Of any other
        nothing says who made it: it stays, and the person is told of it only
        when every other partition is as recorded."""
        value, stopped = self.record.load(), self.record.stopped_at()
        if not (stopped or "").startswith("create:"):
            return
        part = next(p for p in value["plan"]["parts"] if "create:" + p["name"] == stopped)
        known = {r["uuid"] for r in value["before"] + value["created"]}
        now = self.mac.table()
        new = [r for r in now if r["uuid"] not in known]
        before = [dict(r, size=value["plan"]["size"]) if r["uuid"] == value["container"] else r for r in value["before"]] + value["created"]
        only_these_changed(before, [r for r in now if r["uuid"] in known])
        if not new:
            return
        if len(new) != 1:
            raise Unexplained(f"{new} are not in the record")
        row = new[0]
        if part["type"] == row["type"] == "Apple_APFS":
            inside = self.mac.inside(row["uuid"])
            if inside and [name for _, name in inside["volumes"]] == [label(value, part["name"])]:
                return self._made(part, self._new(before, part))
        self._whose(row, "made")

    def _whose(self, row, did):
        raise Refused(f"The installer was stopped just as macOS {did} a partition, and nothing on the disk proves whose this one is: "
                      f"{self.mac.name_of(row['uuid'])}, {row['type']}, {row['size'] / GB:.1f} GB. It was left alone.",
                      "Make sure that it is not yours and holds nothing you need. When it is gone, run this line again.")

    def undo(self, confirmed):
        value = self.record.load()
        if not self.mac.macos_is_startup():
            raise Refused("This Mac is set to start Lisa.",
                          "Choose macOS in System Settings, General, Startup Disk, then run this line again.")
        if self.record.stopped_at() in ("shrink", "grow"):
            self.mac.check_health(value["container"])
        self.going()
        value = self.record.load()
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
