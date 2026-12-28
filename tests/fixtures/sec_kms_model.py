"""Field and backup encryption with a replica KMS (keys only in memory).
Needs the 'cryptography' package (AES-256-GCM). NOT production code: a real KMS never hands out the KEK."""
import base64, json, os
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

b64, unb64 = lambda b: base64.b64encode(b).decode(), base64.b64decode


class KmsError(Exception):
    pass


def aad(context):
    return json.dumps(context, sort_keys=True).encode()


class Kms:
    """Wraps data keys. Context = additional authenticated data, appears in plain text in the log."""

    def __init__(self):
        self.version, self.kek, self.disabled, self.offline, self.log = 1, {1: AESGCM.generate_key(256)}, set(), False, []

    def rotate(self):
        self.version += 1; self.kek[self.version] = AESGCM.generate_key(256)

    def wrap(self, dek, context):
        if self.offline: raise KmsError("KMS not reachable")
        self.log.append(("Encrypt", self.version, dict(context)))
        n = os.urandom(12)
        return {"v": self.version, "w": b64(n + AESGCM(self.kek[self.version]).encrypt(n, dek, aad(context)))}

    def unwrap(self, p, context):
        if self.offline: raise KmsError("KMS not reachable")
        self.log.append(("Decrypt", p["v"], dict(context)))
        if p["v"] in self.disabled or p["v"] not in self.kek: raise KmsError("key version disabled")
        r = unb64(p["w"])
        try:
            return AESGCM(self.kek[p["v"]]).decrypt(r[:12], r[12:], aad(context))
        except InvalidTag:
            raise KmsError("context does not match")


class Good:
    def __init__(self):
        self.kms, self.rows = Kms(), {}          # (tenant, id, field) -> envelope

    @staticmethod
    def context(tenant, id_, field):
        return {"tenant": tenant, "id": id_, "field": field}   # internal identifiers only, nothing sensitive

    def write(self, tenant, id_, field, value):
        k = self.context(tenant, id_, field)
        dek, n = AESGCM.generate_key(256), os.urandom(12)      # new data key per write
        self.rows[(tenant, id_, field)] = {"dek": self.kms.wrap(dek, k), "n": b64(n), "c": b64(AESGCM(dek).encrypt(n, value.encode(), aad(k)))}

    def read(self, tenant, id_, field):
        z, k = self.rows[(tenant, id_, field)], self.context(tenant, id_, field)
        try:
            return AESGCM(self.kms.unwrap(z["dek"], k)).decrypt(unb64(z["n"]), unb64(z["c"]), aad(k)).decode()
        except InvalidTag:
            raise KmsError("data was modified")

    def rewrap(self):                            # replaces only the wrapping: does NOT help if a DEK was exposed
        for (m, i, f), z in self.rows.items():
            k = self.context(m, i, f); z["dek"] = self.kms.wrap(self.kms.unwrap(z["dek"], k), k)

    def reencrypt(self):                         # new DEK, new ciphertext
        for m, i, f in list(self.rows):
            self.write(m, i, f, self.read(m, i, f))

    def backup(self):
        return json.dumps([list(k) + [z] for k, z in self.rows.items()]).encode()

    def restore(self, raw):
        self.rows = {(m, i, f): z for m, i, f, z in json.loads(raw)}


class Bad(Good):
    """One fixed key for everything, no context, plain text during a KMS outage, key in the backup, key cache without expiry."""
    OLD = b"S" * 32

    def __init__(self):
        super().__init__(); self.cache = self.OLD

    def write(self, tenant, id_, field, value):
        self.kms.log.append(("Encrypt", 1, {"value": value}))
        self.rows[(tenant, id_, field)] = {"plain": value} if self.kms.offline else {
            "dek": {"v": 1, "w": ""}, "n": b64(b"0" * 12), "c": b64(AESGCM(self.cache).encrypt(b"0" * 12, value.encode(), None))}

    def read(self, tenant, id_, field):
        z = self.rows[(tenant, id_, field)]
        if "plain" in z: return z["plain"]
        try:
            return AESGCM(self.cache).decrypt(unb64(z["n"]), unb64(z["c"]), None).decode()
        except InvalidTag:
            raise KmsError("data was modified")

    def rewrap(self): pass
    def reencrypt(self): pass

    def backup(self):
        return json.dumps({"key": b64(self.cache), "search_index": [self.read(*k) for k in self.rows],
                           "z": [list(k) + [z] for k, z in self.rows.items()]}).encode()

    def restore(self, raw):
        self.rows = {(m, i, f): z for m, i, f, z in json.loads(raw)["z"]}
