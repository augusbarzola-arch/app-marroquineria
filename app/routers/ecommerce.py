import os
import re
import csv
import io
import shutil
import uuid
import urllib.parse
from typing import Optional
from pathlib import Path
from fastapi import APIRouter, Request, HTTPException, Query, Header, status, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, FileResponse

from app.config import settings
from app.social_config import build_whatsapp_url
from app.security import (
    SESSION_COOKIE_NAME,
    check_rate_limit,
    get_client_ip,
    read_validated_upload,
    verify_session_token,
)
from app.templating import templates
from app.database import DatabaseError, RecordNotFoundError
from app.models.ecommerce import (
    CheckoutTransferenciaCreate,
    CheckoutMercadoPagoCreate
)
from app.repositories.ecommerce_repo import EcommerceRepository
from app.repositories.categoria_repo import CategoriaRepository
from app.services.ecommerce_service import EcommerceService
from app.services.media_service import MediaService

router = APIRouter(tags=["E-Commerce"])
PAGE_SIZE = 12
_VALID_ORDER_CODE = re.compile(r"^[A-Za-z0-9_-]{4,40}$")


def _validate_order_code(codigo: str) -> str:
    cleaned = (codigo or "").strip()
    if not _VALID_ORDER_CODE.fullmatch(cleaned):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Código de pedido inválido.")
    return cleaned


# ============================================================================
# VISTAS HTML - TIENDA PÚBLICA
# ============================================================================

@router.get("/tienda", response_class=HTMLResponse)
def tienda_catalogo(
    request: Request,
    page: int = Query(1, ge=1),
    categoria: Optional[int] = None,
    genero: Optional[str] = None,
    q: Optional[str] = None
):
    """Catálogo público de la tienda con precios web, filtro por género y 20% OFF en transferencia."""
    clean_genero = (
        genero.strip().lower()
        if genero and genero.strip().lower() in ("hombre", "mujer")
        else None
    )

    offset = (page - 1) * PAGE_SIZE
    total = EcommerceRepository.count_productos_tienda(
        id_categoria=categoria,
        search=q,
        genero=clean_genero,
    )
    productos_db = EcommerceRepository.get_productos_tienda(
        id_categoria=categoria,
        search=q,
        genero=clean_genero,
        limit=PAGE_SIZE,
        offset=offset
    )

    # Inyectar estructura de precios calculada a cada producto
    productos = []
    for p in productos_db:
        precios = EcommerceService.calcular_precios(p["precio_base"])
        p["precios"] = precios
        productos.append(p)

    total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE if total > 0 else 1
    categorias_all = EcommerceRepository.get_categorias_tienda(genero=clean_genero)
    if clean_genero:
        categorias = [
            c for c in categorias_all
            if c.get("cantidad_productos", 0) > 0 or (categoria and c["id_categoria"] == categoria)
        ]
        if not categorias:
            categorias = categorias_all
    else:
        categorias = categorias_all

    return templates.TemplateResponse(
        "tienda/catalogo.html",
        {
            "request": request,
            "productos": productos,
            "categorias": categorias,
            "selected_categoria": categoria,
            "selected_genero": clean_genero,
            "search_query": q or "",
            "current_page": page,
            "total_pages": total_pages,
            "total_productos": total,
            "envio_gratis_minimo": settings.ENVIO_GRATIS_MINIMO
        }
    )


@router.get("/tienda/producto/{id_producto}", response_class=HTMLResponse)
def tienda_producto_detalle(request: Request, id_producto: int):
    """Ficha detallada del producto con galería de fotos, variantes y precios."""
    producto = EcommerceRepository.get_producto_detalle(id_producto)
    if not producto:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Producto no encontrado")

    precios = EcommerceService.calcular_precios(producto["precio_base"])
    producto["precios"] = precios

    return templates.TemplateResponse(
        "tienda/producto.html",
        {
            "request": request,
            "producto": producto,
            "envio_gratis_minimo": settings.ENVIO_GRATIS_MINIMO
        }
    )


