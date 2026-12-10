from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, Field, field_validator


GENEROS_VALIDOS = ("hombre", "mujer", "unisex")


def normalize_genero(value: Optional[str]) -> Optional[str]:
    """Normaliza y valida el género general de un producto."""
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    if not cleaned:
        return None
    if cleaned not in GENEROS_VALIDOS:
        raise ValueError(f"Género inválido: '{value}'. Valores permitidos: {', '.join(GENEROS_VALIDOS)}.")
    return cleaned


class ProductoBase(BaseModel):
    sku: Optional[str] = Field(None, max_length=30, description="Código SKU único del producto")
    nombre_producto: str = Field(..., min_length=1, max_length=100, description="Nombre del producto")
    descripcion: Optional[str] = Field(None, max_length=255, description="Descripción opcional")
    precio_costo: Decimal = Field(..., ge=Decimal("0.00"), description="Precio de costo (>= 0)")
    precio_lista: Decimal = Field(..., ge=Decimal("0.00"), description="Precio de venta de lista (>= 0)")
    id_categoria: int = Field(..., gt=0, description="ID de la categoría")
    id_material: int = Field(..., gt=0, description="ID del material")
    genero: Optional[str] = Field(None, description="Género general: hombre, mujer o unisex")

    @field_validator("genero", mode="before")
    @classmethod
    def validate_genero(cls, v: Optional[str]) -> Optional[str]:
        return normalize_genero(v)


class ProductoCreate(ProductoBase):
    pass


class ProductoUpdate(ProductoBase):
    pass


class ProductoGeneroUpdate(BaseModel):
    genero: Optional[str] = Field(None, description="Género general: hombre, mujer, unisex o null")

    @field_validator("genero", mode="before")
    @classmethod
    def validate_genero(cls, v: Optional[str]) -> Optional[str]:
        return normalize_genero(v)


class ProductoResponse(ProductoBase):
    id_producto: int
    nombre_categoria: Optional[str] = None
    nombre_material: Optional[str] = None
    total_variantes: Optional[int] = 0
    stock_total: Optional[int] = 0

    class Config:
        from_attributes = True
