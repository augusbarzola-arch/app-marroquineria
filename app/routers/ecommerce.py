import os
import csv
import io
import shutil
import uuid
import urllib.parse
from typing import Optional
from pathlib import Path
from fastapi import APIRouter, Request, HTTPException, Query, Header, status, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.config import settings
from app.social_config import build_whatsapp_url
from app.security import read_validated_upload
from app.templating import templates
from app.database import DatabaseError, RecordNotFoundError
from app.models.ecommerce import (
    CheckoutTransferenciaCreate,
    CheckoutMercadoPagoCreate
)
from app.repositories.ecommerce_repo import EcommerceRepository
from app.repositories.categoria_repo import CategoriaRepository
from app.services.ecommerce_service import EcommerceService

router = APIRouter(tags=["E-Commerce"])
PAGE_SIZE = 12


# ============================================================================
# VISTAS HTML - TIENDA PÚBLICA
# ============================================================================

@router.get("/tienda", response_class=HTMLResponse)
def tienda_catalogo(
    request: Request,
    page: int = Query(1, ge=1),
    categoria: Optional[int] = None,
    q: Optional[str] = None
):
    """Catálogo público de la tienda con precios web y 20% OFF en transferencia."""
    offset = (page - 1) * PAGE_SIZE
    total = EcommerceRepository.count_productos_tienda(id_categoria=categoria, search=q)
    productos_db = EcommerceRepository.get_productos_tienda(
        id_categoria=categoria,
        search=q,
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
    categorias = CategoriaRepository.get_all()

    return templates.TemplateResponse(
        "tienda/catalogo.html",
        {
            "request": request,
            "productos": productos,
            "categorias": categorias,
            "selected_categoria": categoria,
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
    if not EcommerceService.verificar_token_pedido(codigo, token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso no autorizado al pedido. Token inválido o faltante.",
        )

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


@router.get("/api/tienda/catalogo.csv", include_in_schema=True)
@router.get("/tienda/catalogo.csv", include_in_schema=False)
def api_catalogo_meta_csv(request: Request):
    """
    Feed dinámico en formato CSV compatible con Meta Commerce Manager (Facebook / Instagram Shopping).
    Refleja automáticamente cualquier alta, edición o cambio de stock en Supabase.
    """
    base_url = _resolve_public_base_url(request)
    productos = EcommerceRepository.get_productos_tienda(limit=5000, offset=0)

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
    ])

    for p in productos:
        precios = EcommerceService.calcular_precios(p["precio_base"])
        prod_id = (p.get("sku") or f"PROD-{p['id_producto']}").strip()
        title = (p.get("nombre_producto") or "").strip()
        desc = (p.get("descripcion") or "").strip()
        if not desc:
            desc = f"{title} - {p['nombre_categoria']} ({p['nombre_material']}) disponible en C&F Multitienda, Paraná."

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
            _map_google_product_category(p.get("nombre_categoria", "")),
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
def api_checkout_transferencia(datos: CheckoutTransferenciaCreate):
    """Procesa el carrito con transferencia bancaria (20% OFF) y genera orden pendiente."""
    try:
        resultado = EcommerceService.checkout_transferencia(datos)
        return resultado
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/api/tienda/checkout/mercadopago")
def api_checkout_mercadopago(datos: CheckoutMercadoPagoCreate):
    """Genera preferencia de Mercado Pago Checkout Pro con Precio Lista Web."""
    try:
        resultado = EcommerceService.checkout_mercadopago(datos)
        return resultado
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/api/tienda/pedidos/{codigo}/comprobante")
async def api_subir_comprobante(
    codigo: str,
    comprobante: UploadFile = File(...),
    token: Optional[str] = Query(None, alias="token"),
    x_order_token: Optional[str] = Header(None, alias="X-Order-Token"),
    token_form: Optional[str] = Form(None, alias="token"),
):
    """Permite al cliente subir la foto o PDF del comprobante validando token HMAC y magic bytes."""
    if not EcommerceService.verificar_token_pedido(codigo, token or x_order_token or token_form):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso no autorizado al pedido. Token inválido o faltante.",
        )

    pedido = EcommerceRepository.get_pedido_by_codigo(codigo)
    if not pedido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")

    content, ext = await read_validated_upload(comprobante, allow_pdf=True)

    upload_folder = settings.upload_path / "comprobantes"
    nuevo_nombre = f"comp_{codigo}_{uuid.uuid4().hex[:6]}{ext}"
    destino = upload_folder / nuevo_nombre

    with open(destino, "wb") as buffer:
        buffer.write(content)

    url_relativa = f"/static/uploads/comprobantes/{nuevo_nombre}"

    from app.database import get_db_cursor
    with get_db_cursor(commit=True) as cur:
        cur.execute("UPDATE pedido_web SET comprobante_url = %s WHERE id_pedido = %s", (url_relativa, pedido["id_pedido"]))

    return {"status": "ok", "url": url_relativa, "message": "Comprobante cargado correctamente."}


@router.post("/api/tienda/webhook/mercadopago")
async def api_webhook_mercadopago(request: Request):
    """Webhook oficial de Mercado Pago: valida firma, asegura idempotencia y descuenta stock."""
    try:
        payload = await request.json()
    except Exception:
        payload = {}

    x_signature = request.headers.get("x-signature")
    res = EcommerceService.procesar_webhook_mercadopago(payload, x_signature)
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
    """Permite marcar pedido como 'ENVIADO' (despachado con Moto Uber) o 'CANCELADO'."""
    if nuevo_estado not in ["PENDIENTE_PAGO", "PAGADO", "ENVIADO", "CANCELADO"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Estado inválido")

    from app.database import get_db_cursor
    with get_db_cursor(commit=True) as cur:
        cur.execute("UPDATE pedido_web SET estado = %s WHERE id_pedido = %s", (nuevo_estado, id_pedido))

    return RedirectResponse(url=f"/admin/ecommerce/pedidos/{id_pedido}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/ecommerce/productos/{id_producto}/imagenes")
async def admin_subir_imagen_producto(id_producto: int, imagen: UploadFile = File(...), es_portada: bool = Form(False)):
    """Sube una foto de producto a disco local validando magic bytes."""
    content, ext = await read_validated_upload(imagen, allow_pdf=False)

    upload_folder = settings.upload_path / "productos"
    nuevo_nombre = f"prod_{id_producto}_{uuid.uuid4().hex[:8]}{ext}"
    destino = upload_folder / nuevo_nombre

    with open(destino, "wb") as buffer:
        buffer.write(content)

    url_relativa = f"/static/uploads/productos/{nuevo_nombre}"
    id_img = EcommerceRepository.guardar_imagen(id_producto, url_relativa, es_portada=es_portada)

    return JSONResponse(content={"status": "ok", "id_imagen": id_img, "url": url_relativa})


@router.delete("/admin/ecommerce/imagenes/{id_imagen}")
def admin_eliminar_imagen(id_imagen: int):
    """Elimina una imagen asociada al producto."""
    ok = EcommerceRepository.eliminar_imagen(id_imagen)
    return JSONResponse(content={"status": "ok" if ok else "error"})