@router.get("/tienda/carrito", response_class=HTMLResponse)
def tienda_carrito(request: Request):
    """Página de Carrito y Checkout con selector de método de pago y zonas de entrega."""
    return templates.TemplateResponse(
        "tienda/carrito.html",
        {
            "request": request,
            "envio_gratis_minimo": settings.ENVIO_GRATIS_MINIMO,
            "costo_parana": settings.COSTO_ENVIO_PARANA,
            "costo_alrededores": settings.COSTO_ENVIO_ALREDEDORES,
            "costo_centro": settings.COSTO_ENVIO_CENTRO,
            "costo_norte": settings.COSTO_ENVIO_NORTE,
            "costo_sur": settings.COSTO_ENVIO_SUR,
            "bank_alias": settings.BANK_ALIAS,
            "bank_cbu": settings.BANK_CBU,
            "bank_titular": settings.BANK_TITULAR,
            "bank_banco": settings.BANK_BANCO,
            "whatsapp_numero": settings.WHATSAPP_NUMERO
        }
    )


@router.get("/tienda/pedido/{codigo}", response_class=HTMLResponse)
def tienda_pedido_seguimiento(
    request: Request,
    codigo: str,
    token: Optional[str] = Query(None, alias="token"),
    status_param: Optional[str] = Query(None, alias="status"),
):
    """Página de estado del pedido, datos bancarios para transferencia y subida de comprobante."""
    check_rate_limit(
        "pedido_view",
        get_client_ip(request),
        30,
        300,
        "Demasiadas consultas de seguimiento. Esperá unos minutos.",
    )
    codigo = _validate_order_code(codigo)
    if not EcommerceService.verificar_token_pedido(codigo, token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso no autorizado al pedido. Token inválido o faltante.",
        )

    EcommerceService.expirar_pedido_si_vencido(codigo)
    pedido = EcommerceRepository.get_pedido_by_codigo(codigo)
    if not pedido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")

    # Generación de enlace dinámico de WhatsApp para envío de comprobante
    monto_total = float(pedido["total"])
    monto_str = f"${monto_total:,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")
    mensaje_wa = f"Hola, adjunto comprobante del pedido #{pedido['codigo_seguimiento']} por un total de {monto_str}"
    whatsapp_url = build_whatsapp_url(mensaje_wa)

    return templates.TemplateResponse(
        "tienda/pedido.html",
        {
            "request": request,
            "pedido": pedido,
            "status_param": status_param,
            "bank_alias": settings.BANK_ALIAS,
            "bank_cbu": settings.BANK_CBU,
            "bank_titular": settings.BANK_TITULAR,
            "bank_banco": settings.BANK_BANCO,
            "whatsapp_numero": settings.WHATSAPP_NUMERO,
            "whatsapp_url": whatsapp_url,
            "mp_payment_link": (settings.MP_PAYMENT_LINK or "").strip(),
            "tracking_token": token,
        }
    )


@router.get("/tienda/como-comprar", response_class=HTMLResponse)
def tienda_como_comprar(request: Request):
    """Guía rápida de cómo comprar en la tienda online."""
    return templates.TemplateResponse(
        "tienda/como_comprar.html",
        {
            "request": request,
            "envio_gratis_minimo": settings.ENVIO_GRATIS_MINIMO,
        }
    )


@router.get("/tienda/envios", response_class=HTMLResponse)
def tienda_envios(request: Request):
    """Información de envíos y entregas en Paraná y alrededores."""
    return templates.TemplateResponse(
        "tienda/envios.html",
        {
            "request": request,
            "envio_gratis_minimo": settings.ENVIO_GRATIS_MINIMO,
        }
    )


def _resolve_public_base_url(request: Request) -> str:
    """Resuelve la URL pública HTTPS de la tienda para feeds de Meta."""
    cfg_url = (settings.BASE_URL or "").strip().rstrip("/")
    if cfg_url and "127.0.0.1" not in cfg_url and "localhost" not in cfg_url:
        return cfg_url
    proto = request.headers.get("x-forwarded-proto", request.url.scheme or "https").split(",")[0].strip()
    host = request.headers.get("host", request.url.netloc)
    if host.endswith(".onrender.com"):
        proto = "https"
    return f"{proto}://{host}".rstrip("/")


