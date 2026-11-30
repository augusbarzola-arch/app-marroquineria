import re
import json
import logging
from typing import Dict, Any, List
import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("app.services.scraper")


class ScraperService:
    """Servicio de extracción automática de datos y fotos desde tiendas de proveedores."""

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    }

    @staticmethod
    def extraer_datos_producto(url: str) -> Dict[str, Any]:
        """
        Visita la URL del proveedor y extrae automáticamente título, código/SKU,
        descripción, precio y galería de imágenes en alta resolución.
        Soporta Tiendanube (UVA), VTEX (Celeste y Blanca), Lesedife y tiendas genéricas.
        """
        url = url.strip()
        if not url.startswith("http://") and not url.startswith("https://"):
            url = f"https://{url}"

        try:
            with httpx.Client(headers=ScraperService.HEADERS, follow_redirects=True, timeout=15) as client:
                res = client.get(url)
                if res.status_code != 200:
                    raise ValueError(f"El sitio respondió con código de estado HTTP {res.status_code}")
                html = res.text
        except Exception as e:
            logger.error("Error al acceder a la URL %s: %s", url, e)
            raise ValueError(f"No se pudo conectar a la página del proveedor: {e}")

        soup = BeautifulSoup(html, "html.parser")

        # 1. TÍTULO
        titulo = ""
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            titulo = og_title["content"].strip()
        elif soup.title and soup.title.string:
            titulo = soup.title.string.strip()

        # Limpiar sufijos típicos como "| Tienda Online" o "- Proveedor"
        for sep in [" | ", " - ", " – "]:
            if sep in titulo and len(titulo.split(sep)[0]) > 5:
                titulo = titulo.split(sep)[0].strip()

        # 2. CÓDIGO / SKU
        sku = ""
        # Buscar en el título (ej: "COD. 510-270026" o "ART. 12345678" o números de 8 dígitos)
        match_cod = re.search(r'(?:COD|ART|CÓDIGO|ARTICULO)[.:\s]+([A-Za-z0-9\-_]+)', titulo, re.I)
        if match_cod:
            sku = match_cod.group(1).strip()
        else:
            # Buscar número de 6 a 12 dígitos en URL o en la página
            match_num = re.search(r'[-_/](\d{6,12})(?:[-_/]|\.html|\?)', url)
            if match_num:
                sku = match_num.group(1)

        # 3. DESCRIPCIÓN
        descripcion = ""
        og_desc = soup.find("meta", property="og:description")
        if og_desc and og_desc.get("content"):
            descripcion = og_desc["content"].strip()
        elif soup.find("meta", attrs={"name": "description"}):
            descripcion = soup.find("meta", attrs={"name": "description"})["content"].strip()

        # Si la descripción empieza con "Comprá online... por $X", dejar una versión más limpia
        if descripcion.startswith("Comprá online ") or descripcion.startswith("Compra online "):
            # Intentar buscar texto en contenedor de descripción si existe
            desc_div = soup.find(class_=re.compile(r'(product-description|descripcion|product__description|description)', re.I))
            if desc_div:
                texto_limpio = desc_div.get_text(separator=" ", strip=True)
                if len(texto_limpio) > 10:
                    descripcion = texto_limpio[:500]

        # 4. PRECIO DE COSTO (detectar del proveedor si está publicado)
        precio_costo = 0.0
        # A. Meta product:price:amount
        meta_price = soup.find("meta", property="product:price:amount")
        if meta_price and meta_price.get("content"):
            try:
                precio_costo = float(meta_price["content"].replace(",", "."))
            except ValueError:
                pass

        # B. Regex de precio en descripción o HTML (ej: $2.700 o $ 15.000,00)
        if precio_costo == 0.0 and descripcion:
            match_p = re.search(r'\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{2})?|\d+)', descripcion)
            if match_p:
                p_str = match_p.group(1).replace(".", "").replace(",", ".")
                try:
                    precio_costo = float(p_str)
                except ValueError:
                    pass

        # 5. IMÁGENES
        imagenes = []
        def _agregar_img(img_link: str):
            if not img_link:
                return
            img_link = img_link.strip()
            if img_link.startswith("//"):
                img_link = "https:" + img_link
            elif img_link.startswith("http://"):
                img_link = "https://" + img_link[7:]
            img_clean = img_link.split("?")[0]
            if img_clean.startswith("https://") and img_clean not in imagenes and len(imagenes) < 8:
                imagenes.append(img_clean)

        # Buscar en metas og:image
        for meta_img in soup.find_all("meta", property="og:image"):
            _agregar_img(meta_img.get("content"))

        # Buscar imágenes de producto en tags <img>
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src") or img.get("data-original") or ""
            if any(term in src.lower() for term in ["product", "products", "uploads", "articulo", "item"]):
                _agregar_img(src)

        # JSON-LD (enriquecimiento final si existe)
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                ld = json.loads(script.string)
                if isinstance(ld, list):
                    ld = next((x for x in ld if isinstance(x, dict) and x.get("@type") in ["Product", "IndividualProduct"]), {})
                if isinstance(ld, dict) and ld.get("@type") in ["Product", "IndividualProduct"]:
                    if not sku and ld.get("sku"):
                        sku = str(ld["sku"]).strip()
                    if not titulo and ld.get("name"):
                        titulo = str(ld["name"]).strip()
                    if precio_costo == 0.0 and ld.get("offers"):
                        offers = ld["offers"]
                        if isinstance(offers, dict) and offers.get("price"):
                            precio_costo = float(str(offers["price"]).replace(",", "."))
                        elif isinstance(offers, list) and len(offers) > 0 and offers[0].get("price"):
                            precio_costo = float(str(offers[0]["price"]).replace(",", "."))
                    if ld.get("image"):
                        img_ld = ld["image"]
                        if isinstance(img_ld, str) and img_ld not in imagenes:
                            imagenes.insert(0, img_ld)
                        elif isinstance(img_ld, list):
                            for il in img_ld:
                                if isinstance(il, str) and il not in imagenes:
                                    imagenes.append(il)
            except Exception:
                pass

        return {
            "url_origen": url,
            "nombre_producto": titulo[:100],
            "sku": sku[:30],
            "descripcion": descripcion[:500],
            "precio_costo": precio_costo,
            "imagenes": imagenes[:6]
        }
