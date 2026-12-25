"""
OpenDataLens - Security and Guest Session Cryptographic Identity Module.
Provides HMAC-SHA256 token signing and verification for guest sessions,
preventing session impersonation, token tampering, and unauthorized cross-session access.
"""

import os
import hmac
import hashlib
import uuid
import re
import time
import secrets
import logging
from typing import Tuple, Optional, Dict, Any

logger = logging.getLogger("OpenDataLens.Security")

_KNOWN_PLACEHOLDER_SECRETS = {
    "your_cryptographically_secure_random_session_secret_32_bytes",
    "your_secure_admin_key_here",
    "change-me",
    "secret",
    "default",
    "odl-prod-session-security-secret-key-32b-2026",
}


def _is_strong_secret_value(raw_val: str) -> bool:
    """Checks minimum 32-byte length and rejects known placeholders or low-entropy strings."""
    if not raw_val or len(raw_val.encode("utf-8")) < 32:
        return False
    lowered = raw_val.strip().lower()
    if lowered in _KNOWN_PLACEHOLDER_SECRETS:
        return False
    if len(set(raw_val.strip())) < 10:
        return False
    return True


def _resolve_session_secret_config() -> Tuple[str, bytes, Dict[str, Any]]:
    """
    Resolves SESSION_SECRET strictly independently of OPENDATALENS_SECRET_KEY (backup HMAC)
    and OPENDATALENS_ADMIN_KEY (admin auth).
    Never silently shares or reuses the backup signing key.
    """
    env_mode = os.environ.get("ENVIRONMENT", "production").strip().lower()
    is_prod = env_mode == "production"
    strict_mode = is_prod or (
        os.environ.get("STRICT_SESSION_VERIFICATION", "true").strip().lower() in ("true", "1", "yes")
    )

    raw_session = (os.environ.get("SESSION_SECRET") or os.environ.get("SECRET_KEY") or "").strip()
    raw_backup_key = (os.environ.get("OPENDATALENS_SECRET_KEY") or "").strip()
    raw_admin_key = (os.environ.get("OPENDATALENS_ADMIN_KEY") or "").strip()

    key_separation_ok = True
    if raw_session:
        if raw_backup_key and hmac.compare_digest(raw_session.encode("utf-8"), raw_backup_key.encode("utf-8")):
            key_separation_ok = False
        if raw_admin_key and hmac.compare_digest(raw_session.encode("utf-8"), raw_admin_key.encode("utf-8")):
            key_separation_ok = False

    if not raw_session:
        ephemeral = secrets.token_hex(32)
        if is_prod:
            logger.critical(
                "SESSION_SECRET is not configured in production environment. "
                "Using temporary process-local random secret: guest session tokens will be invalidated on restart. "
                "Configure an independent 32+ byte SESSION_SECRET in hosting environment variables."
            )
        status_meta = {
            "session_secret_configured": False,
            "session_secret_strong": False,
            "ephemeral_fallback": True,
            "key_separation_ok": True,
            "strict_mode": strict_mode,
            "status": "ephemeral_unconfigured",
            "message": "SESSION_SECRET is unset; running on temporary process-local secret (sessions reset on restart).",
        }
        return ephemeral, ephemeral.encode("utf-8"), status_meta

    strong = _is_strong_secret_value(raw_session)
    if not key_separation_ok:
        logger.error(
            "Key separation warning: SESSION_SECRET matches OPENDATALENS_SECRET_KEY or OPENDATALENS_ADMIN_KEY. "
            "Configure an independent random secret for SESSION_SECRET."
        )
        status_code = "key_reuse_violation"
        msg = "SESSION_SECRET reuses backup signing or admin key; configure an independent secret."
    elif not strong:
        logger.warning(
            "SESSION_SECRET is weak or matches a placeholder value. Use >= 32 random bytes."
        )
        status_code = "weak_or_placeholder"
        msg = "SESSION_SECRET does not meet minimum 32-byte entropy requirements."
    else:
        status_code = "configured"
        msg = "Independent SESSION_SECRET configured and isolated from backup/admin keys."

    return (
        raw_session,
        raw_session.encode("utf-8"),
        {
            "session_secret_configured": True,
            "session_secret_strong": strong,
            "ephemeral_fallback": False,
            "key_separation_ok": key_separation_ok,
            "strict_mode": strict_mode,
            "status": status_code,
            "message": msg,
        },
    )


SESSION_SECRET, SESSION_SECRET_BYTES, _SESSION_SECURITY_META = _resolve_session_secret_config()

# Keep module-level constants for existing callers/tests
ENVIRONMENT = os.environ.get("ENVIRONMENT", "production").lower()
DEFAULT_STRICT = (ENVIRONMENT == "production") or (
    os.environ.get("STRICT_SESSION_VERIFICATION", "true").lower() in ["true", "1", "yes"]
)

# Pattern for valid raw session IDs (UUIDv4 or safe slug)
RAW_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{8,64}$")
TOKEN_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{8,128}$")