def _map_google_product_category(nombre_categoria: str) -> str:
    cat = (nombre_categoria or "").lower()
    if "billetera" in cat:
        return "Apparel & Accessories > Handbag & Wallet Accessories > Wallets & Money Clips"
    if "mochila" in cat:
        return "Luggage & Bags > Backpacks"
    if "valija" in cat or "viaje" in cat:
        return "Luggage & Bags > Suitcases"
    if "cartera" in cat or "bolso" in cat:
        return "Apparel & Accessories > Handbags, Wallets & Cases > Handbags"
    if "riñonera" in cat or "portafolio" in cat:
        return "Luggage & Bags > Waist Packs"
    if "electrónica" in cat or "electronica" in cat or "accesorio" in cat:
        return "Apparel & Accessories > Handbag & Wallet Accessories"
    return "Luggage & Bags"


def _map_meta_gender(genero: Optional[str]) -> tuple[str, str]:
    """Devuelve (gender_meta, etiqueta_visible) para el feed de Meta/WhatsApp."""
    clean = (genero or "").strip().lower()
    if clean == "mujer":
        return ("female", "Mujer")
    if clean == "hombre":
        return ("male", "Hombre")
    if clean == "unisex":
        return ("unisex", "Unisex")
    return ("", "")


@router.get("/api/tienda/catalogo.csv", include_in_schema=True)
@router.get("/tienda/catalogo.csv", include_in_schema=False)
def api_catalogo_meta_csv(
    request: Request,
    genero: Optional[str] = Query(default=None),
    categoria: Optional[str] = Query(default=None),
):
    """
    Feed dinámico en formato CSV compatible con Meta Commerce Manager (Facebook / Instagram / WhatsApp).
    Incluye categoría, género, tipo de producto y etiquetas personalizadas para armar Conjuntos/Colecciones.
    """
    base_url = _resolve_public_base_url(request)
    clean_genero = (genero or "").strip().lower()
    genero_filter = clean_genero if clean_genero in ("hombre", "mujer") else None

    productos = EcommerceRepository.get_productos_tienda(
        genero=genero_filter,
        limit=5000,
        offset=0,
    )

    clean_cat = (categoria or "").strip()
    if clean_cat:
        if clean_cat.isdigit():
            productos = [p for p in productos if str(p.get("id_categoria") or "") == clean_cat]
        else:
            cat_lower = clean_cat.lower()
            productos = [
                p
                for p in productos
                if (p.get("nombre_categoria") or "").strip().lower() == cat_lower
            ]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "id",
        "title",
        "description",
        "availability",
        "condition",
        "price",
        "link",
        "image_link",
        "brand",
        "google_product_category",
        "product_type",
        "gender",
        "custom_label_0",
        "custom_label_1",
        "custom_label_2",
    ])

    for p in productos:
        precios = EcommerceService.calcular_precios(p["precio_base"])
        prod_id = (p.get("sku") or f"PROD-{p['id_producto']}").strip()
        title = (p.get("nombre_producto") or "").strip()
        cat_name = (p.get("nombre_categoria") or "").strip()
        mat_name = (p.get("nombre_material") or "").strip()
        meta_gender, genero_label = _map_meta_gender(p.get("genero"))
        product_type = f"{genero_label} > {cat_name}" if (genero_label and cat_name) else cat_name

        desc = (p.get("descripcion") or "").strip()
        if not desc:
            desc = f"{title} - {cat_name} ({mat_name}) disponible en C&F Multitienda, Paraná."

        availability = "in stock" if (p.get("stock_total") or 0) > 0 else "out of stock"
        price_str = f"{precios['precio_lista_web']:.2f} ARS"
        link = f"{base_url}/tienda/producto/{p['id_producto']}"

        img = (p.get("imagen_portada") or "").strip()
        if img.startswith("http://"):
            img = "https://" + img[7:]
        elif img.startswith("/"):
            img = f"{base_url}{img}"
        elif not img:
            img = f"{base_url}/static/img/logo.jpg"

        writer.writerow([
            prod_id,
            title,
            desc[:5000],
            availability,
            "new",
            price_str,
            link,
            img,
            "C&F Multitienda",
            _map_google_product_category(cat_name),
            product_type,
            meta_gender,
            cat_name,
            genero_label,
            mat_name,
        ])

    return Response(
        content=output.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, must-revalidate",
            "Content-Disposition": 'inline; filename="catalogo_cyf_multitienda.csv"',
        },
    )


