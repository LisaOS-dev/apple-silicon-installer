# SPDX-License-Identifier: MIT
"""A Lisa release's signed metadata, checked with nothing but Python's own
library: the installer runs on a Mac that has no key tool it can rely on.

The chain is the one every Lisa machine checks (docs /system/release): the
trusted root the installer carries, any newer root by both thresholds, then
timestamp, snapshot and targets, each by its own role's key, dated, and named
by length and sha256 in the one before it.
"""
import base64, hashlib, json

REFUSAL = ("The download does not match what the Lisa release authority signed. "
           "No partitions were changed.")
DER_PREFIX = bytes.fromhex("302a300506032b6570032100")
P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P


class NotSigned(Exception):
    def __init__(self, detail):
        super().__init__(REFUSAL)
        self.detail = detail


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode()


def _x(y, sign):
    if y >= P:
        return None
    square = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    x = pow(square, (P + 3) // 8, P)
    if (x * x - square) % P:
        x = x * pow(2, (P - 1) // 4, P) % P
    if (x * x - square) % P or (x == 0 and sign):
        return None
    return P - x if x & 1 != sign else x


_BY = 4 * pow(5, P - 2, P) % P
_BX = _x(_BY, 0)
B = (_BX, _BY, 1, _BX * _BY % P)


def _add(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % P
    b = (p[1] + p[0]) * (q[1] + q[0]) % P
    c = 2 * p[3] * q[3] * D % P
    d = 2 * p[2] * q[2] % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % P, g * h % P, f * g % P, e * h % P


def _mul(n, p):
    q = (0, 1, 1, 0)
    while n:
        if n & 1:
            q = _add(q, p)
        p = _add(p, p)
        n >>= 1
    return q


def _compress(p):
    z = pow(p[2], P - 2, P)
    x, y = p[0] * z % P, p[1] * z % P
    return (y | (x & 1) << 255).to_bytes(32, "little")


def _point(raw):
    n = int.from_bytes(raw, "little")
    y, sign = n & ((1 << 255) - 1), n >> 255
    x = _x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


def ed25519_verify(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    s = int.from_bytes(signature[32:], "little")
    a, r = _point(public), _point(signature[:32])
    if s >= L or a is None or r is None:
        return False
    # A key of small order signs anything for anyone; none is accepted.
    if _compress(_mul(8, a)) == _compress((0, 1, 1, 0)):
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % L
    return _compress(_mul(s, B)) == _compress(_add(r, _mul(k, a)))


def _need(ok, detail):
    if not ok:
        raise NotSigned(detail)


def _b64(text, label):
    try:
        raw = base64.b64decode(text, validate=True)
    except (TypeError, ValueError):
        raise NotSigned(f"{label} is not base64")
    _need(base64.b64encode(raw).decode() == text, f"{label} is not canonical base64")
    return raw


def _whole(value, least=0):
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


def _once(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("a key is said twice")
    return value


def _no_number(text):
    raise ValueError(f"{text} is no number")


def read_json(raw):
    """JSON with one meaning, or ValueError."""
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_once, parse_constant=_no_number)


def _envelope(raw, kind, name):
    """The signed body and its signatures, shaped, dated by itself and not yet believed."""
    try:
        value = read_json(raw)
        signed, signatures = value["signed"], value["signatures"]
        _need(set(value) == {"signed", "signatures"} and isinstance(signatures, list)
              and signed["_type"] == kind and signed["specVersion"] == "1.0", f"{name} is not a {kind}")
        _need(_whole(signed["version"], 1) and _whole(signed["issuedAt"]) and _whole(signed["expires"])
              and signed["issuedAt"] < signed["expires"], f"{name} has no version or dates")
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise NotSigned(f"{name} is missing or malformed: {error!r}")
    return signed, signatures


def _policy(root, name):
    """The root's keys and roles, every key named by its own digest."""
    try:
        for keyid, key in root["keys"].items():
            der = _b64(key["publicKey"], f"{name} key {keyid}")
            _need(key["keyType"] == key["scheme"] == "ed25519" and len(der) == 44 and der.startswith(DER_PREFIX)
                  and hashlib.sha256(der).hexdigest() == keyid, f"{name} key {keyid} is not the key it names")
        _need(set(root["roles"]) == {"root", "targets", "snapshot", "timestamp"}, f"{name} roles are not the four")
        for role, policy in root["roles"].items():
            ids = policy["keyids"]
            _need(ids and len(set(ids)) == len(ids) and set(ids) <= set(root["keys"])
                  and _whole(policy["threshold"], 1) and policy["threshold"] <= len(ids), f"{name} role {role} is malformed")
        _need(len(root["roles"]["root"]["keyids"]) == 3 and root["roles"]["root"]["threshold"] == 2,
              f"{name} role root is not two of three")
        _need(_whole(root["maxTimestampLifetime"], 1), f"{name} sets no timestamp lifetime")
        [list(root[k]) for k in ("channels", "architectures", "editions")]
    except (AttributeError, KeyError, TypeError) as error:
        raise NotSigned(f"{name} is malformed: {error!r}")


def _signed_by(root, role, signed, signatures, name, others=False):
    """Enough of the role's own keys signed these words; each key counts once."""
    message, seen, valid = canonical(signed), set(), 0
    for row in signatures:
        try:
            keyid, sig = row["keyid"], row["sig"]
            known = keyid in root["roles"][role]["keyids"]
            _need(keyid not in seen, f"{name} is signed twice by {keyid}")
        except (KeyError, TypeError) as error:
            raise NotSigned(f"{name} has a malformed signature: {error!r}")
        seen.add(keyid)
        if not known:
            _need(others, f"{name} is signed by a key that is not {role}'s")
            continue
        public = _b64(root["keys"][keyid]["publicKey"], name)[len(DER_PREFIX):]
        _need(ed25519_verify(public, message, _b64(sig, f"{name} signature")), f"{name} has a false signature")
        valid += 1
    _need(valid >= root["roles"][role]["threshold"], f"{name} has {valid} signatures of {role}, too few")


def _current(signed, now, name):
    _need(signed["issuedAt"] <= now, f"{name} is dated after this Mac's clock")
    _need(now < signed["expires"], f"{name} has expired")


def _named(parent, name, read):
    """The file its signed parent describes: that length, that digest."""
    try:
        _need(set(parent["meta"]) == {name}, f"the signed parent does not name exactly {name}")
        row = parent["meta"][name]
        version, length, digest = row["version"], row["length"], row["hashes"]["sha256"]
    except (KeyError, TypeError) as error:
        raise NotSigned(f"{name} is not described by its parent: {error!r}")
    raw = read(name)
    _need(isinstance(raw, bytes) and len(raw) == length and hashlib.sha256(raw).hexdigest() == digest,
          f"{name} is missing or is not the file that was signed")
    return raw, version


def trusted_root(raw, lineage):
    """The root an installer carries: signed by itself and for this lineage."""
    trusted, signatures = _envelope(raw, "root", "the trusted root")
    _policy(trusted, "the trusted root")
    _signed_by(trusted, "root", trusted, signatures, "the trusted root")
    for key, value in zip(("channels", "architectures", "editions"), lineage):
        _need(value in trusted[key], f"the trusted root is not for {value}")
    return trusted


def verify_release(root, read, lineage, now):
    """The signed targets body of `lineage` (channel, architecture, edition).

    `root` is the trusted root's bytes, `read(name)` gives a metadata file's
    bytes or None, `now` is the time in seconds. Anything wrong is NotSigned.
    """
    trusted = trusted_root(root, lineage)
    while True:
        name = f"root.{trusted['version'] + 1}.json"
        raw = read(name)
        if raw is None:
            break
        newer, signatures = _envelope(raw, "root", name)
        _policy(newer, name)
        _need(newer["version"] == trusted["version"] + 1, f"{name} carries another version")
        _need(newer["issuedAt"] >= trusted["issuedAt"], f"{name} is older than the root before it")
        _signed_by(trusted, "root", newer, signatures, name, others=True)
        _signed_by(newer, "root", newer, signatures, name, others=True)
        trusted = newer
    _current(trusted, now, "the trusted root")
    for value, allowed in zip(lineage, ("channels", "architectures", "editions")):
        _need(value in trusted[allowed], f"the trusted root does not cover {value}")

    raw = read("timestamp.json")
    timestamp, signatures = _envelope(raw, "timestamp", "timestamp.json")
    _signed_by(trusted, "timestamp", timestamp, signatures, "timestamp.json")
    _current(timestamp, now, "timestamp.json")
    _need(timestamp["expires"] - timestamp["issuedAt"] <= trusted["maxTimestampLifetime"],
          "timestamp.json has a longer lifetime than the root allows")
    parent = timestamp
    for role in ("snapshot", "targets"):
        name = f"{role}.json"
        raw, version = _named(parent, name, read)
        signed, signatures = _envelope(raw, role, name)
        _need(signed["version"] == version, f"{name} has another version than its parent names")
        _signed_by(trusted, role, signed, signatures, name)
        _current(signed, now, name)
        parent = signed
    for key, value in zip(("channel", "architecture", "edition"), lineage):
        _need(parent.get(key) == value, f"targets.json is for another {key}: {parent.get(key)!r}")
    _need(isinstance(parent.get("targets"), dict), "targets.json names no files")
    return parent
