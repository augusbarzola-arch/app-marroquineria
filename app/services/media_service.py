import io
import logging
import re
import uuid
from typing import Any, Dict, Optional, Tuple

from app.database import get_db_cursor

logger = logging.getLogger("app.services.media")

VALID_MEDIA_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,40}$")
EXT_MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


class MediaService:
    """Almacenamiento permanente y optimizado de fotos y comprobantes en PostgreSQL/Supabase."""

    @staticmethod
    def optimize_upload(content: bytes, ext: str, tipo: str) -> Tuple[bytes, str, str]:
        """
        Optimiza imágenes (EXIF orientation + resize + JPEG progresivo calidad 82)
        para ahorrar espacio en Supabase sin perder nitidez. Los PDF se guardan intactos.
        """
        norm_ext = (ext or "").lower()
        if norm_ext == ".pdf":
            return content, "application/pdf", ".pdf"

        fallback_mime = EXT_MIME_MAP.get(norm_ext, "application/octet-stream")
        try:
            from PIL import Image, ImageOps

            with Image.open(io.BytesIO(content)) as img:
                img = ImageOps.exif_transpose(img)
                max_side = 1200 if tipo == "producto" else 1600
                img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    rgba = img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    out_img = bg
                elif img.mode != "RGB":
                    out_img = img.convert("RGB")
                else:
                    out_img = img

                buf = io.BytesIO()
                out_img.save(buf, format="JPEG", quality=82, optimize=True, progressive=True)
                optimized = buf.getvalue()
                if optimized and (len(optimized) < len(content) or norm_ext != ".jpg"):
                    return optimized, "image/jpeg", ".jpg"
                return content, fallback_mime, norm_ext
        except Exception as exc:
            logger.warning("No se pudo optimizar imagen (%s), usando original: %s", norm_ext, exc)
            return content, fallback_mime, norm_ext

    @staticmethod
    def save_media(content: bytes, ext: str, tipo: str, prefix: str = "img") -> Dict[str, Any]:
        """Optimiza y guarda un archivo en `media_archivo`, retornando su identificador y URL."""
        if tipo not in ("producto", "comprobante"):
            raise ValueError(f"Tipo de media inválido: {tipo}")

        clean_prefix = re.sub(r"[^A-Za-z0-9_-]", "", prefix or "img")[:18] or "img"
        id_media = f"{clean_prefix}_{uuid.uuid4().hex[:14]}"[:40]
        final_bytes, content_type, final_ext = MediaService.optimize_upload(content, ext, tipo)
        nombre_archivo = f"{id_media}{final_ext}"

        with get_db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO media_archivo (id_media, tipo, content_type, nombre_archivo, datos, tamano_bytes)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (id_media, tipo, content_type, nombre_archivo, final_bytes, len(final_bytes)),
            )

        url = f"/api/tienda/media/{id_media}" if tipo == "producto" else f"db_media:{id_media}"
        return {
            "id_media": id_media,
            "url": url,
            "content_type": content_type,
            "tamano_bytes": len(final_bytes),
        }

    @staticmethod
    def get_media(id_media: str, tipo: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Recupera un archivo de `media_archivo` por ID (opcionalmente restringido por tipo)."""
        cleaned = (id_media or "").strip()
        if not VALID_MEDIA_ID_RE.fullmatch(cleaned):
            return None

        query = """
            SELECT id_media, tipo, content_type, nombre_archivo, datos, tamano_bytes
            FROM media_archivo
            WHERE id_media = %s
        """
        params: list = [cleaned]
        if tipo:
            query += " AND tipo = %s"
            params.append(tipo)

        with get_db_cursor() as cur:
            cur.execute(query, tuple(params))
            row = cur.fetchone()
            if not row:
                return None
            item = dict(row)
            item["datos"] = bytes(item["datos"])
            return item

    @staticmethod
    def delete_media(id_media: str) -> bool:
        """Elimina un registro de `media_archivo` por ID."""
        cleaned = (id_media or "").strip()
        if not VALID_MEDIA_ID_RE.fullmatch(cleaned):
            return False
        with get_db_cursor(commit=True) as cur:
            cur.execute("DELETE FROM media_archivo WHERE id_media = %s RETURNING id_media", (cleaned,))
            return cur.fetchone() is not None

    @staticmethod
    def extract_media_id(url_or_ref: Optional[str]) -> Optional[str]:
        """Extrae `id_media` desde `/api/tienda/media/<id>` o `db_media:<id>`."""
        val = (url_or_ref or "").strip()
        if val.startswith("/api/tienda/media/"):
            cand = val.removeprefix("/api/tienda/media/").split("?")[0].strip()
            return cand if VALID_MEDIA_ID_RE.fullmatch(cand) else None
        if val.startswith("db_media:"):
            cand = val.removeprefix("db_media:").strip()
            return cand if VALID_MEDIA_ID_RE.fullmatch(cand) else None
        return None