# ============================================================================
# ENDPOINTS REST PÚBLICOS - E-COMMERCE
# ============================================================================

@router.post("/api/tienda/checkout/transferencia")
def api_checkout_transferencia(request: Request, datos: CheckoutTransferenciaCreate):
    """Procesa el carrito con transferencia bancaria (20% OFF) y genera orden pendiente."""
    check_rate_limit(
        "checkout",
        get_client_ip(request),
        6,
        600,
        "Demasiados pedidos seguidos. Esperá unos minutos antes de reintentar.",
    )
    try:
        resultado = EcommerceService.checkout_transferencia(datos)
        return resultado
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/api/tienda/checkout/mercadopago")
def api_checkout_mercadopago(request: Request, datos: CheckoutMercadoPagoCreate):
    """Genera preferencia de Mercado Pago Checkout Pro con Precio Lista Web."""
    check_rate_limit(
        "checkout",
        get_client_ip(request),
        6,
        600,
        "Demasiados pedidos seguidos. Esperá unos minutos antes de reintentar.",
    )
    try:
        resultado = EcommerceService.checkout_mercadopago(datos)
        return resultado
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/api/tienda/pedidos/{codigo}/comprobante")
async def api_subir_comprobante(
    request: Request,
    codigo: str,
    comprobante: UploadFile = File(...),
    token: Optional[str] = Query(None, alias="token"),
    x_order_token: Optional[str] = Header(None, alias="X-Order-Token"),
    token_form: Optional[str] = Form(None, alias="token"),
):
    """Permite al cliente subir la foto o PDF del comprobante validando token HMAC y magic bytes."""
    check_rate_limit(
        "comprobante_upload",
        get_client_ip(request),
        10,
        900,
        "Demasiados intentos de carga de comprobante. Esperá unos minutos.",
    )
    codigo = _validate_order_code(codigo)
    if not EcommerceService.verificar_token_pedido(codigo, token or x_order_token or token_form):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso no autorizado al pedido. Token inválido o faltante.",
        )

    pedido = EcommerceRepository.get_pedido_by_codigo(codigo)
    if not pedido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")

    if pedido.get("estado") in ("PAGADO", "ENVIADO", "CANCELADO"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se pueden subir comprobantes para un pedido ya cerrado.",
        )

    content, ext = await read_validated_upload(comprobante, allow_pdf=True)
    old_media_id = MediaService.extract_media_id(pedido.get("comprobante_url"))
    saved = MediaService.save_media(content, ext, tipo="comprobante", prefix="comp")

    from app.database import get_db_cursor
    with get_db_cursor(commit=True) as cur:
        cur.execute("UPDATE pedido_web SET comprobante_url = %s WHERE id_pedido = %s", (saved["url"], pedido["id_pedido"]))

    if old_media_id:
        MediaService.delete_media(old_media_id)

    return {
        "status": "ok",
        "url": f"/api/tienda/pedidos/{codigo}/comprobante",
        "message": "Comprobante cargado correctamente.",
    }


