# SPDX-License-Identifier: MIT
"""RFC 8032 signing, for the tests' own throwaway keys and nothing else."""
import base64, hashlib, json
from lisa_signed import B, L, P, _add, _compress, _mul, canonical, DER_PREFIX

class Key:
    def __init__(self, seed):
        h = hashlib.sha512(hashlib.sha256(seed.encode()).digest()).digest()
        self.a = (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254)
        self.prefix = h[32:]
        self.public = _compress(_mul(self.a, B))
        self.der = DER_PREFIX + self.public
        self.id = hashlib.sha256(self.der).hexdigest()

    def sign(self, message):
        r = int.from_bytes(hashlib.sha512(self.prefix + message).digest(), "little") % L
        point = _compress(_mul(r, B))
        k = int.from_bytes(hashlib.sha512(point + self.public + message).digest(), "little") % L
        return point + ((r + k * self.a) % L).to_bytes(32, "little")

    def record(self):
        return {"keyType": "ed25519", "scheme": "ed25519", "publicKey": base64.b64encode(self.der).decode()}

def envelope(signed, *keys):
    message = canonical(signed)
    return canonical({"signed": signed, "signatures": [
        {"keyid": k.id, "sig": base64.b64encode(k.sign(message)).decode()} for k in keys]})
