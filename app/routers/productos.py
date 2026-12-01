import math
import logging
import uuid
import shutil
from pathlib import Path
from typing import Optional, List
from pydantic import BaseModel, Field
from fastapi import APIRouter, Request, HTTPException, Query, status, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse

from app.config import settings
from app.templating import templates
from app.query_params import OptionalIntQuery, OptionalStrQuery
from app.database import (
    DatabaseError,
    RecordNotFoundError,
    UniqueConstraintError,
    ForeignKeyConstraintError,
)
from app.models.producto import ProductoCreate, ProductoUpdate
from app.models.variante import VarianteCreate, VarianteUpdate
from app.repositories.producto_repo import ProductoRepository
from app.repositories.variante_repo import VarianteRepository
from app.repositories.categoria_repo import CategoriaRepository
from app.repositories.material_repo import MaterialRepository
from app.repositories.color_repo import ColorRepository
from app.repositories.tamano_repo import TamanoRepository
from app.repositories.ecommerce_repo import EcommerceRepository
from app.services.producto_service import ProductoService
from app.services.scraper_service import ScraperService

logger = logging.getLogger("app.routers.productos")

router = APIRouter(tags=["Gestión de Productos"])
PAGE_SIZE = 10


# ============================================================================
# MODELOS PARA CARGADOR RÁPIDO
# ============================================================================

class VarianteCargaRapida(BaseModel):
    id_color: int
    id_tamano: int
    stock_actual: int = 0
    stock_minimo: int = 2


class ProductoCargaRapida(BaseModel):
    sku: Optional[str] = None
    nombre_producto: str
    descripcion: Optional[str] = None
    id_categoria: int
    id_material: int
    precio_costo: float
    precio_lista: float
    variantes: List[VarianteCargaRapida] = []
    imagenes: List[str] = []


# ============================================================================
# VISTAS HTML
# ============================================================================

@router.get("/productos", response_class=HTMLResponse)
def list_productos(
    request: Request,
    page: int = Query(1, ge=1),
    search: OptionalStrQuery = None,
    id_categoria: OptionalIntQuery = None,
    id_material: OptionalIntQuery = None
):
    """Listado paginado de productos con filtros por categoría, material y texto."""
    # Selects "Todos" envían "" y no deben romperse como int inválido.
    offset = (page - 1) * PAGE_SIZE
    total = ProductoRepository.count(
        search=search,
        id_categoria=id_categoria,
        id_material=id_material
    )
    items = ProductoRepository.get_all(
        search=search,
        id_categoria=id_categoria,
        id_material=id_material,
        limit=PAGE_SIZE,
        offset=offset
    )
    total_pages = math.ceil(total / PAGE_SIZE) if total > 0 else 1

    categorias = CategoriaRepository.get_all()
    materiales = MaterialRepository.get_all()

    return templates.TemplateResponse(
        "productos/listado.html",
        {
            "request": request,
            "items": items,
            "total": total,
            "current_page": page,
            "total_pages": total_pages,
            "search": search,
            "selected_categoria": id_categoria,
            "selected_material": id_material,
            "categorias": categorias,
            "materiales": materiales,
            "active_menu": "productos",
        }
    )


@router.get("/productos/nuevo", response_class=HTMLResponse)
def nuevo_producto_form(request: Request):
    """Formulario para la creación de un nuevo producto."""
    categorias = CategoriaRepository.get_all()
    materiales = MaterialRepository.get_all()
    return templates.TemplateResponse(
        "productos/form.html",
        {
            "request": request,
            "is_edit": False,
            "producto": None,
            "categorias": categorias,
            "materiales": materiales,
            "active_menu": "productos",
        }
    )


@router.get("/productos/{id_producto}/editar", response_class=HTMLResponse)
def editar_producto_form(request: Request, id_producto: int):
    """Formulario para la edición de un producto existente."""
    producto = ProductoRepository.get_by_id(id_producto)
    if not producto:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Producto no encontrado.")

    categorias = CategoriaRepository.get_all()
    materiales = MaterialRepository.get_all()
    return templates.TemplateResponse(
        "productos/form.html",
        {
            "request": request,
            "is_edit": True,
            "producto": producto,
            "categorias": categorias,
            "materiales": materiales,
            "active_menu": "productos",
        }
    )


