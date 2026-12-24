# SPDX-License-Identifier: MIT
"""Lisa's package names its files and no folder (assembly tools/release/mac_package.py)."""
import contextlib, io, pathlib, sys, tempfile, unittest, zipfile
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
from util import PackageInstaller


class ExtractTree(unittest.TestCase):
    def test_a_file_brings_its_folder(self):
        # 2026-12-24, the first whole install on a disk image stopped at EFI/BOOT/BOOTAA64.EFI.
        for folders in (False, True):
            with self.subTest(folders=folders), tempfile.TemporaryDirectory() as at, contextlib.redirect_stdout(io.StringIO()):
                at = pathlib.Path(at)
                (at / "esp").mkdir()
                with zipfile.ZipFile(at / "p.zip", "w") as z:
                    if folders:
                        z.mkdir("esp/EFI/BOOT")
                    z.writestr("esp/EFI/BOOT/BOOTAA64.EFI", b"starter")
                    z.writestr("esp/m1n1/boot.bin", b"stage")
                    z.writestr("boot.img", b"not of the tree")
                installer = PackageInstaller()
                installer.ucache = None
                installer.pkg, installer.path, installer.flush_progress = zipfile.ZipFile(at / "p.zip"), lambda p: p, lambda: None
                installer.extract_tree("esp", str(at / "esp"))
                installer.pkg.close()
                found = {str(p.relative_to(at / "esp")): p.read_bytes() for p in (at / "esp").rglob("*") if p.is_file()}
                self.assertEqual(found, {"EFI/BOOT/BOOTAA64.EFI": b"starter", "m1n1/boot.bin": b"stage"})


if __name__ == "__main__":
    unittest.main()
