# SPDX-License-Identifier: MIT
"""What goes into the partitions, by upstream's own installers for the stub
and the system, fed from files already kept and checked on this disk."""
import copy, json, logging, os, shutil, subprocess, unicodedata, zipfile

import asahi_firmware.core
import lisa_last_step, lisa_stage, main, osinstall, stub
from lisa_mac import HEAD, mark
from lisa_preflight import Refused
from lisa_signed import NotSigned

NAME = "Lisa"
TRIES = 3


class Contents(main.InstallerMain):
    """Upstream's menu is not used: only its boot steps are."""

    def __init__(self, sysinfo, dutil, osinfo, cur_os, template, package, restore, stage):
        self.stage = stage
        self.expert, self.credentials_validated = False, False
        self.sysinfo, self.dutil, self.osinfo, self.cur_os = sysinfo, dutil, osinfo, cur_os
        self.template, self.package, self.restore = template, package, restore
        self.ins = self.osins = self.part = None

    def _startup(self, mac, row, seen):
        """The startup volume, judged right before each use: loading the files
        and typing a password take as long as they take."""
        self.part = mac.judged(row, seen[row["uuid"]])
        self.part.label = NAME  # until now it carried the install's own
        self.ins.check_volume(self.part)  # its volumes were made with it (lisa_flow)

    def write(self, mac, created, record, seen):
        self.ins = stub.StubInstaller(self.sysinfo, self.dutil, self.osinfo)
        apple = copy.copy(next(i for i in main.IPSW_VERSIONS if i.version == self.restore["version"]))
        apple.url = self.restore["path"]
        self.ins.load_ipsw(apple)
        self._startup(mac, created[0], seen)
        self.ins.install_files(self.cur_os)

        self.osins = self.system()
        self.osins.pkg = zipfile.ZipFile(self.package)  # kept and checked; load_package only knows its own folder
        # The startup files took minutes: each partition is looked at once more.
        self.osins.part_info = [mac.judged(row, seen[row["uuid"]]) for row in created[1:]]
        for part, info in zip(self.template["partitions"], self.osins.part_info, strict=True):
            if part["type"] == "EFI":
                self.osins.efi_part = info
            if part.get("format") == "fat":
                self._fat(part, info, self.volume_id(part, record["install"]))
        mac.screen.start("Collecting this Mac's firmware")
        firmware = asahi_firmware.core.FWPackage(self._empty("vendorfw"))
        self.ins.collect_firmware(firmware)
        firmware.close()
        self.osins.firmware_package = firmware
        mac.screen.start("Copying Lisa")
        self.osins.install(self.ins)
        mac.screen.start("Finishing the copy")
        for target in self.osins.idata_targets:
            self.ins.collect_installer_data(target)
        efi, = [row for row in created if row["type"] == "EFI"]
        fat, = [part for part in self.template["partitions"] if part["type"] == "EFI"]
        number = self.volume_id(fat, record["install"])
        self.osins.efi_part = mac.judged(efi, f"fat {number:08x}")
        lisa_stage.install(self.dutil.mount(self.osins.efi_part.name), self.stage)
        self._copy_of_the_record(record)
        os.sync()

    def system(self):
        """Upstream's installer for the system. It reads a size as text."""
        parts = [dict(part, size=f"{part['size']}B") for part in self.template["partitions"]]
        return osinstall.OSInstaller(self.dutil, None, dict(self.template, package=self.package, partitions=parts))

    @staticmethod
    def _empty(folder):
        if os.path.exists(folder):
            shutil.rmtree(folder)
        os.makedirs(folder)
        return folder

    @staticmethod
    def volume_id(part, install):
        """The FAT number: the package's, or one of this install's own."""
        return int(part["volume_id"], 0) if "volume_id" in part else int(install.replace("-", "")[:8], 16)

    def marks(self, created, install):
        """What each partition begins with once `write` has filled it."""
        found = {}
        with zipfile.ZipFile(self.package) as kept:
            for part, row in zip(self.template["partitions"], created[1:], strict=True):
                if part.get("format") == "fat":
                    found[row["uuid"]] = f"fat {self.volume_id(part, install):08x}"
                else:
                    try:
                        with kept.open(part["image"]) as image:
                            head = image.read(HEAD)
                    except KeyError as error:
                        raise NotSigned(f"the package has no image for {part.get('name')}: {error}")
                    if len(head) < HEAD:
                        raise NotSigned(f"{part['image']} is too short to be a filesystem")
                    found[row["uuid"]] = mark(head)
        return found

    @staticmethod
    def _fat(part, info, number):
        label = unicodedata.normalize("NFKD", part["name"]).encode("ascii", "ignore").decode()[:11]
        subprocess.run(["newfs_msdos", "-F", "32", "-v", label, "-I", str(number), f"/dev/r{info.name}"],
                       check=True, stdout=subprocess.PIPE)

    def _copy_of_the_record(self, record):
        folder = os.path.join(self.dutil.mount(self.osins.efi_part.name), "lisa")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "install.json"), "w") as f:
            json.dump({k: record[k] for k in ("install", "created")}, f, indent=1)

    def choose_start(self, mac, created, seen):
        self.ins = self.ins or stub.StubInstaller(self.sysinfo, self.dutil, self.osinfo)
        self.screen = mac.screen
        def check_start():
            with mac.screen.over():
                self._startup(mac, created[0], seen)
                self.ins.get_paths()
                efi, = [row for row in created if row["type"] == "EFI"]
                partition = mac.judged(efi, seen[efi["uuid"]])
                lisa_stage.verify(self.dutil.mount(partition.name), self.stage)
                lisa_stage.verify_boot_object(self.ins.boot_obj_path, efi["uuid"])

        self.before_bless = check_start
        self.screen.start("Checking what was copied")
        self.before_bless()
        self.ins.prepare_for_bless()
        self.bless()
        self.ins.prepare_for_step2()

    def bless(self):
        """Upstream's, in a person's words. macOS lets only an owner of the
        disk choose what the Mac starts."""
        self.screen.say("One more password: macOS lets only you choose what this Mac starts.")
        for left in range(TRIES - 1, -1, -1):
            password = self.screen.password(f"macOS password for {self.sysinfo.login_user}")
            self.screen.start("Making Lisa what this Mac starts")
            code, reason = self._choose(password)
            if code and password.strip() != password:
                # Apple's bug: a space at either end is lost on the way in.
                self.screen.error("macOS did not take it, perhaps for the space at its end. It asks for it itself now.")
                code, reason = self._choose()
            if not code:
                return self.screen.done()
            if left:
                self.screen.error(f"{reason} Try again, or press Ctrl-C to stop.")
        end = Refused(f"macOS refused {TRIES} times to make Lisa what this Mac starts.", "Restart this Mac first.")
        end.detail = f"bless: exit {code}, {TRIES} times"
        raise end

    def _choose(self, password=None):
        """One try, on the volume as it is found now: macOS may have numbered
        its disks anew while the password was typed. What the tool says may
        hold what it was given, so it is read here and never kept."""
        self.before_bless()
        choose = ["bless", "--setBoot", "--device", "/dev/" + self.ins.osi.sys_volume, "--user", self.sysinfo.login_user]
        given = {} if password is None else dict(input=password.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            subprocess.run(choose + ["--stdinpass"] * bool(given), check=True, **given)
            return 0, ""
        except subprocess.CalledProcessError as error:
            code, said = error.returncode, (error.output or b"").lower()
        typed = any(word in said for word in (b"password", b"authenticat", b"credential"))
        logging.error(f"bless: exit {code}, {'the password' if typed else 'no word of the password'}")
        return code, ("The password was not right." if typed else
                      "That did not work. The password may have been mistyped, but macOS did not say it was the password.")

    def last_step(self, screen):
        """The hold of the power button, which only the person can do."""
        lisa_last_step.say(screen, NAME, self.input, lambda: subprocess.run(["shutdown", "-h", "now"], check=True))
