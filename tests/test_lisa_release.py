# SPDX-License-Identifier: MIT
import hashlib, io, json, os, pathlib, sys, tempfile, unittest, urllib.error
sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "src")]
import lisa_release
from lisa_release import keep, metadata, provenance
from lisa_signed import NotSigned
from ed25519_sign import envelope
from test_lisa_signed import NOW, Release

class Answer(io.BytesIO):
    status = 200

class Host:
    def __init__(self, files): self.files, self.asked, self.stop, self.ranges, self.off = files, [], [], True, 0
    def __call__(self, url, start=0):
        self.asked.append((url, start)); name = url.split("/base/")[1]
        if name not in self.files: raise urllib.error.HTTPError(url, 404, "no", {}, None)
        if isinstance(self.files[name], Exception): raise self.files[name]
        body = self.files[name][start if self.ranges else 0:]
        answer = Answer(body[:self.stop.pop(0)] if self.stop else body); answer.status = 206 if start and self.ranges else 200
        answer.headers = {"Content-Range": f"bytes {start + self.off}-9/9"} if answer.status == 206 else {}
        return answer

def release(words=b'{"macInstaller": {}}', name="lisa.provenance.json", kind="provenance"):
    r = Release(); r.targets["targets"] = {name: {"length": len(words), "hashes": {"sha256": hashlib.sha256(words).hexdigest()}, "custom": {"kind": kind}}}
    files = {"metadata/" + n: raw for n, raw in r.files().items()}; files["targets/" + name] = words
    return Host(files), envelope(r.root, *r.roots[:2])

class Words(unittest.TestCase):
    def test_the_words_are_the_signed_ones(self):
        host, root = release(); body, words = provenance("https://x/base", root, NOW, host)
        self.assertEqual((body["releaseId"], words), ("2026.12.28.1", {"macInstaller": {}}))

    def test_changed_words_are_refused(self):
        host, root = release(); host.files["targets/lisa.provenance.json"] = b'{"macInstaller": {"x":1}}'
        with self.assertRaises(NotSigned): provenance("https://x/base", root, NOW, host)
        for words in (b'{"macInstaller": {}, "macInstaller": {"x": 1}}', b'{"a": NaN}', b'[]', b'{'):
            host, root = release(words)
            with self.assertRaises(NotSigned): provenance("https://x/base", root, NOW, host)
        for kw in (dict(kind="image"), dict(name="../x")):
            host, root = release(**kw)
            with self.assertRaises(NotSigned): provenance("https://x/base", root, NOW, host)

    def test_a_target_without_a_kind_is_no_provenance(self):
        r = Release(); r.targets["targets"] = {"x": {"length": 1, "hashes": {}}, "y": {"custom": 3}}
        host = Host({"metadata/" + n: raw for n, raw in r.files().items()})
        with self.assertRaises(NotSigned): provenance("https://x/base", envelope(r.root, *r.roots[:2]), NOW, host)

    def test_it_gives_its_own_name(self):
        self.assertEqual(lisa_release.request("https://x/a", 5).header_items(), [("User-agent", "Lisa-Installer/1"), ("Range", "bytes=5-")])
        self.assertEqual(lisa_release.request("https://x/a").header_items(), [("User-agent", "Lisa-Installer/1")])

    def test_only_https_is_followed(self):
        go = lisa_release.OnlyHttps().redirect_request
        request = lisa_release.urllib.request.Request("https://x/a")
        with self.assertRaises(urllib.error.HTTPError): go(request, None, 302, "Found", {}, "http://x/a")
        self.assertEqual(go(request, None, 302, "Found", {}, "https://y/a").full_url, "https://y/a")

    def test_a_server_in_trouble_is_not_an_absent_file(self):
        host, root = release(); host.files["metadata/root.2.json"] = urllib.error.HTTPError("u", 503, "busy", {}, None)
        with self.assertRaises(urllib.error.HTTPError): provenance("https://x/base", root, NOW, host)
        self.assertIsNone(metadata("https://x/base", host)("root.9.json"))

class Keep(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup); self.path = os.path.join(self.dir.name, "p")
        self.data = bytes(range(256)) * 9000; self.host = Host({"p": self.data})
    def get(self, **kw): keep("https://x/base/p", self.path, len(self.data), hashlib.sha256(self.data).hexdigest(), fetch=self.host, wait=lambda s: None, **kw)

    def test_a_stopped_download_goes_on(self):
        for self.host.ranges in (True, False):
            self.host.stop, self.host.asked = [1000, 50], []; self.get()
            self.assertEqual(pathlib.Path(self.path).read_bytes(), self.data); self.assertEqual(self.host.asked[1][1], 1000)
            self.get(); self.assertEqual(len(self.host.asked), 3); os.unlink(self.path)

    def test_a_wrong_file_is_not_kept(self):
        self.host.files["p"] = self.data[:-1] + b"X"
        with self.assertRaises(NotSigned): self.get()
        self.assertEqual(os.listdir(self.dir.name), [])
        self.host.files["p"] = self.data; self.get()
        with open(self.path, "ab") as f: f.write(b"x")
        self.get(); self.assertEqual(pathlib.Path(self.path).read_bytes(), self.data)  # a spoiled one is fetched again

    def test_an_answer_for_another_place_is_not_joined(self):
        self.host.stop, self.host.off = [1000], 5
        with self.assertRaises(OSError): self.get(tries=3)

    def test_a_network_that_is_gone_is_said(self):
        self.host.files["p"] = OSError("down")
        with self.assertRaises(OSError): self.get(tries=3)
        self.assertEqual(len(self.host.asked), 3)

if __name__ == "__main__":
    unittest.main()