@router.get("/productos/{id_producto}", response_class=HTMLResponse)
def detalle_producto(request: Request, id_producto: int):
    """Vista detallada del producto con sus variantes y opciones para agregar/editar."""
    try:
        detalle = ProductoService.obtener_detalle(id_producto)
    except RecordNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Producto no encontrado.")

    colores = ColorRepository.get_all()
    tamanos = TamanoRepository.get_all()
    prod_web = EcommerceRepository.get_producto_detalle(id_producto)
    imagenes = prod_web.get("imagenes", []) if prod_web else []

    return templates.TemplateResponse(
        "productos/detalle.html",
        {
            "request": request,
            "producto": detalle["producto"],
            "variantes": detalle["variantes"],
            "margen_porcentaje": detalle["margen_porcentaje"],
            "total_stock": detalle["total_stock"],
            "total_variantes": detalle["total_variantes"],
            "colores": colores,
            "tamanos": tamanos,
            "imagenes": imagenes,
            "active_menu": "productos",
        }
    )


# ============================================================================
# CARGADOR RÁPIDO & SCRAPER DE PROVEEDORES
# ============================================================================

@router.get("/admin/cargador-rapido", response_class=HTMLResponse)
def cargador_rapido_view(request: Request):
    """Vista de carga rápida asistida con scraping automático de proveedores."""
    categorias = CategoriaRepository.get_all()
    materiales = MaterialRepository.get_all()
    colores = ColorRepository.get_all()
    tamanos = TamanoRepository.get_all()

    return templates.TemplateResponse(
        "admin/cargador_rapido.html",
        {
            "request": request,
            "active_menu": "cargador_rapido",
            "categorias": categorias,
            "materiales": materiales,
            "colores": colores,
            "tamanos": tamanos,
        }
    )


@router.get("/api/admin/scraper-proveedor")
def api_scraper_proveedor(url: str = Query(..., min_length=5)):
    """Extrae datos y fotos de un producto dado su enlace de proveedor."""
    try:
        data = ScraperService.extraer_datos_producto(url)
        return {"success": True, "data": data}
    except Exception as e:
        logger.warning("Error extrayendo datos de %s: %s", url, e)
        return JSONResponse(
            status_code=400,
            content={"success": False, "detail": str(e)}
        )


