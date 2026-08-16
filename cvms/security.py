from __future__ import annotations
import base64, hashlib, hmac, json, os, secrets
from datetime import UTC, datetime, timedelta

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt + digest).decode()

def verify_password(password: str, encoded: str) -> bool:
    raw = base64.b64decode(encoded.encode()); salt, expected = raw[:16], raw[16:]
    actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(actual, expected)

def secret() -> bytes:
    return os.environ.get("CVMS_SECRET", "development-secret-change-before-production").encode()

def issue_session(user: dict) -> str:
    payload = {"sub": user["id"], "role": user["role"], "exp": int((datetime.now(UTC)+timedelta(hours=8)).timestamp())}
    body = base64.urlsafe_b64encode(json.dumps(payload,separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(secret(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"

def read_session(token: str | None) -> dict | None:
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(hmac.new(secret(), body.encode(), hashlib.sha256).hexdigest(), signature): return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body)%4)))
        return payload if payload["exp"] > datetime.now(UTC).timestamp() else None
    except (ValueError, KeyError, json.JSONDecodeError): return None
