import os
import time
import html
import logging
from logging.handlers import RotatingFileHandler

# Fijar zona horaria del proceso a Argentina antes de inicializar logs/timers
os.environ.setdefault("TZ", "America/Argentina/Buenos_Aires")
if hasattr(time, "tzset"):
    time.tzset()

from contextlib import asynccontextmanager
from urllib.parse import quote
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import RedirectResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings, BASE_DIR
from app.database import init_db_pool, close_db_pool, ensure_schema_migrations
from app.templating import templates
from app.security import (
    SESSION_COOKIE_NAME,
    admin_auth_enabled,
    is_public_path,
    is_safe_next_url,
    verify_same_origin,
    verify_session_token,
    verify_admin_credentials,
    create_session_token,
    check_login_rate_limit,
    record_failed_login,
    clear_failed_logins,
    get_client_ip,
)
from app.services.scheduler import iniciar_scheduler, detener_scheduler
from app.routers import abm, productos, stock, ventas, compras, devoluciones, dashboard, reportes, ecommerce

# Configuración del Logging
settings.log_path  # asegura creación del directorio logs/
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(settings.log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Ciclo de vida de la aplicación: inicializa y libera recursos."""
    logger.info("Iniciando aplicación de Marroquinería...")
    settings.upload_path  # asegura creación de app/static/uploads/
    try:
        init_db_pool()
        ensure_schema_migrations()
        iniciar_scheduler()
    except Exception as e:
        logger.warning(
            "No se pudo conectar a la base de datos o iniciar scheduler (%s). "
            "Asegúrese de configurar el archivo .env correctamente.",
            e
        )
    yield
    logger.info("Apagando aplicación de Marroquinería...")
    detener_scheduler()
    close_db_pool()


app = FastAPI(
    title="C&F Multitienda - Gestión y Tienda Online",
    description="Sistema de gestión comercial y e-commerce para C&F Multitienda",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

# Montar archivos estáticos
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")


@app.middleware("http")
async def security_and_admin_guard(request: Request, call_next):
    """
    1. Protege todas las rutas de administración y POS cuando ADMIN_PASSWORD está definida.
    2. Protege mutaciones del panel contra CSRF por verificación de Origin/Referer.
    3. Agrega encabezados de seguridad HTTP, Cache-Control en rutas sensibles y UTF-8.
    """
    path = request.url.path
    is_public = is_public_path(path)
    if admin_auth_enabled() and not is_public:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not verify_session_token(token):
            accept_hdr = request.headers.get("accept", "").lower()
            is_api = path.startswith("/api/") or request.method != "GET" or "application/json" in accept_hdr
            if is_api:
                return JSONResponse(status_code=401, content={"detail": "Sesión de administrador requerida."})
            next_param = quote(path + (f"?{request.url.query}" if request.url.query else ""))
            return RedirectResponse(url=f"/login?next={next_param}", status_code=302)

        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not verify_same_origin(request):
            return JSONResponse(
                status_code=403,
                content={"detail": "Solicitud bloqueada por protección CSRF (origen inválido)."},
            )

    response = await call_next(request)
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("text/html") and "charset=" not in content_type.lower():
        response.headers["content-type"] = "text/html; charset=utf-8"

    if (not is_public) or path == "/login" or path.startswith("/tienda/pedido/"):
        response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate, private")
        response.headers.setdefault("Pragma", "no-cache")

    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "object-src 'none'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://connect.facebook.net https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
        "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com data:; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self' https://www.facebook.com https://connect.facebook.net https://api.mercadopago.com; "
        "frame-ancestors 'self';"
    )
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), payment=(self), camera=(self)")
    return response


def _is_https_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme or "").split(",")[0].strip().lower()
    if proto == "https":
        return True
    host = (request.url.hostname or "").lower()
    return (not settings.DEBUG) and host not in ("127.0.0.1", "localhost", "testserver")


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request, next: str = "/dashboard"):
    safe_next = is_safe_next_url(next)
    if not admin_auth_enabled() or verify_session_token(request.cookies.get(SESSION_COOKIE_NAME)):
        return RedirectResponse(url=safe_next, status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "next_url": safe_next, "error": None})


@app.post("/login", response_class=HTMLResponse, include_in_schema=False)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...), next: str = Form("/dashboard")):
    client_ip = get_client_ip(request)
    safe_next = is_safe_next_url(next)
    try:
        check_login_rate_limit(client_ip)
    except HTTPException as exc:
        return templates.TemplateResponse(
            "login.html", {"request": request, "next_url": safe_next, "error": exc.detail}, status_code=429
        )

    if not verify_admin_credentials(username, password):
        record_failed_login(client_ip)
        return templates.TemplateResponse(
            "login.html", {"request": request, "next_url": safe_next, "error": "Usuario o contraseña incorrectos."}, status_code=401
        )

    clear_failed_logins(client_ip)
    token = create_session_token(username.strip())
    resp = RedirectResponse(url=safe_next, status_code=303)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        max_age=86400 * 7,
    )
    return resp


@app.get("/logout", include_in_schema=False)
@app.post("/logout", include_in_schema=False)
def logout(request: Request):
    resp = RedirectResponse(url="/login", status_code=302)
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


# Incluir routers
app.include_router(dashboard.router)
app.include_router(abm.router)
app.include_router(productos.router)
app.include_router(stock.router)
app.include_router(ventas.router)
app.include_router(compras.router)
app.include_router(devoluciones.router)
app.include_router(reportes.router)
app.include_router(ecommerce.router)


# Redirección de la raíz a la Tienda Pública
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/tienda")


@app.get("/health", include_in_schema=False)
def health_check():
    """Endpoint liviano para keep-alive / UptimeRobot para evitar que Render se duerma."""
    return {"status": "ok", "app": "marroquineria-cyf"}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Manejo de errores: oculta detalles internos en producción y escapa HTML en modo debug."""
    import traceback
    logger.exception("Error procesando solicitud en %s: %s", request.url.path, exc)

    accept_header = request.headers.get("accept", "").lower()
    wants_json = (
        request.url.path.startswith("/api/")
        or request.method in ("DELETE", "PUT", "PATCH", "POST")
        or "application/json" in accept_header
    )
    if wants_json:
        detail_msg = f"Error interno del servidor: {str(exc)}" if settings.DEBUG else "Error interno del servidor"
        return JSONResponse(
            status_code=500,
            content={"detail": detail_msg}
        )

    if not settings.DEBUG:
        return HTMLResponse(
            content="""
            <!DOCTYPE html>
            <html lang="es">
            <head><meta charset="utf-8"><title>Error del Servidor</title></head>
            <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f7fafc; padding: 40px 20px;">
                <div style="max-width: 600px; margin: 0 auto; background: white; padding: 30px; border-radius: 12px; box-shadow: 0 4px 15px rgba(0,0,0,0.05); border-left: 5px solid #e53e3e;">
                    <h3 style="color: #9b2c2c; margin-top: 0;">Error interno del servidor (500)</h3>
                    <p style="color: #4a5568; margin-bottom: 0;">Ocurrió un error inesperado al procesar la solicitud. Por favor, intentá nuevamente más tarde.</p>
                </div>
            </body>
            </html>
            """,
            status_code=500
        )

    safe_path = html.escape(str(request.url.path))
    safe_exc = html.escape(str(exc))
    safe_tb = html.escape(traceback.format_exc())
    return HTMLResponse(
        content=f"""
        <!DOCTYPE html>
        <html lang="es">
        <head><meta charset="utf-8"><title>Error del Servidor</title></head>
        <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f7fafc; padding: 40px 20px;">
            <div style="max-width: 800px; margin: 0 auto; background: white; padding: 30px; border-radius: 12px; box-shadow: 0 4px 15px rgba(0,0,0,0.05); border-left: 5px solid #e53e3e;">
                <h3 style="color: #9b2c2c; margin-top: 0;">Error interno en el servidor (500)</h3>
                <p><strong>Ruta:</strong> <code>{safe_path}</code></p>
                <p><strong>Mensaje:</strong> <span style="color: #c53030; font-weight: 600;">{safe_exc}</span></p>
                <details style="margin-top: 20px;" open>
                    <summary style="cursor: pointer; color: #4a5568; font-weight: 500;">Detalle técnico (Traceback):</summary>
                    <pre style="background: #2d3748; color: #e2e8f0; padding: 15px; border-radius: 8px; overflow-x: auto; font-size: 12px; margin-top: 10px; line-height: 1.4;">{safe_tb}</pre>
                </details>
            </div>
        </body>
        </html>
        """,
        status_code=500
    )
