# SPDX-License-Identifier: MIT
"""Lisa on an M1 Mac: the one path the public line runs
(docs /system/install, M1 Macs).

  (nothing)   install, or finish an install that stopped
  undo        give the space back to macOS
  test        install the test release signed for this one model
"""
import json, logging, os, shutil, signal, subprocess, sys, termios, time, uuid, zipfile

os.environ["DISTRO"] = "Lisa"
os.environ["DISTRO_DOCS"] = "https://docs.lisaos.dev/system/install"

import lisa_apple, lisa_release, lisa_stage, lisa_wait
from lisa_flow import Flow
from lisa_preflight import ENDING, GB, Refused, attended, known, local, package, shrink
from lisa_record import DIRECTORY, Record, Unexplained
from lisa_signed import NotSigned, read_json

MIB = 1 << 20
HERE = os.path.dirname(os.path.abspath(__file__))
STUB = 2500 * 1000 ** 2 // MIB * MIB
TYPES = {"EFI": "EFI", "Linux": "Linux Filesystem"}
UNFINISHED = ("The install is not finished. Run the same line again to finish it, "
              "or add `-s -- undo` after `sh` to give the space back to macOS.")


def parts(template, given):
    """The partitions to make in `given` bytes: the stub, then the template's,
    the one that expands taking what is left."""
    rows = [dict(name="Lisa", type="Apple_APFS", size=STUB)]
    grows = [i for i, p in enumerate(template["partitions"], 1) if p.get("expand")]
    for part in template["partitions"]:
        size = part["size"]
        if type(size) is not int or size <= 0 or size % MIB:
            raise NotSigned(f"{part['name']} is not whole mebibytes")
        rows.append(dict(name=part["name"], type=TYPES[part["type"]], size=size))
    if len(grows) != 1 or [r["type"] for r in rows].count("EFI") != 1 or len({r["name"] for r in rows}) != len(rows):
        raise NotSigned("the package's partitions are not a system's")
    # Room for the alignment diskutil may add before each partition.
    left = given - sum(r["size"] for r in rows) - len(rows) * MIB
    if left < 0:
        raise NotSigned("the package needs more room than its release says")
    rows[grows[0]]["size"] += left // MIB * MIB
    return rows


def shown(table, names):
    return [f"  {names.get(r['uuid'], r.get('name', r['type'])):<28}{r['size'] / GB:9.1f} GB" for r in table]


def after(table, plan):
    """The table as the person will find it."""
    rows = []
    for row in table:
        mine = row["uuid"] == plan["container"]
        rows.append(dict(row, size=plan["size"]) if mine else row)
        if mine:
            rows += [dict(p, uuid=None, name="Lisa: " + p["name"] if p["name"] != "Lisa" else "Lisa: startup") for p in plan["parts"]]
    return rows


