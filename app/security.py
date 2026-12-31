"""Passwords, PINs, tokens, and the key that hides a PIN while it waits on a phone without internet."""

import base64
import hashlib
import hmac
import secrets

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def hash_secret(text: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(text.encode(), salt=salt, n=2**14, r=8, p=1).hex()}"


def matches(text: str, stored: str) -> bool:
    salt, _, value = stored.partition("$")
    return hmac.compare_digest(hashlib.scrypt(text.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex(), value)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_pin() -> str:
    """Made by the app, so nobody has 1234 or their year of birth."""
    while True:
        pin = f"{secrets.randbelow(10_000):04d}"
        steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:], strict=False)}
        if len(set(pin)) > 2 and steps not in ({1}, {9}):
            return pin


class PinKey:
    """Phones hide the PIN with the public half. Only the server has the other half."""

    def __init__(self, pem: str | None = None):
        self.key = serialization.load_pem_private_key(pem.encode(), None) if pem else rsa.generate_private_key(65537, 2048)

    @property
    def pem(self) -> str:
        return self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()

    @property
    def public(self) -> str:
        return base64.b64encode(self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()

    def open(self, hidden: str, punch: str) -> str | None:
        """The PIN, or None when the text was made for another clock-in or cannot be read."""
        try:
            text = self.key.decrypt(base64.b64decode(hidden, validate=True), OAEP).decode()
        except ValueError:
            return None
        owner, _, pin = text.rpartition("|")
        return pin if owner == punch else None
