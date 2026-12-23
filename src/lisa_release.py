# SPDX-License-Identifier: MIT
"""The signed release this Mac may install, and its files kept on the disk."""
import hashlib, os, time, urllib.error, urllib.request

from lisa_signed import NotSigned, read_json, verify_release

LINEAGE = ("development", "mx", "desktop")
ORIGIN = "https://releases.lisaos.dev/channel/v1/" + "/".join(LINEAGE)
METADATA_LIMIT = 4 << 20
CHUNK = 1 << 20


class OnlyHttps(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "sent away from https", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, start=0):
    # The host answers Python's own name with 403 (measured 2026-12-23).
    headers = {"User-Agent": "Lisa-Installer/1", **({"Range": f"bytes={start}-"} if start else {})}
    return urllib.request.Request(url, headers=headers)


def fetch(url, start=0):
    return urllib.request.build_opener(OnlyHttps).open(request(url, start), timeout=60)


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
    try:
        rows = [(n, t) for n, t in body["targets"].items() if t["custom"]["kind"] == "provenance"]
        rows = [(n, t["length"], t["hashes"]["sha256"]) for n, t in rows]
    except (KeyError, TypeError) as error:
        raise NotSigned(f"targets.json is malformed: {error!r}")
    if len(rows) != 1 or "/" in rows[0][0]:
        raise NotSigned("the release names no provenance")
    name, length, sha256 = rows[0]
    with fetch(f"{base}/targets/{name}") as answer:
        raw = answer.read(METADATA_LIMIT)
    if len(raw) != length or hashlib.sha256(raw).hexdigest() != sha256:
        raise NotSigned(f"{name} is not the file that was signed")
    try:
        words = read_json(raw)
    except ValueError as error:
        raise NotSigned(f"{name} is malformed: {error}")
    if not isinstance(words, dict):
        raise NotSigned(f"{name} is malformed")
    return body, words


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
        try:
            return check(path, length, sha256)
        except NotSigned:
            os.unlink(path)  # spoiled on this disk since; it is fetched again
    part, tried = path + ".part", 0
    while (have := os.path.getsize(part) if os.path.exists(part) else 0) < length:
        try:
            with fetch(url, have) as answer:
                if have and answer.status != 206:
                    have = 0
                if have and not (answer.headers.get("Content-Range") or "").startswith(f"bytes {have}-"):
                    raise OSError("the answer is for another part of the file")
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
