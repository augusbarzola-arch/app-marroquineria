"""
Utilidades de seguridad para C&F Multitienda:
1. Validación estricta de archivos subidos (magic bytes y tamaño máximo).
2. Autenticación de administrador/POS mediante cookie HttpOnly firmada con HMAC-SHA256
   y limitación de intentos fallidos (anti fuerza bruta).
"""

import hmac
import hashlib
import secrets
import time
import bcrypt
from typing import Optional, Dict, Tuple
from pathlib import Path
from fastapi import UploadFile, HTTPException, Request

from app.config import settings

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB máximo por archivo

# Rutas públicas que NO requieren sesión de administrador
PUBLIC_PREFIXES = (
    "/tienda",
    "/api/tienda",
    "/static",
    "/health",
    "/login",
    "/logout",
)

# Control simple en memoria de intentos fallidos de login por IP
_FAILED_LOGINS: Dict[str, list] = {}
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300  # 5 minutos

SESSION_COOKIE_NAME = "cyf_admin_session"


def _session_secret() -> bytes:
    secret = (settings.ADMIN_SESSION_SECRET or "").strip()
    if not secret:
        raise RuntimeError("ADMIN_SESSION_SECRET no está configurado en el entorno.")
    return secret.encode("utf-8")


def admin_auth_enabled() -> bool:
    """Retorna True (fail-closed): exige ADMIN_PASSWORD configurado en entorno."""
    if not (settings.ADMIN_PASSWORD or "").strip():
        raise RuntimeError("ADMIN_PASSWORD no está configurado en el entorno.")
    return True


def is_public_path(path: str) -> bool:
    if path == "/":
        return True
    return any(path == prefix or path.startswith(prefix + "/") for prefix in PUBLIC_PREFIXES)


def create_session_token(username: str) -> str:
    issued_at = str(int(time.time()))
    nonce = secrets.token_hex(8)
    payload = f"{username}:{issued_at}:{nonce}"
    sig = hmac.new(_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def verify_session_token(token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    parts = token.split(":")
    if len(parts) != 4:
        return None
    username, issued_at, nonce, sig = parts
    payload = f"{username}:{issued_at}:{nonce}"
    expected_sig = hmac.new(_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        age = int(time.time()) - int(issued_at)
        if age < 0 or age > 86400 * 7:  # Vigencia máxima 7 días
            return None
    except ValueError:
        return None
    return username


def verify_admin_credentials(username: str, password: str) -> bool:
    expected_user = (settings.ADMIN_USER or "admin").strip()
    expected_hash = (settings.ADMIN_PASSWORD or "").strip()
    if not expected_hash:
        raise RuntimeError("ADMIN_PASSWORD no está configurado en el entorno.")
    user_ok = hmac.compare_digest(username.strip().encode("utf-8"), expected_user.encode("utf-8"))
    try:
        pass_ok = bcrypt.checkpw(password.encode("utf-8"), expected_hash.encode("utf-8"))
    except ValueError:
        pass_ok = False
    return user_ok and pass_ok


def check_login_rate_limit(client_ip: str) -> None:
    now = time.time()
    attempts = [t for t in _FAILED_LOGINS.get(client_ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    _FAILED_LOGINS[client_ip] = attempts
    if len(attempts) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos fallidos. Esperá 5 minutos antes de volver a intentar."
        )


def record_failed_login(client_ip: str) -> None:
    now = time.time()
    attempts = [t for t in _FAILED_LOGINS.get(client_ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    attempts.append(now)
    _FAILED_LOGINS[client_ip] = attempts


def clear_failed_logins(client_ip: str) -> None:
    _FAILED_LOGINS.pop(client_ip, None)


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _matches_magic_bytes(data: bytes, ext: str) -> bool:
    """Verifica la firma binaria real del archivo para evitar archivos falsificados por extensión."""
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".pdf":
        return data.lstrip().startswith(b"%PDF-")
    return False


async def read_validated_upload(upload: UploadFile, allow_pdf: bool = False) -> Tuple[bytes, str]:
    """Lee el archivo subido y valida extensión, tamaño máximo y firma binaria real."""
    ext = Path(upload.filename or "").suffix.lower()
    allowed = {".jpg", ".jpeg", ".png", ".webp"}
    if allow_pdf:
        allowed.add(".pdf")

    if ext not in allowed:
        tipos = "JPG, PNG, WEBP o PDF" if allow_pdf else "JPG, PNG o WEBP"
        raise HTTPException(status_code=400, detail=f"Formato no admitido. Solo se permiten archivos {tipos}.")

    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="El archivo supera el tamaño máximo permitido (5 MB).")

    if not _matches_magic_bytes(content, ext):
        raise HTTPException(
            status_code=400,
            detail="El contenido del archivo no corresponde a una imagen o documento válido."
        )

    return content, ext
