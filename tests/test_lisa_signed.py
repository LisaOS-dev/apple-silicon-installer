# SPDX-License-Identifier: MIT
"""The release's signatures are checked before anything it names is believed
(docs /system/install, M1 Macs)."""
import copy, hashlib, json, pathlib, sys, unittest
sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "src")]
import lisa_signed
from lisa_signed import NotSigned, verify_release
from ed25519_sign import Key, envelope

DATA = pathlib.Path(__file__).parent / "data"
NOW = 1_800_000_000
LINEAGE = ("development", "mx", "desktop")

class Release:
    """A whole signed release under throwaway keys, each part replaceable."""
    def __init__(self):
        self.roots = [Key(f"root{i}") for i in range(3)]
        self.t, self.s, self.ts = Key("targets"), Key("snapshot"), Key("timestamp")
        self.root = self.root_body(1)
        self.targets = dict(self.common("targets", 7, 60 * 86400), channel="development", architecture="mx",
                            edition="desktop", releaseId="2026.12.28.1", releaseSequence=1,
                            targets={"lisa.zip": {"length": 3, "hashes": {"sha256": hashlib.sha256(b"abc").hexdigest()}}})
        self.snapshot_body = self.common("snapshot", 7, 30 * 86400)
        self.timestamp_body = self.common("timestamp", 9, 6 * 86400)
        self.signers = {"targets": [self.t], "snapshot": [self.s], "timestamp": [self.ts]}
        self.rotations = {}

    def common(self, kind, version, life):
        return {"_type": kind, "specVersion": "1.0", "version": version, "issuedAt": NOW - 100, "expires": NOW - 100 + life}

    def root_body(self, version, roots=None):
        roots = roots or self.roots
        keys = [*roots, self.t, self.s, self.ts]
        return dict(self.common("root", version, 365 * 86400), keys={k.id: k.record() for k in keys},
                    roles={"root": {"keyids": [k.id for k in roots], "threshold": 2},
                           "targets": {"keyids": [self.t.id], "threshold": 1},
                           "snapshot": {"keyids": [self.s.id], "threshold": 1},
                           "timestamp": {"keyids": [self.ts.id], "threshold": 1}},
                    channels=["development"], architectures=["mx"], editions=["desktop", "server"],
                    requiredTargetKinds=[], maxTimestampLifetime=7 * 86400)

    @staticmethod
    def described(raw, version):
        return {"version": version, "length": len(raw), "hashes": {"sha256": hashlib.sha256(raw).hexdigest()}}

    def files(self):
        targets = envelope(self.targets, *self.signers["targets"])
        self.snapshot_body.setdefault("meta", {"targets.json": self.described(targets, self.targets["version"])})
        snapshot = envelope(self.snapshot_body, *self.signers["snapshot"])
        self.timestamp_body.setdefault("meta", {"snapshot.json": self.described(snapshot, self.snapshot_body["version"])})
        return {"targets.json": targets, "snapshot.json": snapshot,
                "timestamp.json": envelope(self.timestamp_body, *self.signers["timestamp"]), **self.rotations}

    def verify(self, files=None, root=None, now=NOW):
        files = self.files() if files is None else files
        return verify_release(root or envelope(self.root, *self.roots[:2]), files.get, LINEAGE, now)

