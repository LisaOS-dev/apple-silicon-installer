# SPDX-License-Identifier: MIT
"""What goes into the partitions, by upstream's own installers for the stub
and the system, fed from files already kept and checked on this disk."""
import copy, json, os, shutil, subprocess, unicodedata, zipfile

import asahi_firmware.core
import main, osinstall, stub

NAME = "Lisa"


class Contents(main.InstallerMain):
    """Upstream's menu is not used: only its boot steps are."""

    def __init__(self, sysinfo, dutil, osinfo, cur_os, template, package, restore):
        self.expert, self.credentials_validated = False, False
        self.sysinfo, self.dutil, self.osinfo, self.cur_os = sysinfo, dutil, osinfo, cur_os
        self.template, self.package, self.restore = template, package, restore
        self.ins = self.osins = self.part = None

    def _stub(self, mac, created):
        self.part = mac.part(created[0]["uuid"])
        self.part.label = NAME  # until now it carried the install's own
        self.ins = stub.StubInstaller(self.sysinfo, self.dutil, self.osinfo)

    def write(self, mac, created, record):
        self._stub(mac, created)
        apple = copy.copy(next(i for i in main.IPSW_VERSIONS if i.version == self.restore["version"]))
        apple.url = self.restore["path"]
        self.ins.load_ipsw(apple)
        self.ins.prepare_volume(self.part)
        self.ins.check_volume()
        self.ins.install_files(self.cur_os)

        self.osins = osinstall.OSInstaller(self.dutil, None, dict(self.template, package=self.package))
        self.osins.pkg = zipfile.ZipFile(self.package)  # kept and checked; load_package only knows its own folder
        self.osins.part_info = [mac.part(row["uuid"]) for row in created[1:]]
        for part, info in zip(self.template["partitions"], self.osins.part_info, strict=True):
            if part["type"] == "EFI":
                self.osins.efi_part = info
            if part.get("format") == "fat":
                self._fat(part, info)
        firmware = asahi_firmware.core.FWPackage(self._empty("vendorfw"))
        self.ins.collect_firmware(firmware)
        firmware.close()
        self.osins.firmware_package = firmware
        self.osins.install(self.ins)
        for target in self.osins.idata_targets:
            self.ins.collect_installer_data(target)
        self._copy_of_the_record(record)
        os.sync()

    @staticmethod
    def _empty(folder):
        if os.path.exists(folder):
            shutil.rmtree(folder)
        os.makedirs(folder)
        return folder

    @staticmethod
    def _fat(part, info):
        label = unicodedata.normalize("NFKD", part["name"]).encode("ascii", "ignore").decode()[:11]
        volume = ["-I", part["volume_id"]] if "volume_id" in part else []
        subprocess.run(["newfs_msdos", "-F", "32", "-v", label, *volume, f"/dev/r{info.name}"],
                       check=True, stdout=subprocess.PIPE)

    def _copy_of_the_record(self, record):
        folder = os.path.join(self.dutil.mount(self.osins.efi_part.name), "lisa")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "install.json"), "w") as f:
            json.dump({k: record[k] for k in ("install", "created")}, f, indent=1)

    def choose_start(self, mac, created):
        if self.ins is None or self.ins.part is None:
            self._stub(mac, created)
            self.ins.check_volume(self.part)
            self.ins.get_paths()
        self.ins.prepare_for_bless()
        self.bless()
        self.ins.prepare_for_step2()

    def last_step(self):
        """The hold of the power button, which only the person can do."""
        self.step2_indirect(report=False)