class Program:
    def __init__(self, person, record=None, folder=DIRECTORY, origin=lisa_release.ORIGIN):
        self.person, self.folder, self.origin = person, folder, origin
        self.record = record or Record()
        self.downloads = os.path.join(folder, "downloads")

    # -- this Mac ----------------------------------------------------------

    def look(self):
        import diskutil, lisa_mac, main, osenum, system
        self.person.say("Looking at this Mac")
        self.sysinfo = system.SystemInfo()
        self.dutil = diskutil.DiskUtil()
        self.dutil.get_info()
        name = self.dutil.find_system_disk()
        found = self.dutil.get_partitions(name)
        self.osinfo = osenum.OSEnum(self.sysinfo, self.dutil, name)
        self.osinfo.collect(found)
        here = [(p, o) for p in found if not p.free for o in p.os if self.sysinfo.boot_uuid == o.vgid]
        if len(here) != 1:
            raise Refused("The installer cannot tell which macOS is running.", "Restart into macOS and run this line again.")
        self.container, self.cur_os = here[0][0].uuid, here[0][1]
        self.mac = lisa_mac.RealMac(self.dutil, name)
        self.mac.wait = self.person.wait
        self.names = {self.container: "macOS"}

    def facts(self):
        import lisa_mac, main
        pins = self.pins()
        ipsw = next(i for i in main.IPSW_VERSIONS if i.version == pins["version"])
        old = main.split_ver
        firmware = (self.sysinfo.device_class in pins["boards"]
                    and old(ipsw.min_iboot) <= old(self.sysinfo.sys_firmware)
                    and old(ipsw.min_macos) <= old(self.sysinfo.macos_ver)
                    and old(ipsw.min_sfr) <= old(self.sysinfo.sfr_full_ver or "0"))
        return lisa_mac.Facts(self.sysinfo, self.cur_os.admin_users, self.mac, self.container, firmware, lambda: self.person.yes(
            "The installer finds no Time Machine backup from the last day. Do you have another backup of this Mac?"))

    def here(self):
        """An install that was begun goes on only on a Mac it can go on with."""
        facts = self.facts()
        known(facts)
        attended(facts)

    @staticmethod
    def pins():
        with open(os.path.join(HERE, "lisa_apple.json")) as f:
            return json.load(f)

    # -- the release and its files -------------------------------------------

    def release(self, test):
        self.base = self.origin + (f"/test/{self.sysinfo.device_class}" if test else "")
        with open(os.path.join(HERE, "trusted-root.json"), "rb") as f:
            root = f.read()
        self.person.say("Checking the release's signatures")
        body, words = lisa_release.provenance(self.base, root, int(time.time()))
        found = package(words, self.sysinfo.device_class, self.sysinfo.chip_id, test)
        self.person.say(f"Lisa {body['releaseId']}" + (", a test release for this model" if test else ""))
        return {k: found[k] for k in ("name", "length", "sha256", "installed")}

    def own_folder(self):
        for folder in (self.folder, self.downloads):
            if not os.path.lexists(folder):
                os.mkdir(folder, 0o700)

    def files(self, word, base):
        """Everything the install reads, on this disk and checked."""
        self.own_folder()
        path = os.path.join(self.downloads, word["name"])
        self.person.say(f"Downloading Lisa ({word['length'] / GB:.1f} GB)")
        lisa_release.keep(f"{base}/targets/{word['name']}", path, word["length"], word["sha256"], self.person.tell)
        pins = self.pins()
        want = {n: pins["files"][n] for n in pins["boards"][self.sysinfo.device_class]}
        apple = os.path.join(self.downloads, os.path.basename(pins["url"]))
        if os.path.exists(apple):
            try:
                lisa_apple.check(apple, want)
            except lisa_apple.NotApples:
                os.unlink(apple)  # spoiled on this disk since; it is fetched again
        if not os.path.exists(apple):
            import urlcache
            self.person.say("Downloading this Mac's startup files from Apple")
            lisa_apple.keep(zipfile.ZipFile(urlcache.URLCache(pins["url"])), want, apple, self.person.tell)
        try:
            with zipfile.ZipFile(path) as z:
                template = read_json(z.read("installer_data.json"))
                stage = lisa_stage.preflight(template, z)
        except (KeyError, ValueError, zipfile.BadZipFile) as error:
            raise NotSigned(f"the package cannot be read: {error!r}")
        self.mac.kept = (lambda: lisa_release.check(path, word["length"], word["sha256"]), lambda: lisa_apple.check(apple, want), lisa_stage.reader)
        import lisa_contents
        self.mac.contents = lisa_contents.Contents(self.sysinfo, self.dutil, self.osinfo, self.cur_os, template, path,
                                                   {"version": pins["version"], "path": apple}, stage)
        return template

    def wanted_from_apple(self):
        pins = self.pins()
        return sum(pins["files"][n][0] for n in pins["boards"][self.sysinfo.device_class])

    # -- what the person asked for ---------------------------------------------

    def install(self, test=False):
        self.look()
        flow = Flow(self.mac, self.record, self.person.say)
        if self.record.exists():
            value = flow.ready()
            self.here()
            if ["start", "done"] in value["steps"]:
                flow.whole()
                self.person.say("Lisa is already installed on this Mac. Its last step can be done again.")
                if self.person.yes("Set this Mac to start Lisa again?"):
                    self.files(value["plan"]["package"], value["plan"]["base"])
                    flow.start_again()
                    self.mac.contents.last_step()
                return
            self.person.say("An install on this Mac stopped before its end.")
            going = flow.going()
            if going:
                self.person.say("These unfinished partitions are made again:")
                self.person.show(self.numbered(going))
            if not self.person.yes("Finish it now?"):
                return self.person.say(UNFINISHED)
            self.files(value["plan"]["package"], value["plan"]["base"])
            flow.resume(going)
            return self.finish()
        local(self.facts())
        word = self.release(test)
        downloads = word["length"] + self.wanted_from_apple()
        space = self.mac.space(self.container)
        least = word["installed"]
        size = shrink(space, least, downloads)
        most = space.size - max(space.smallest, space.size - space.free + 38 * GB + downloads)
        wanted = self.person.size(least, most)
        size = shrink(space, least, downloads, wanted)
        template = self.files(word, self.base)
        plan = dict(container=self.container, size=size, parts=parts(template, space.size - size),
                    seen=self.mac.table(), package=word, base=self.base)
        self.person.say("Now:")
        self.person.show(shown(plan["seen"], self.names))
        self.person.say("After:")
        self.person.show(shown(after(plan["seen"], plan), self.names))
        if not self.person.yes("macOS and your files stay. Change the disk this way?"):
            self.forget()
            raise Refused("You chose not to change the disk.", "The downloads were removed.")
        flow.install(str(uuid.uuid4()), plan)
        self.finish()

    def finish(self):
        self.forget()
        self.mac.contents.last_step()

    def undo(self):
        if not self.record.exists():
            raise Refused("No install of Lisa is recorded on this Mac.", "There is nothing to undo.")
        self.look()
        attended(self.facts())
        flow = Flow(self.mac, self.record, self.person.say)
        going = flow.going()
        self.person.say("These are removed, with everything in Lisa on this Mac:")
        self.person.show(self.numbered(going))
        if not self.person.yes("Everything you keep in Lisa on this Mac will be lost. Remove it?"):
            return self.person.say("Nothing was removed.")
        flow.undo(going)
        self.forget()
        self.person.say("macOS has its space back.")

    def state(self):
        """Where a program that ended early leaves this Mac."""
        try:
            value = self.record.load()
        except Unexplained:
            return "Nothing more was changed."
        if value.get("undoing"):
            return "Lisa is not removed yet. Run the undo line again to finish it: add `-s -- undo` after `sh`."
        return "Lisa is still installed on this Mac." if ["start", "done"] in value["steps"] else UNFINISHED

    @staticmethod
    def numbered(rows):
        return [f"  {r['type']:<20}{r['size'] / GB:9.1f} GB  {r['uuid']}" for r in rows]

    def forget(self):
        """The downloads are this program's own and are not kept after it."""
        if os.path.isdir(self.downloads) and not os.path.islink(self.downloads):
            shutil.rmtree(self.downloads)

    def run(self, words):
        """The exit status; every ending is a sentence."""
        try:
            if words not in ([], ["undo"], ["test"]):
                raise Refused("This line takes nothing, or one word: undo.", "")
            if words == ["undo"]:
                self.undo()
            else:
                self.install(test=words == ["test"])
            return 0
        except (Refused, NotSigned) as error:
            logging.error(getattr(error, "detail", error))
            said = f"{error.why} {error.todo}".strip() if isinstance(error, Refused) else \
                "The download does not match what the Lisa release authority signed."
        except lisa_apple.NotApples as error:
            logging.error(error)
            said = "A startup file from Apple is not the one Lisa was tested with. Run this line again later."
        except Unexplained as error:
            logging.error(error)
            said = "This Mac's disk is not as the installer left it, so it was left alone."
        except (KeyboardInterrupt, EOFError):
            said = "You stopped the installer."
        except subprocess.CalledProcessError as error:
            logging.error("%s: %s", error.cmd, error.output)
            said = "macOS could not finish a step."
        except OSError as error:
            logging.error(error)
            said = "The network or the disk did not answer."
        except Exception:  # upstream's own, which it names in many ways
            logging.exception("not expected")
            said = "The installer met something it was not made for."
        self.person.error(said)
        if self.record.exists():
            self.person.say(self.state())
        else:
            self.forget()
            self.person.say(ENDING)
        return 1


