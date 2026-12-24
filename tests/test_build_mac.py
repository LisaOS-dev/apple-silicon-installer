# SPDX-License-Identifier: MIT
import gzip, io, pathlib, sys, tarfile, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "scripts"))
import build_mac

def odc(*rows):
    out = b""
    for name, mode, body in (*rows, ("TRAILER!!!", 0, b"")):
        n = name.encode() + b"\0"; out += b"070707" + b"0" * 12 + b"%06o" % mode + b"0" * 35 + b"%06o" % len(n) + b"%011o" % len(body) + n + body
    return out

class Build(unittest.TestCase):
    def test_apples_archive_is_read_whole(self):
        rows = [("./a", 0o100755, b"x" * 9), ("./b", 0o120755, b"a")]
        self.assertEqual(list(build_mac.cpio(odc(*rows))), rows)
        with self.assertRaises(SystemExit): list(build_mac.cpio(odc(*rows)[:-90]))

    def test_what_macos_kept_beside_a_file_stays_out(self):
        # 24 Dec 2026, the first M1 iMac: venv met `._activate` and said "invalid start byte" to the person.
        from unittest import mock
        rows = [("./Versions/3.13/lib/venv/activate", 0o100644, b"a"), ("./Versions/3.13/lib/venv/._activate", 0o100644, b"\0\5\x16\7\xa3"), ("./Versions/3.13/lib/_x.py", 0o100644, b"x")]
        with mock.patch.object(build_mac.subprocess, "run", return_value=mock.Mock(stdout=gzip.compress(odc(*rows)))):
            names = [name.rsplit("/", 1)[1] for name, _, _ in build_mac.framework("p.pkg")]
        self.assertEqual(names, ["activate", "_x.py"])

    def test_another_part_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "p.whl").write_bytes(b"other")
            with self.assertRaises(SystemExit): build_mac.part("wheel", "https://x/p.whl", "a" * 64, pathlib.Path(d))

    def test_the_same_files_are_the_same_bytes(self):
        files = {"b": (0o644, b"1", False), "a": (0o755, b"b", True)}; raw = build_mac.archive(files)
        self.assertEqual(raw, build_mac.archive(dict(reversed(files.items()))))
        with tarfile.open(fileobj=io.BytesIO(raw)) as t: self.assertEqual([(m.name, m.issym(), m.uid) for m in t], [("a", True, 0), ("b", False, 0)])

class Root(unittest.TestCase):
    def test_a_wrong_root_is_never_carried(self):
        import types
        real = pathlib.Path(__file__).parent / "data"; roots = sorted(real.glob("*root*")); self.assertTrue(roots)
        with tempfile.TemporaryDirectory() as d:
            other = pathlib.Path(d) / "root.json"
            for raw in (b"{}", roots[0].read_bytes()[:-20]):
                other.write_bytes(raw)
                with self.assertRaises(SystemExit): build_mac.contents(types.SimpleNamespace(root=other))

if __name__ == "__main__":
    unittest.main()