class Signed(unittest.TestCase):
    def refused(self, release, text, **kw):
        with self.assertRaises(NotSigned) as caught:
            release.verify(**kw)
        self.assertIn(text, caught.exception.detail)
        self.assertEqual(str(caught.exception), lisa_signed.REFUSAL)

    def test_a_whole_release_is_believed(self):
        self.assertEqual(Release().verify()["releaseId"], "2026.12.28.1")

    def test_the_published_server_release_is_believed(self):
        files = {p.name: p.read_bytes() for p in DATA.glob("*.json")}
        body = verify_release(files["trusted-root.json"], files.get, ("development", "mx", "server"), 1_798_100_000)
        self.assertEqual(body["releaseSequence"], 40)

    def test_rfc_8032_vectors(self):
        for public, message, sig in (
            ("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
             "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
            ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
             "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")):
            public, message, sig = map(bytes.fromhex, (public, message, sig))
            self.assertTrue(lisa_signed.ed25519_verify(public, message, sig))
            self.assertFalse(lisa_signed.ed25519_verify(public, message + b"x", sig))
            self.assertFalse(lisa_signed.ed25519_verify(public, message, sig[:32] + bytes(32)))
            s = int.from_bytes(sig[32:], "little") + lisa_signed.L
            self.assertFalse(lisa_signed.ed25519_verify(public, message, sig[:32] + s.to_bytes(32, "little")))

    def test_a_changed_package_digest_is_refused(self):
        r = Release(); files = r.files()
        body = json.loads(files["targets.json"]); body["signed"]["targets"]["lisa.zip"]["length"] = 4
        files["targets.json"] = lisa_signed.canonical(body)
        self.refused(r, "targets.json", files=files)

    def test_each_role_needs_its_own_key(self):
        for role in ("targets", "snapshot", "timestamp"):
            with self.subTest(role):
                r = Release(); r.signers[role] = [Key("stranger")]; self.refused(r, role)
                r = Release(); r.signers[role] = [r.roots[0]]; self.refused(r, role)
                r = Release(); r.signers[role] = []; self.refused(r, role)

    def test_one_signature_given_twice_is_one(self):
        r = Release(); self.refused(r, "root", root=envelope(r.root, r.roots[0], r.roots[0]))
        self.refused(r, "root", root=envelope(r.root, r.roots[0]))

    def test_expired_or_early_metadata_is_refused(self):
        for role, body in (("targets", "targets"), ("snapshot", "snapshot_body"), ("timestamp", "timestamp_body")):
            with self.subTest(role):
                r = Release(); getattr(r, body)["expires"] = NOW; self.refused(r, role)
                r = Release(); getattr(r, body)["issuedAt"] = NOW + 1; self.refused(r, role)
        r = Release(); r.timestamp_body["expires"] = NOW + 30 * 86400; self.refused(r, "lifetime")

    def test_another_lineage_is_refused(self):
        for key, value in (("channel", "stable"), ("architecture", "x86_64"), ("edition", "server")):
            with self.subTest(key):
                r = Release(); r.targets[key] = value; self.refused(r, key)

    def test_a_replayed_part_is_refused(self):
        r = Release(); r.snapshot_body["meta"] = {"targets.json": r.described(b"x", 7)}; self.refused(r, "targets.json")
        r = Release(); r.files(); r.targets["version"] = 6; r.snapshot_body.pop("meta"); r.timestamp_body.pop("meta")
        files = r.files(); snapshot = json.loads(files["snapshot.json"])["signed"]
        snapshot["meta"]["targets.json"]["version"] = 7
        r.snapshot_body = snapshot; r.timestamp_body.pop("meta"); self.refused(r, "version")

    def test_the_root_moves_only_by_both_thresholds_and_one_at_a_time(self):
        r = Release(); new = [Key(f"new{i}") for i in range(3)]
        body = r.root_body(2, new)
        r.rotations = {"root.2.json": envelope(body, *r.roots[:2], *new[:2])}
        self.assertEqual(r.verify()["releaseId"], "2026.12.28.1")
        r.rotations = {"root.2.json": envelope(body, *new[:2])}; self.refused(r, "root.2.json")
        r.rotations = {"root.2.json": envelope(body, *r.roots[:2])}; self.refused(r, "root.2.json")
        r.rotations = {"root.2.json": envelope(r.root_body(3), *r.roots[:2])}; self.refused(r, "version")

    def test_a_key_must_be_its_own_digest(self):
        r = Release(); body = copy.deepcopy(r.root)
        body["keys"][r.t.id] = Key("stranger").record()
        self.refused(r, "key", root=envelope(body, *r.roots[:2]))

    def test_a_missing_or_malformed_file_is_refused_in_the_same_sentence(self):
        for name in ("targets.json", "snapshot.json", "timestamp.json"):
            for value in (None, b"", b"[]", b"{", b'{"signed": 1, "signatures": []}', b"\xff"):
                with self.subTest(name=name, value=value):
                    r = Release(); files = r.files(); files[name] = value; self.refused(r, name.split(".")[0], files=files)

class OneMeaning(unittest.TestCase):
    def test_a_key_said_twice_and_a_number_that_is_none_are_refused(self):
        import lisa_signed
        for raw in (b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a": Infinity}', b"\xff"):
            with self.assertRaises(ValueError): lisa_signed.read_json(raw)
        self.assertEqual(lisa_signed.read_json(b'{"a": [1]}'), {"a": [1]})

if __name__ == "__main__":
    unittest.main()