@router.post("/api/admin/subir-imagen-local")
async def api_subir_imagen_local(file: UploadFile = File(...)):
    """Permite subir una imagen local y guardarla en app/static/uploads/productos/."""
    try:
        ext = Path(file.filename).suffix.lower()
        if ext not in [".jpg", ".jpeg", ".png", ".webp"]:
            raise HTTPException(status_code=400, detail="Formato no soportado. Debe ser JPG, PNG o WEBP.")

        filename = f"prod_{uuid.uuid4().hex[:10]}{ext}"
        dest_dir = settings.upload_path / "productos"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / filename

        with open(dest_file, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        return {"success": True, "url": f"/static/uploads/productos/{filename}"}
    except Exception as e:
        logger.error("Error subiendo imagen de producto: %s", e)
        raise HTTPException(status_code=400, detail=f"No se pudo guardar la imagen: {e}")


@router.get("/api/admin/verificar-sku")
def api_verificar_sku(sku: str = Query(..., min_length=1)):
    """Verifica si un SKU ya existe para prevenir duplicados antes de guardar."""
    existing = ProductoRepository.find_by_sku(sku)
    if existing:
        return {
            "exists": True,
            "id_producto": existing["id_producto"],
            "nombre_producto": existing["nombre_producto"],
            "sku": existing["sku"]
        }
    return {"exists": False}


@router.post("/api/admin/cargador-rapido")
def api_guardar_cargador_rapido(datos: ProductoCargaRapida):
    """Crea el producto, sus variantes y sus imágenes en la base de datos."""
    try:
        # 1. Crear Producto
        id_producto = ProductoRepository.create(
            nombre_producto=datos.nombre_producto,
            descripcion=datos.descripcion,
            precio_costo=datos.precio_costo,
            precio_lista=datos.precio_lista,
            id_categoria=datos.id_categoria,
            id_material=datos.id_material,
            sku=datos.sku
        )

        # 2. Crear Variantes
        if not datos.variantes:
            colores = ColorRepository.get_all()
            tamanos = TamanoRepository.get_all()
            id_col = next((c["id_color"] for c in colores if "único" in c["nombre_color"].lower() or "unico" in c["nombre_color"].lower()), colores[0]["id_color"] if colores else 1)
            id_tam = next((t["id_tamano"] for t in tamanos if "único" in t["nombre_tamano"].lower() or "unico" in t["nombre_tamano"].lower()), tamanos[0]["id_tamano"] if tamanos else 1)
            VarianteRepository.create(
                id_producto=id_producto,
                id_color=id_col,
                id_tamano=id_tam,
                stock_actual=0,
                stock_minimo=0
            )
        else:
            for v in datos.variantes:
                try:
                    VarianteRepository.create(
                        id_producto=id_producto,
                        id_color=v.id_color,
                        id_tamano=v.id_tamano,
                        stock_actual=max(0, v.stock_actual),
                        stock_minimo=max(0, v.stock_minimo)
                    )
                except Exception as var_err:
                    logger.warning("No se pudo crear variante para prod %s: %s", id_producto, var_err)

        # 3. Guardar Imágenes
        if datos.imagenes:
            for idx, img_url in enumerate(datos.imagenes):
                if img_url and img_url.strip():
                    EcommerceRepository.guardar_imagen(
                        id_producto=id_producto,
                        url_imagen=img_url.strip(),
                        es_portada=(idx == 0),
                        orden=idx
                    )

        return {
            "success": True,
            "id_producto": id_producto,
            "message": f"Producto '{datos.nombre_producto}' publicado exitosamente."
        }
    except UniqueConstraintError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        logger.exception("Error al guardar producto rápido: %s", e)
        raise HTTPException(status_code=400, detail=str(e))


# ============================================================================
# ENDPOINTS REST (JSON)
# ============================================================================

@router.post("/productos")
def create_producto(datos: ProductoCreate):
    """Crea un producto nuevo. Emite advertencia si precio_lista < precio_costo."""
    try:
        new_id, advertencia = ProductoService.crear_producto(datos)
        return {
            "id_producto": new_id,
            "advertencia": advertencia,
            "message": "Producto creado exitosamente."
        }
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.put("/productos/{id_producto}")
def update_producto(id_producto: int, datos: ProductoUpdate):
    """Actualiza un producto existente."""
    try:
        _, advertencia = ProductoService.actualizar_producto(id_producto, datos)
        return {
            "message": "Producto actualizado exitosamente.",
            "advertencia": advertencia
        }
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except (DatabaseError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.delete("/productos/{id_producto}")
def delete_producto(id_producto: int):
    """Elimina un producto y sus variantes si no tienen operaciones registradas."""
    try:
        ProductoService.eliminar_producto(id_producto)
        return {"message": "Producto y variantes eliminados exitosamente."}
    except ForeignKeyConstraintError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# ============================================================================
# GESTIÓN DE VARIANTES VINCULADAS AL PRODUCTO
# ============================================================================

@router.post("/productos/{id_producto}/variantes")
def create_variante_producto(id_producto: int, datos: VarianteCreate):
    """Agrega una variante al producto especificado."""
    if datos.id_producto != id_producto:
        datos.id_producto = id_producto

    try:
        new_id = ProductoService.crear_variante(datos)
        return {"id_variante": new_id, "message": "Variante agregada exitosamente."}
    except (UniqueConstraintError, DatabaseError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.put("/productos/{id_producto}/variantes/{id_variante}")
def update_variante_producto(id_producto: int, id_variante: int, datos: VarianteUpdate):
    """Actualiza una variante de un producto."""
    try:
        var = VarianteRepository.get_by_id(id_variante)
        if not var or var["id_producto"] != id_producto:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variante no encontrada en este producto.")

        ProductoService.actualizar_variante(
            id_variante=id_variante,
            id_color=datos.id_color if datos.id_color is not None else var["id_color"],
            id_tamano=datos.id_tamano if datos.id_tamano is not None else var["id_tamano"],
            stock_actual=datos.stock_actual if datos.stock_actual is not None else var["stock_actual"],
            stock_minimo=datos.stock_minimo if datos.stock_minimo is not None else var["stock_minimo"]
        )
        return {"message": "Variante actualizada exitosamente."}
    except (UniqueConstraintError, DatabaseError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.delete("/productos/{id_producto}/variantes/{id_variante}")
def delete_variante_producto(id_producto: int, id_variante: int):
    """Elimina una variante si no tiene ventas, compras o devoluciones."""
    try:
        var = VarianteRepository.get_by_id(id_variante)
        if not var or var["id_producto"] != id_producto:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variante no encontrada en este producto.")

        ProductoService.eliminar_variante(id_variante)
        return {"message": "Variante eliminada exitosamente."}
    except ForeignKeyConstraintError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except RecordNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
