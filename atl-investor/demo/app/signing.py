"""Ed25519 signing over the canonical serialization of an audit record.

Sign path:   record (minus signature) -> JCS bytes -> SHA-256 -> Ed25519 sign
Verify path: same, then check the signature against the public key.

The keypair is generated once on first start and persisted under the data
directory. The public key is written to public_key.txt and printed at startup so
a verifier never has to ask the server to vouch for itself.
"""

import base64
import hashlib
from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.exceptions import InvalidSignature

from . import config
from .canonical import canonical_bytes

_private_key: Ed25519PrivateKey | None = None


def _public_key_b64(public_key: Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode()


def ensure_keypair() -> Ed25519PrivateKey:
    """Load the signing key, generating and persisting it on first run."""
    global _private_key
    if _private_key is not None:
        return _private_key

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if config.PRIVATE_KEY_PATH.exists():
        _private_key = serialization.load_pem_private_key(
            config.PRIVATE_KEY_PATH.read_bytes(), password=None
        )
    else:
        _private_key = Ed25519PrivateKey.generate()
        config.PRIVATE_KEY_PATH.write_bytes(
            _private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        config.PRIVATE_KEY_PATH.chmod(0o600)

    config.PUBLIC_KEY_PATH.write_text(
        f"{config.KEY_ID} Ed25519 {_public_key_b64(_private_key.public_key())}\n"
    )
    return _private_key


def public_key_b64() -> str:
    return _public_key_b64(ensure_keypair().public_key())


def load_public_key_from_file(path) -> tuple[str, Ed25519PublicKey]:
    """Read a `<key_id> Ed25519 <base64>` line. Used by the offline verifier."""
    key_id, algorithm, encoded = path.read_text().split()
    if algorithm != "Ed25519":
        raise ValueError(f"unsupported signature algorithm: {algorithm}")
    return key_id, Ed25519PublicKey.from_public_bytes(base64.b64decode(encoded))


def sign_record(record: dict) -> dict:
    """Return `record` with a signature block appended. Input must be unsigned."""
    if "signature" in record:
        raise ValueError("record is already signed")
    digest = hashlib.sha256(canonical_bytes(record)).digest()
    signature = ensure_keypair().sign(digest)
    return {
        **record,
        "signature": {
            "alg": "Ed25519",
            "key_id": config.KEY_ID,
            "signed_sha256": digest.hex(),
            "value": base64.b64encode(signature).decode(),
        },
    }


@dataclass
class Verification:
    ok: bool
    detail: str


def verify_record(record: dict, public_key: Ed25519PublicKey | None = None) -> Verification:
    """Recompute the digest and check the signature. No trust in stored fields."""
    signature_block = record.get("signature")
    if not signature_block:
        return Verification(False, "record carries no signature")
    if signature_block.get("alg") != "Ed25519":
        return Verification(False, f"unsupported algorithm {signature_block.get('alg')!r}")

    body = {key: value for key, value in record.items() if key != "signature"}
    digest = hashlib.sha256(canonical_bytes(body)).digest()

    if digest.hex() != signature_block.get("signed_sha256"):
        return Verification(False, "content hash does not match the signed digest — record was altered")

    key = public_key if public_key is not None else ensure_keypair().public_key()
    try:
        key.verify(base64.b64decode(signature_block["value"]), digest)
    except InvalidSignature:
        return Verification(False, "signature does not verify against the public key")
    return Verification(True, f"Ed25519 signature valid under key {signature_block.get('key_id')}")
