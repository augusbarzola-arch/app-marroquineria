import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


APP_TIMEZONE_NAME = "America/Argentina/Buenos_Aires"
ARGENTINA_TZ = timezone(timedelta(hours=-3), name=APP_TIMEZONE_NAME)


def now_ar() -> datetime:
    """Devuelve la fecha y hora actual en horario de Argentina (UTC-3)."""
    return datetime.now(ARGENTINA_TZ)


# Directorio raíz del proyecto
BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Configuración general del sistema cargada desde variables de entorno."""

    # Conexión a PostgreSQL (local o nube como Supabase)
    DATABASE_URL: Optional[str] = None
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "marroquineria"
    DB_USER: str = "postgres"
    DB_PASSWORD: str = ""
    DB_MIN_CONN: int = 1
    DB_MAX_CONN: int = 10

    # Servidor FastAPI / Uvicorn (soporte para Render/Railway)
    PORT: Optional[int] = None
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    DEBUG: bool = False
    BASE_URL: str = "http://127.0.0.1:8000"

    # Logging
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "logs/app.log"

    # Mercado Pago
    MP_ACCESS_TOKEN: str = ""
    MP_WEBHOOK_SECRET: str = ""
    MP_PAYMENT_LINK: str = ""

    # Seguridad Panel Admin / POS (obligatorios en entorno; fail-closed al iniciar)
    ADMIN_USER: str = "admin"
    ADMIN_PASSWORD: str
    ADMIN_SESSION_SECRET: str

    # Datos bancarios para transferencias
    BANK_ALIAS: str = "cyf.barzola"
    BANK_CBU: str = "0000003100010000000000"
    BANK_TITULAR: str = "Augusto Barzola"
    BANK_BANCO: str = "Banco de Entre Ríos"

    # Redes Sociales, Contacto y Datos del Local (variables de entorno, nunca hardcodeado)
    WHATSAPP_NUMERO: str = ""
    INSTAGRAM_USUARIO: str = ""
    FACEBOOK_PAGINA: str = ""
    TIENDA_DIRECCION: str = "Paraná, Entre Ríos, Argentina"
    TIENDA_HORARIOS: str = "Lunes a Sábados de 9:00 a 13:00 y 16:30 a 20:30 hs"

    # Meta Business / Pixel (se configuran en Render para producción)
    META_PIXEL_ID: str = ""
    META_DOMAIN_VERIFICATION: str = ""

    # Envíos en Paraná y Alrededores (Moto Uber / Didi)
    ENVIO_GRATIS_MINIMO: Decimal = Decimal("30000.00")
    COSTO_ENVIO_PARANA: Decimal = Decimal("3000.00")
    COSTO_ENVIO_ALREDEDORES: Decimal = Decimal("4000.00")
    COSTO_ENVIO_CENTRO: Decimal = Decimal("3000.00")
    COSTO_ENVIO_NORTE: Decimal = Decimal("3000.00")
    COSTO_ENVIO_SUR: Decimal = Decimal("3000.00")

    # Notificaciones por Correo (SMTP)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    NOTIFICATION_EMAIL: str = "dueno@marroquineria.com"

    # Almacenamiento local de archivos (comprobantes y fotos de productos)
    UPLOAD_FOLDER: str = "app/static/uploads"

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    @model_validator(mode="after")
    def _validate_required_security_secrets(self) -> "Settings":
        """Falla al iniciar (fail-closed) si faltan secretos obligatorios de autenticación."""
        if not (self.ADMIN_PASSWORD or "").strip():
            raise ValueError("ADMIN_PASSWORD debe estar definido en el entorno (hash bcrypt).")
        if not (self.ADMIN_SESSION_SECRET or "").strip():
            raise ValueError("ADMIN_SESSION_SECRET debe estar definido en el entorno.")
        return self

    @property
    def server_port(self) -> int:
        """Puerto para uvicorn (toma PORT de Render/Railway si está definido)."""
        return self.PORT or self.APP_PORT

    @property
    def db_params(self) -> dict:
        """Retorna el diccionario con los parámetros de conexión para psycopg2."""
        return {
            "host": self.DB_HOST,
            "port": self.DB_PORT,
            "dbname": self.DB_NAME,
            "user": self.DB_USER,
            "password": self.DB_PASSWORD,
            "client_encoding": "UTF8",
        }

    @property
    def log_path(self) -> Path:
        """Retorna la ruta absoluta al archivo de logs y asegura su carpeta."""
        full_path = BASE_DIR / self.LOG_FILE
        full_path.parent.mkdir(parents=True, exist_ok=True)
        return full_path

    @property
    def upload_path(self) -> Path:
        """Ruta al directorio de uploads."""
        path = BASE_DIR / self.UPLOAD_FOLDER
        path.mkdir(parents=True, exist_ok=True)
        (path / "productos").mkdir(parents=True, exist_ok=True)
        (path / "comprobantes").mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()