def get_session_security_status() -> Dict[str, Any]:
    """
    Returns non-sensitive session secret configuration and key separation status.
    Dynamically checks key separation without ever exposing raw key material.
    """
    raw_session = (os.environ.get("SESSION_SECRET") or os.environ.get("SECRET_KEY") or "").strip()
    raw_backup_key = (os.environ.get("OPENDATALENS_SECRET_KEY") or "").strip()
    raw_admin_key = (os.environ.get("OPENDATALENS_ADMIN_KEY") or "").strip()

    if not raw_session:
        return dict(_SESSION_SECURITY_META)

    key_separation_ok = True
    if raw_backup_key and hmac.compare_digest(raw_session.encode("utf-8"), raw_backup_key.encode("utf-8")):
        key_separation_ok = False
    if raw_admin_key and hmac.compare_digest(raw_session.encode("utf-8"), raw_admin_key.encode("utf-8")):
        key_separation_ok = False

    strong = _is_strong_secret_value(raw_session)
    if not key_separation_ok:
        status_code = "key_reuse_violation"
        msg = "SESSION_SECRET reuses backup signing or admin key; configure an independent secret."
    elif not strong:
        status_code = "weak_or_placeholder"
        msg = "SESSION_SECRET does not meet minimum 32-byte entropy requirements."
    else:
        status_code = "configured"
        msg = "Independent SESSION_SECRET configured and isolated from backup/admin keys."

    return {
        "session_secret_configured": True,
        "session_secret_strong": strong,
        "ephemeral_fallback": False,
        "key_separation_ok": key_separation_ok,
        "strict_mode": DEFAULT_STRICT,
        "status": status_code,
        "message": msg,
    }


def is_valid_raw_session_id(session_id: Optional[str]) -> bool:
    """Validate format of raw UUID or slug."""
    if not session_id or not isinstance(session_id, str):
        return False
    return bool(RAW_ID_PATTERN.match(session_id.strip()))


def sign_session_id(raw_id: str) -> str:
    """
    Generate an HMAC-SHA256 signature for a session UUID.
    Returns: <raw_id>.<32_char_hex_signature>
    """
    clean_id = raw_id.strip()
    signature = hmac.new(SESSION_SECRET_BYTES, clean_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{clean_id}.{signature}"


def generate_server_session() -> Dict[str, Any]:
    """
    Mint a fresh, cryptographically unguessable, server-signed guest session identity.
    """
    raw_id = str(uuid.uuid4())
    token = sign_session_id(raw_id)
    now = time.time()
    return {
        "session_token": token,
        "session_id": raw_id,
        "created_at": now,
        "expires_in": 7200  # 2 hours
    }


def verify_session_token(token_or_id: Optional[str], strict: Optional[bool] = None) -> Tuple[bool, Optional[str]]:
    """
    Verify a session token or ID.
    If signed (<raw_id>.<sig>): validates HMAC-SHA256 signature against server secret.
    If unsigned:
      - In strict mode (production default): rejected as untrusted client session!
      - In non-strict mode (testing): accepted if conforms to valid raw slug pattern.
    Returns: (is_valid, canonical_raw_id)
    """
    if not token_or_id or not isinstance(token_or_id, str):
        return False, None

    clean = token_or_id.strip()
    if not TOKEN_PATTERN.match(clean):
        return False, None

    if strict is None:
        strict = DEFAULT_STRICT

    if "." in clean:
        parts = clean.split(".", 1)
        raw_id, sig = parts[0], parts[1]
        if not RAW_ID_PATTERN.match(raw_id):
            return False, None

        expected_sig = hmac.new(SESSION_SECRET_BYTES, raw_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(expected_sig, sig):
            return True, raw_id
        # Signature mismatch -> Tampered session ID!
        return False, None

    # Unsigned token
    if strict:
        # In strict mode, client-generated unsigned session IDs are untrusted and rejected
        return False, None

    if RAW_ID_PATTERN.match(clean):
        return True, clean

    return False, None


def resolve_canonical_session_id(token_or_id: Optional[str], strict: Optional[bool] = None) -> str:
    """
    Resolve and verify a session token into its canonical server-validated raw ID.
    Raises ValueError on invalid, unsigned (in strict mode), or tampered session identities.
    """
    valid, canonical_id = verify_session_token(token_or_id, strict=strict)
    if not valid or not canonical_id:
        raise ValueError(
            "Invalid or untrusted session identity. Please use a server-issued session token from /api/sessions/init."
        )
    return canonical_id


def safe_content_disposition(prefix: str, raw_name: str, ext: str) -> str:
    """
    Build an ASCII-safe + RFC 5987 Content-Disposition header value that prevents
    header injection and Starlette latin-1 UnicodeEncodeError crashes on UTF-8 names.
    """
    from urllib.parse import quote
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    base = re.sub(r"[\r\n\"\\/;]+", "_", str(raw_name or "export")).strip(" ._") or "export"
    ascii_base = re.sub(r"[^a-zA-Z0-9._-]+", "_", base).strip("_") or "export"
    ascii_filename = f"{prefix}_{ascii_base}"
    if not ascii_filename.lower().endswith(clean_ext.lower()):
        ascii_filename = f"{ascii_filename}{clean_ext}"
    utf8_filename = f"{prefix}_{base}"
    if not utf8_filename.lower().endswith(clean_ext.lower()):
        utf8_filename = f"{utf8_filename}{clean_ext}"
    return f"attachment; filename=\"{ascii_filename}\"; filename*=UTF-8''{quote(utf8_filename)}"
