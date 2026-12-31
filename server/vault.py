"""The locked box for login tokens. AES-256-GCM with a random main key; the main key itself is stored only wrapped: by a passkey on the phone (PRF),
by a password, or by a PIN together with an Authenticator code. VOSA starts locked and forgets the key when it is locked again."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import sys
import time

from aiohttp import web
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from paths import DATA

FILE = DATA / "vault.json"
b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
un64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
FREE_TRIES = 3


class Wrong(ValueError):
    pass


def seal(key, data, name):
    n = os.urandom(12)
    return {"n": b64(n), "c": b64(AESGCM(key).encrypt(n, data, name.encode()))}


def unseal(key, box, name):
    return AESGCM(key).decrypt(un64(box["n"]), un64(box["c"]), name.encode())


def stretch(secret, salt, n):
    return Scrypt(salt=salt, length=32, n=n, r=8, p=1).derive(secret.encode("utf8"))


def totp(secret, t=None, step=0):
    c = int((time.time() if t is None else t) // 30) + step
    h = hmac.new(base64.b32decode(secret), struct.pack(">Q", c), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 10**6:06d}"


class Vault:
    def __init__(self, app):
        self.app, self.key, self.d = app, None, {}
        self.load()

    def load(self):
        self.d = {}
        if FILE.exists():
            try:
                self.d = json.loads(FILE.read_text("utf8"))
            except ValueError:  # cut off, for example when the SSD was pulled out while it was written: put aside, and VOSA still opens
                aside = FILE.with_name(f"vault-unreadable-{time.strftime('%Y%m%d-%H%M%S')}.json")
                os.replace(FILE, aside)
                print(f"The box for the connectors could not be read. It is kept as {aside.name}; connect the services again.", file=sys.stderr, flush=True)

    def save(self):
        tmp = FILE.with_suffix(".new")
        with open(tmp, "w", encoding="utf8") as f:
            f.write(json.dumps(self.d, indent=1))
            f.flush()
            os.fsync(f.fileno())  # else pulling out the SSD can leave an empty file under the right name
        os.replace(tmp, FILE)

    # ---------- state ----------
    @property
    def exists(self):
        return bool(self.d.get("doors"))

    @property
    def open(self):
        return self.key is not None

    def status(self):
        doors = self.d.get("doors", {})
        return {"exists": self.exists, "open": self.open, "doors": sorted(doors), "wait": max(0, round(self.d.get("until", 0) - time.time())),
                "passkey": {k: doors["passkey"][k] for k in ("id", "salt")} if "passkey" in doors else None, "services": sorted(self.tokens()) if self.open else []}

    def tell(self):
        self.app.emit("vault", self.status())

    def lock(self):
        self.key = None
        self.tell()

    # ---------- content ----------
    def tokens(self):
        if not self.open:
            raise ValueError("The connectors are locked. Unlock them first.")
        return json.loads(unseal(self.key, self.d["box"], "tokens")) if "box" in self.d else {}

    def put(self, service, value):
        t = self.tokens()
        t.pop(service, None)
        if value is not None:
            t[service] = value
        self.d["box"] = seal(self.key, json.dumps(t).encode(), "tokens")
        self.save()
        self.tell()

    # ---------- doors ----------
    def add(self, kind, **a):
        """Set up one way in. The first one creates the main key; later ones need the box to be open."""
        if self.exists and not self.open:
            raise ValueError("Unlock first, then add another way in.")
        out, door = {}, {}
        key = self.key or secrets.token_bytes(32)
        if kind == "password":
            if len(a["password"]) < 10:
                raise ValueError("Use at least 10 characters.")
            salt = os.urandom(16)
            door = {"salt": b64(salt), "n": 2**17, "key": seal(stretch(a["password"], salt, 2**17), key, kind)}
        elif kind == "pin":
            if not a["pin"].isdigit() or len(a["pin"]) < 6:
                raise ValueError("The PIN needs at least 6 digits.")
            if a.get("secret"):  # second step: the first code from the phone proves that the phone has the secret
                if a["code"] not in [totp(a["secret"], step=s) for s in (-1, 0, 1)]:
                    raise Wrong("This code does not match. Check the time on the phone.")
                salt = os.urandom(16)
                door = {"salt": b64(salt), "n": 2**18, "key": seal(stretch(a["pin"], salt, 2**18), json.dumps({"key": b64(key), "totp": a["secret"]}).encode(), kind)}
            else:
                s = base64.b32encode(os.urandom(20)).decode()
                import segno
                return {"secret": s, "qr": segno.make(f"otpauth://totp/VOSA?secret={s}&issuer=VOSA", error="m").svg_data_uri(scale=5, dark="#0D0D0D", light="#FFFFFF", border=3)}
        elif kind == "passkey":
            door = {"id": a["id"], "salt": a["salt"], "key": seal(self.from_prf(a["prf"]), key, kind)}
        else:
            raise ValueError("Unknown way in.")
        self.key = key
        self.d.setdefault("doors", {})[kind] = door
        if "box" not in self.d:
            self.d["box"] = seal(key, b"{}", "tokens")
        self.save()
        self.tell()
        return out

    def from_prf(self, prf):
        raw = un64(prf)
        if len(raw) != 32:
            raise ValueError("This passkey gives no key (no PRF support). Use another phone or browser.")
        return HKDF(algorithm=SHA256(), length=32, salt=b"VOSA vault", info=b"passkey").derive(raw)

    def enter(self, kind, **a):
        door = self.d.get("doors", {}).get(kind)
        if not door:
            raise ValueError("This way in is not set up.")
        left = self.d.get("until", 0) - time.time()
        if left > 0:
            raise ValueError(f"Too many wrong tries. Wait {left:.0f} s.")
        # the try is written down before it is checked, so that ending VOSA in the middle does not give free tries
        self.d["fails"] = self.d.get("fails", 0) + 1
        if self.d["fails"] >= FREE_TRIES:
            self.d["until"] = time.time() + min(3600, 10 * 2 ** (self.d["fails"] - FREE_TRIES))
        self.save()
        try:
            if kind == "password":
                key = unseal(stretch(a["password"], un64(door["salt"]), door["n"]), door["key"], kind)
            elif kind == "pin":
                x = json.loads(unseal(stretch(a["pin"], un64(door["salt"]), door["n"]), door["key"], kind))
                code = next((s for s in (-1, 0, 1) if hmac.compare_digest(totp(x["totp"], step=s), str(a["code"]))), None)
                used = int(time.time() // 30) + (code or 0)
                if code is None or used <= self.d.get("last_code", 0):  # a code works once
                    raise InvalidTag
                self.d["last_code"] = used
                key = un64(x["key"])
            else:
                key = unseal(self.from_prf(a["prf"]), door["key"], kind)
        except InvalidTag:
            w = self.d.get("until", 0) - time.time()
            raise Wrong("Wrong. " + (f"The next try is possible in {w:.0f} s." if w > 0 else f"{FREE_TRIES - self.d['fails']} tries left before a wait.")) from None
        self.key = key
        self.d.pop("fails", None)
        self.d.pop("until", None)
        self.save()
        self.tell()


def install(app):
    v, one = Vault(app), asyncio.Lock()
    app.vault = v

    async def post(req):
        d = await req.json()
        do = d.pop("do")
        if do == "lock":
            v.lock()
            return web.json_response(v.status())
        kind = d.pop("kind")
        async with one:  # tries that come together are counted one by one
            out = await asyncio.to_thread(v.add if do == "add" else v.enter, kind, **d)
        return web.json_response({**v.status(), **(out or {})})
    app.web.router.add_get("/api/vault", lambda r: _a(v.status()))
    app.web.router.add_post("/api/vault", post)


async def _a(d):
    return web.json_response(d)