class Terminal:
    """The person at this Mac's own screen."""
    def __init__(self):
        import util
        self.u, self.last = util, 0

    def say(self, text):
        self.u.p_message(text)

    def error(self, text):
        self.u.p_error(text)

    def show(self, lines):
        for line in lines:
            self.u.p_plain(line)

    def tell(self, done, total):
        if time.time() - self.last > 0.5 or done == total:
            self.last = time.time()
            print(f"\r  {done / total * 100:5.1f}%", end="\n" if done == total else "", flush=True)

    @staticmethod
    def wait(text):
        return lisa_wait.Wait(text)

    def ask(self, question):
        """The answer typed after the question: a key pressed in a quiet
        minute before it is not one."""
        if sys.stdin.isatty():
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        return self.u.input_prompt(question)

    def yes(self, question):
        return self.ask(question + " (yes/no) ").strip().lower() in ("y", "yes")

    def size(self, least, most):
        low, high = -(-least // GB), most // GB
        if low > high:  # room for Lisa and no whole gigabyte to choose
            return least
        while True:
            said = self.ask(f"How many GB for Lisa, {low} to {high}? [{high}] ").strip() or str(high)
            if said.isdigit() and low <= int(said) <= high:
                return int(said) * GB
            self.say(f"Type a whole number from {low} to {high}.")


def closed(number, frame):
    """The Terminal window was closed: end as Ctrl-C does, letting go of what is held."""
    signal.signal(number, signal.SIG_IGN)
    raise KeyboardInterrupt


if __name__ == "__main__":
    for number in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(number, closed)
    logging.basicConfig(level=logging.DEBUG, filename="installer.log", filemode="w",
                        format="%(asctime)s %(levelname)-8s %(message)s")
    sys.exit(Program(Terminal()).run(sys.argv[1:]))
