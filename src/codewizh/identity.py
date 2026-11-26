import hashlib
import json


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def fingerprint(obj) -> str:
    if isinstance(obj, str):
        return digest(json.encoder.encode_basestring_ascii(obj).encode())
    return digest(
        json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    )