@router.get("/api/tienda/media/{id_media}")
def api_ver_media_producto(request: Request, id_media: str):
    """Sirve imágenes públicas de productos almacenadas en la base de datos (nunca comprobantes)."""
    media = MediaService.get_media(id_media, tipo="producto")
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Imagen no encontrada.")

    etag = f'"{media["id_media"]}"'
    if_none_match = request.headers.get("if-none-match", "")
    if etag in if_none_match or media["id_media"] == if_none_match.strip().strip('"'):
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={
                "ETag": etag,
                "Cache-Control": "public, max-age=31536000, immutable",
            },
        )

    return Response(
        content=media["datos"],
        media_type=media["content_type"],
        headers={
            "ETag": etag,
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/api/tienda/pedidos/{codigo}/comprobante")
def api_ver_comprobante(
    request: Request,
    codigo: str,
    token: Optional[str] = Query(None, alias="token"),
    x_order_token: Optional[str] = Header(None, alias="X-Order-Token"),
):
    """Sirve el comprobante de un pedido solo a un administrador autenticado o al cliente con token válido."""
    codigo = _validate_order_code(codigo)
    admin_ok = bool(verify_session_token(request.cookies.get(SESSION_COOKIE_NAME)))
    order_ok = EcommerceService.verificar_token_pedido(codigo, token or x_order_token)
    if not (admin_ok or order_ok):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acceso no autorizado al comprobante.")

    pedido = EcommerceRepository.get_pedido_by_codigo(codigo)
    if not pedido or not pedido.get("comprobante_url"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comprobante no encontrado.")

    media_id = MediaService.extract_media_id(pedido["comprobante_url"])
    if media_id:
        media = MediaService.get_media(media_id, tipo="comprobante")
        if not media:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comprobante no encontrado.")
        return Response(
            content=media["datos"],
            media_type=media["content_type"],
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'inline; filename="{media["nombre_archivo"]}"',
            },
        )

    filename = Path(pedido["comprobante_url"]).name
    upload_folder = (settings.upload_path / "comprobantes").resolve()
    target = (upload_folder / filename).resolve()
    if target.parent != upload_folder or not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Archivo de comprobante no encontrado.")

    return FileResponse(
        target,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/api/tienda/pedidos/{codigo}/confirmar-whatsapp")
def api_confirmar_whatsapp(
    request: Request,
    codigo: str,
    token: Optional[str] = Query(None, alias="token"),
    x_order_token: Optional[str] = Header(None, alias="X-Order-Token"),
):
    """Detiene el contador de 10 minutos cuando el cliente envía el comprobante por WhatsApp."""
    check_rate_limit(
        "comprobante_upload",
        get_client_ip(request),
        15,
        900,
        "Demasiadas solicitudes seguidas. Esperá unos minutos.",
    )
    codigo = _validate_order_code(codigo)
    if not EcommerceService.verificar_token_pedido(codigo, token or x_order_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token de pedido inválido.")
    try:
        return EcommerceService.marcar_comprobante_whatsapp(codigo)
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except DatabaseError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/api/tienda/pedidos/{codigo}/expirar")
def api_expirar_pedido(
    request: Request,
    codigo: str,
    token: Optional[str] = Query(None, alias="token"),
    x_order_token: Optional[str] = Header(None, alias="X-Order-Token"),
):
    """Cancela automáticamente el pedido si el contador de 10 minutos llegó a cero sin comprobante."""
    check_rate_limit(
        "pedido_view",
        get_client_ip(request),
        30,
        300,
        "Demasiadas solicitudes seguidas.",
    )
    codigo = _validate_order_code(codigo)
    if not EcommerceService.verificar_token_pedido(codigo, token or x_order_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token de pedido inválido.")

    expired = EcommerceService.expirar_pedido_si_vencido(codigo)
    pedido = EcommerceRepository.get_pedido_by_codigo(codigo)
    if not pedido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado.")
    return {"expired": expired, "estado": pedido["estado"]}


@router.post("/api/tienda/webhook/mercadopago")
async def api_webhook_mercadopago(request: Request):
    """Webhook oficial de Mercado Pago: valida firma, asegura idempotencia y descuenta stock."""
    check_rate_limit(
        "mp_webhook",
        get_client_ip(request),
        60,
        60,
        "Demasiadas notificaciones en el webhook.",
    )
    try:
        payload = await request.json()
    except Exception:
        payload = {}

    x_signature = request.headers.get("x-signature")
    x_request_id = request.headers.get("x-request-id")
    res = EcommerceService.procesar_webhook_mercadopago(payload, x_signature, x_request_id)
    return JSONResponse(status_code=200, content=res)


# ============================================================================
# PANEL DE ADMINISTRACIÓN - E-COMMERCE
# ============================================================================

@router.get("/admin/ecommerce/pedidos", response_class=HTMLResponse)
def admin_pedidos_listado(
    request: Request,
    estado: Optional[str] = None,
    q: Optional[str] = None,
    page: int = Query(1, ge=1)
):
    """Panel de administración para auditar pedidos web y aprobar transferencias."""
    limit = 20
    offset = (page - 1) * limit
    total = EcommerceRepository.count_pedidos(estado=estado, search=q)
    pedidos = EcommerceRepository.get_pedidos(estado=estado, search=q, limit=limit, offset=offset)
    total_pages = (total + limit - 1) // limit if total > 0 else 1

    return templates.TemplateResponse(
        "admin/pedidos.html",
        {
            "request": request,
            "pedidos": pedidos,
            "estado_filtro": estado or "",
            "search_query": q or "",
            "current_page": page,
            "total_pages": total_pages,
            "total_pedidos": total,
            "active_menu": "pedidos_web"
        }
    )


@router.get("/admin/ecommerce/pedidos/{id_pedido}", response_class=HTMLResponse)
def admin_pedido_detalle(request: Request, id_pedido: int):
    """Vista detallada del pedido con botón de aprobación y visualización del comprobante."""
    pedido = EcommerceRepository.get_pedido_by_id(id_pedido)
    if not pedido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")

    return templates.TemplateResponse(
        "admin/pedido_detalle.html",
        {
            "request": request,
            "pedido": pedido,
            "active_menu": "pedidos_web"
        }
    )


@router.post("/admin/ecommerce/pedidos/{id_pedido}/aprobar")
def admin_aprobar_transferencia(id_pedido: int):
    """Acción de un clic para aprobar la transferencia bancaria y descontar el stock físico."""
    try:
        res = EcommerceService.aprobar_transferencia(id_pedido)
        return JSONResponse(content={"status": "ok", "message": "Pago aprobado con éxito. Stock descontado y venta registrada en POS.", "data": res})
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/admin/ecommerce/pedidos/{id_pedido}/estado")
def admin_cambiar_estado_pedido(id_pedido: int, nuevo_estado: str = Form(...)):
    """Permite cambiar el estado de un pedido, asienta la venta en POS al pasar a PAGADO/ENVIADO y restituye stock si se cancela."""
    if nuevo_estado not in ["PENDIENTE_PAGO", "PAGADO", "ENVIADO", "CANCELADO"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Estado inválido")

    from app.database import get_db_transaction
    with get_db_transaction() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT estado, metodo_pago, total, id_venta FROM pedido_web WHERE id_pedido = %s FOR UPDATE",
            (id_pedido,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")

        estado_actual, metodo_pago, total, id_venta_actual = row
        if estado_actual == "CANCELADO" and nuevo_estado != "CANCELADO":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se puede reactivar un pedido cancelado porque el stock ya fue restituido.",
            )

        cur.execute("UPDATE pedido_web SET estado = %s WHERE id_pedido = %s", (nuevo_estado, id_pedido))

        if nuevo_estado in ("PAGADO", "ENVIADO") and id_venta_actual is None:
            EcommerceService.asentar_venta_pos_desde_pedido(
                cur=cur,
                id_pedido=id_pedido,
                metodo_pago=metodo_pago or "TRANSFERENCIA",
                total=total,
            )

        if estado_actual == "PENDIENTE_PAGO" and nuevo_estado == "CANCELADO":
            cur.execute(
                """
                UPDATE variante_producto v
                SET stock_actual = v.stock_actual + d.cant_total
                FROM (
                    SELECT id_variante, SUM(cantidad) AS cant_total
                    FROM detalle_pedido_web
                    WHERE id_pedido = %s
                    GROUP BY id_variante
                ) d
                WHERE v.id_variante = d.id_variante
                """,
                (id_pedido,),
            )

    return RedirectResponse(url=f"/admin/ecommerce/pedidos/{id_pedido}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/ecommerce/productos/{id_producto}/imagenes")
async def admin_subir_imagen_producto(id_producto: int, imagen: UploadFile = File(...), es_portada: bool = Form(False)):
    """Sube y optimiza una foto de producto guardándola permanentemente en la base de datos."""
    content, ext = await read_validated_upload(imagen, allow_pdf=False)
    saved = MediaService.save_media(content, ext, tipo="producto", prefix=f"prod{id_producto}")
    id_img = EcommerceRepository.guardar_imagen(id_producto, saved["url"], es_portada=es_portada)
    return JSONResponse(content={"status": "ok", "id_imagen": id_img, "url": saved["url"]})


@router.delete("/admin/ecommerce/imagenes/{id_imagen}")
def admin_eliminar_imagen(id_imagen: int):
    """Elimina una imagen asociada al producto."""
    ok = EcommerceRepository.eliminar_imagen(id_imagen)
    return JSONResponse(content={"status": "ok" if ok else "error"})
