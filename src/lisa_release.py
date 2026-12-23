# SPDX-License-Identifier: MIT
"""The signed release this Mac may install, and its files kept on the disk."""
import hashlib, json, os, time, urllib.error, urllib.request

from lisa_signed import NotSigned, verify_release

LINEAGE = ("development", "mx", "desktop")
ORIGIN = "https://releases.lisaos.dev/channel/v1/" + "/".join(LINEAGE)
METADATA_LIMIT = 4 << 20
CHUNK = 1 << 20


def fetch(url, start=0):
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-"} if start else {})
    return urllib.request.urlopen(request, timeout=60)


def metadata(base, fetch=fetch):
    """A reader for verify_release: None is a file that is not there, and
    anything else that goes wrong is said, never taken for an absent root."""
    def read(name):
        try:
            with fetch(f"{base}/metadata/{name}") as answer:
                return answer.read(METADATA_LIMIT)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise
    return read


def provenance(base, root, now, fetch=fetch):
    """The release's own words, by the digest its signed targets give."""
    body = verify_release(root, metadata(base, fetch), LINEAGE, now)
    rows = [(n, t) for n, t in body["targets"].items() if t["custom"]["kind"] == "provenance"]
    if len(rows) != 1 or "/" in rows[0][0]:
        raise NotSigned("the release names no provenance")
    name, target = rows[0]
    with fetch(f"{base}/targets/{name}") as answer:
        raw = answer.read(METADATA_LIMIT)
    if len(raw) != target["length"] or hashlib.sha256(raw).hexdigest() != target["hashes"]["sha256"]:
        raise NotSigned(f"{name} is not the file that was signed")
    return body, json.loads(raw)


def check(path, length, sha256):
    try:
        with open(path, "rb") as f:
            right = os.fstat(f.fileno()).st_size == length and hashlib.file_digest(f, "sha256").hexdigest() == sha256
    except OSError as error:
        raise NotSigned(f"{path}: {error.strerror}")
    if not right:
        raise NotSigned(f"{path} is not the file that was signed")


def keep(url, path, length, sha256, tell=lambda done, total: None, fetch=fetch, tries=8, wait=time.sleep):
    """The whole file on this disk, right to its last byte, or NotSigned.
    A download that stops goes on from where it was."""
    if os.path.exists(path):
        return check(path, length, sha256)
    part, tried = path + ".part", 0
    while (have := os.path.getsize(part) if os.path.exists(part) else 0) < length:
        try:
            with fetch(url, have) as answer:
                if have and answer.status != 206:
                    have = 0
                with open(part, "ab" if have else "wb") as f:
                    while have < length and (block := answer.read(min(CHUNK, length - have))):
                        f.write(block)
                        have += len(block)
                        tell(have, length)
            if have < length:
                raise OSError("the connection ended early")
        except OSError:
            tried += 1
            if tried == tries:
                raise
            wait(min(2 ** tried, 30))
    try:
        check(part, length, sha256)
    except NotSigned:
        os.unlink(part)  # a wrong file is never continued
        raise
    os.replace(part, path)
