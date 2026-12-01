"""
Configuración centralizada de redes sociales, WhatsApp y datos del local
para C&F Multitienda. Todos los datos sensibles (como el número de WhatsApp)
provienen de variables de entorno a través de app.config.settings.
"""

from urllib.parse import quote
from typing import Dict, Any, Optional
from app.config import settings


def _clean_whatsapp_number(raw: str) -> str:
    """Normaliza el número de WhatsApp dejando solo dígitos (ej: 549343XXXXXXX)."""
    return "".join(ch for ch in (raw or "") if ch.isdigit())


def build_whatsapp_url(message: Optional[str] = None) -> str:
    """Genera un enlace wa.me con mensaje opcional precargado desde la variable de entorno."""
    numero = _clean_whatsapp_number(settings.WHATSAPP_NUMERO)
    if not numero:
        return ""
    base = f"https://wa.me/{numero}"
    if message:
        return f"{base}?text={quote(message)}"
    return base


def build_instagram_url() -> str:
    """Genera el enlace al perfil de Instagram desde INSTAGRAM_USUARIO."""
    user = (settings.INSTAGRAM_USUARIO or "").strip().lstrip("@")
    if not user:
        return ""
    if user.startswith("http://") or user.startswith("https://"):
        return user
    return f"https://www.instagram.com/{user}/"


def build_facebook_url() -> str:
    """Genera el enlace a la página de Facebook desde FACEBOOK_PAGINA."""
    page = (settings.FACEBOOK_PAGINA or "").strip().lstrip("/")
    if not page:
        return ""
    if page.startswith("http://") or page.startswith("https://"):
        return page
    return f"https://www.facebook.com/{page}"


def get_store_social_config() -> Dict[str, Any]:
    """
    Devuelve la configuración centralizada de contacto y redes sociales
    para inyectar globalmente en las plantillas de la tienda.
    """
    return {
        "brand_name": "C&F Multitienda",
        "whatsapp_numero": _clean_whatsapp_number(settings.WHATSAPP_NUMERO),
        "whatsapp_url": build_whatsapp_url("Hola C&F Multitienda, quiero hacer una consulta."),
        "instagram_usuario": (settings.INSTAGRAM_USUARIO or "").strip().lstrip("@"),
        "instagram_url": build_instagram_url(),
        "facebook_pagina": (settings.FACEBOOK_PAGINA or "").strip().lstrip("/"),
        "facebook_url": build_facebook_url(),
        "direccion": settings.TIENDA_DIRECCION,
        "horarios": settings.TIENDA_HORARIOS,
        "meta_pixel_id": (settings.META_PIXEL_ID or "").strip(),
        "meta_domain_verification": (settings.META_DOMAIN_VERIFICATION or "").strip(),
        "debug": bool(settings.DEBUG),
    }
