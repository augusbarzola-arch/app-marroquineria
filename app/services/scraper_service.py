import re
import json
import socket
import ipaddress
import logging
from urllib.parse import urljoin, urlparse
from typing import Dict, Any, List
import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("app.services.scraper")

MAX_SCRAPER_HTML_BYTES = 5 * 1024 * 1024
MAX_SCRAPER_REDIRECTS = 5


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
    def _parse_precio_ar(raw_val: str) -> float:
        if not raw_val:
            return 0.0
        s = raw_val.strip().replace("$", "").replace("\xa0", "").strip()
        m = re.search(r'([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{1,2})?|\d+(?:[.,]\d{1,2})?)', s)
        if not m:
            return 0.0
        s = m.group(1)
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        elif re.fullmatch(r'\d{1,3}(?:\.\d{3})+', s):
            s = s.replace(".", "")
        try:
            return float(s)
        except ValueError:
            return 0.0

    @staticmethod
    def _clean_img_url(base_url: str, raw_src: str) -> str:
        if not raw_src:
            return ""
        src = raw_src.strip()
        if src.startswith("data:") or "blank.gif" in src.lower():
            return ""
        full = urljoin(base_url, src).split("?")[0]
        if full.startswith("http://"):
            full = "https://" + full[7:]
        lower = full.lower()
        ignored = (
            "logo", "icon", "favicon", "whatsapp", "carrito", "flag",
            "promotional_", "facebook.com/tr", "marcadeagua.php", "/colors/", "/resized/"
        )
        if any(bad in lower for bad in ignored):
            return ""
        return full if full.startswith("https://") else ""

    @staticmethod
    def _validate_public_url(url: str) -> str:
        """Valida que la URL sea HTTP(S) pública y no apunte a redes privadas o loopback (anti-SSRF)."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("Solo se permiten enlaces http:// o https://.")

        host = (parsed.hostname or "").strip().lower()
        if not host:
            raise ValueError("La URL ingresada no tiene un dominio válido.")

        if host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
            raise ValueError("Destino no permitido por política de seguridad.")

        try:
            port = parsed.port
        except ValueError:
            raise ValueError("Puerto de URL inválido.")
        if port not in (None, 80, 443):
            raise ValueError("Solo se permiten puertos web estándar (80 o 443).")

        try:
            addr_infos = socket.getaddrinfo(host, port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise ValueError(f"No se pudo resolver el dominio del proveedor: {e}")

        if not addr_infos:
            raise ValueError("No se encontraron direcciones IP válidas para el dominio.")

        for info in addr_infos:
            ip_str = info[4][0].split("%")[0]
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
                or ip_obj.is_unspecified
            ):
                raise ValueError("Dirección IP privada o reservada no permitida.")

        return url

    @staticmethod
    def extraer_datos_producto(url: str) -> Dict[str, Any]:
        """
        Visita la URL del proveedor y extrae automáticamente título, código/SKU,
        descripción, precio y galería de imágenes en alta resolución.
        Soporta UVA (Tiendanube), Lesedife, Celeste y Blanca, Matycuer, Giff (WooCommerce) y genéricos.
        """
        url = url.strip()
        if not url.startswith("http://") and not url.startswith("https://"):
            url = f"https://{url}"

        current_url = ScraperService._validate_public_url(url)

        try:
            with httpx.Client(headers=ScraperService.HEADERS, follow_redirects=False, timeout=15) as client:
                html = ""
                for _ in range(MAX_SCRAPER_REDIRECTS + 1):
                    with client.stream("GET", current_url) as res:
                        if res.status_code in (301, 302, 303, 307, 308):
                            location = res.headers.get("location")
                            if not location:
                                raise ValueError("Redirección sin destino válido.")
                            current_url = ScraperService._validate_public_url(urljoin(current_url, location))
                            continue

                        if res.status_code != 200:
                            raise ValueError(f"El sitio respondió con código de estado HTTP {res.status_code}")

                        chunks = []
                        total_bytes = 0
                        for chunk in res.iter_bytes(chunk_size=65536):
                            total_bytes += len(chunk)
                            if total_bytes > MAX_SCRAPER_HTML_BYTES:
                                raise ValueError("La página del proveedor excede el tamaño máximo permitido (5 MB).")
                            chunks.append(chunk)

                        encoding = res.encoding or "utf-8"
                        html = b"".join(chunks).decode(encoding, errors="replace")
                        url = current_url
                        break
                else:
                    raise ValueError("Demasiadas redirecciones al intentar acceder al proveedor.")
        except ValueError:
            raise
        except Exception as e:
            logger.error("Error al acceder a la URL %s: %s", url, e)
            raise ValueError(f"No se pudo conectar a la página del proveedor: {e}")

        soup = BeautifulSoup(html, "html.parser")
        lower_url = url.lower()
        is_lesedife = "lesedife.com" in lower_url
        is_celeste = "tiendacelesteyblanca.com" in lower_url
        is_matycuer = "matycuer.com.ar" in lower_url
        is_giff = "giff.com.ar" in lower_url or bool(soup.select_one(".woocommerce-product-gallery"))

        # 1. TÍTULO
        titulo = ""
        if is_giff:
            h1 = soup.select_one("h1.product_title") or soup.find("h1")
            if h1:
                titulo = h1.get_text(" ", strip=True)
        elif is_celeste:
            for sel in ["h1", "h2", ".titulo", ".nombre"]:
                el = soup.select_one(sel)
                if el and el.get_text(strip=True):
                    titulo = el.get_text(" ", strip=True)
                    break
        elif is_matycuer:
            for sel in [".detail-title", "h3", "h2", "h1", "[itemprop='name']"]:
                for el in soup.select(sel):
                    txt = el.get_text(" ", strip=True)
                    low = txt.lower()
                    if (
                        txt
                        and len(txt) < 100
                        and not low.startswith("descrip")
                        and not low.startswith("- art")
                        and "matycuer" not in low
                        and low not in ("marroquineria mayorista", "productos relacionados", "atención", "categorías")
                    ):
                        titulo = txt
                        break
                if titulo:
                    break
            if not titulo or "matycuer" in titulo.lower():
                slug_part = url.rstrip("/").rsplit("/", 1)[-1]
                titulo = re.sub(r'-\d+$', '', slug_part).replace("-", " ").strip().title()

        if not titulo:
            og_title = soup.find("meta", property="og:title")
            if og_title and og_title.get("content"):
                titulo = og_title["content"].strip()
        if not titulo and soup.title and soup.title.string:
            titulo = soup.title.string.strip()
        if not titulo and soup.find("h1"):
            titulo = soup.find("h1").get_text(" ", strip=True)

        for sep in [" | ", " – ", " - ", " -Lesedife"]:
            if sep in titulo and len(titulo.split(sep)[0].strip()) > 3:
                titulo = titulo.split(sep)[0].strip()

        # 2. DESCRIPCIÓN
        raw_og_desc = ""
        og_desc = soup.find("meta", property="og:description")
        if og_desc and og_desc.get("content"):
            raw_og_desc = og_desc["content"].strip()
        elif soup.find("meta", attrs={"name": "description"}):
            raw_og_desc = soup.find("meta", attrs={"name": "description"}).get("content", "").strip()

        descripcion = raw_og_desc
        if is_giff:
            desc_el = soup.select_one(".woocommerce-product-details__short-description") or soup.select_one("#tab-description")
            if desc_el:
                descripcion = desc_el.get_text(" ", strip=True)
        elif descripcion.startswith("Comprá online ") or descripcion.startswith("Compra online "):
            desc_div = soup.find(attrs={"data-store": re.compile(r'product-description', re.I)}) or soup.find(id=re.compile(r'(product[-_]?description|tab-description)', re.I))
            if desc_div:
                texto_limpio = desc_div.get_text(" ", strip=True)
                descripcion = texto_limpio[:500] if len(texto_limpio) > 10 else ""
            else:
                descripcion = ""

        # 3. PRECIO DE COSTO
        precio_costo = 0.0
        if is_giff:
            price_el = soup.select_one(".summary .price ins .woocommerce-Price-amount") or soup.select_one(".summary .price .woocommerce-Price-amount")
            if price_el:
                precio_costo = ScraperService._parse_precio_ar(price_el.get_text(" ", strip=True))
        elif is_matycuer:
            for price_el in soup.select(".price, .precio, [class*=price]"):
                val = ScraperService._parse_precio_ar(price_el.get_text(" ", strip=True))
                if val > 0:
                    precio_costo = val
                    break

        if precio_costo == 0.0:
            for meta_prop in ["product:price:amount", "og:price:amount"]:
                meta_price = soup.find("meta", property=meta_prop)
                if meta_price and meta_price.get("content"):
                    val = ScraperService._parse_precio_ar(meta_price["content"])
                    if val > 0:
                        precio_costo = val
                        break

        if precio_costo == 0.0 and raw_og_desc:
            match_p = re.search(r'\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{1,2})?|\d+(?:[.,]\d{1,2})?)', raw_og_desc)
            if match_p:
                val = ScraperService._parse_precio_ar(match_p.group(1))
                if val > 0:
                    precio_costo = val

        # 4. IMÁGENES
        imagenes: List[str] = []

        def _add_img(raw_src: str):
            clean = ScraperService._clean_img_url(url, raw_src)
            if clean and clean not in imagenes and len(imagenes) < 8:
                imagenes.append(clean)

        if is_giff:
            for a in soup.select(".woocommerce-product-gallery__image a[href]"):
                _add_img(a.get("href", ""))
            for img in soup.select(".woocommerce-product-gallery__image img"):
                _add_img(img.get("data-large_image") or img.get("data-src") or img.get("src") or "")
        elif is_matycuer:
            for img in soup.select("#image-0, #image-1, #image-2, .elevatedZoom, img[data-zoom-image], img[data-echo]"):
                raw = img.get("data-zoom-image") or img.get("data-echo") or img.get("src") or ""
                if "uploaddirectory/products/" in raw.lower() and "/resized/" not in raw.lower():
                    _add_img(raw)
        elif is_lesedife:
            for img in soup.find_all("img"):
                raw = img.get("data-src") or img.get("src") or ""
                if "/images/uploads/ecommerce/" in raw.lower():
                    _add_img(raw)
        elif is_celeste:
            for img in soup.find_all("img"):
                raw = img.get("data-src") or img.get("src") or ""
                if "archivos/articulos/" in raw.lower():
                    _add_img(raw)
        else:
            for meta_img in soup.find_all("meta", property="og:image"):
                _add_img(meta_img.get("content", ""))
            for img in soup.find_all("img"):
                raw = img.get("data-large_image") or img.get("data-zoom-image") or img.get("data-echo") or img.get("data-src") or img.get("data-original") or img.get("src") or ""
                if any(term in raw.lower() for term in ["product", "products", "uploads", "articulo", "item", "ecommerce"]):
                    _add_img(raw)

        # Fallback de imágenes si algún proveedor usó og:image
        if not imagenes:
            for meta_img in soup.find_all("meta", property="og:image"):
                _add_img(meta_img.get("content", ""))

        # 5. CÓDIGO / SKU
        sku = ""
        page_text = soup.get_text(" ", strip=True)
        if is_giff:
            sku_el = soup.select_one(".sku_wrapper .sku, .product_meta .sku")
            if sku_el:
                sku = sku_el.get_text(strip=True)
            if not sku or sku.upper() == "N/A":
                m_giff = re.match(r'^([A-Za-z0-9]{5,15})\b', titulo)
                if m_giff:
                    sku = m_giff.group(1)
        elif is_celeste:
            m_cel = re.search(r'SKU\s*:\s*([A-Za-z0-9.\-_]+)', page_text, re.I)
            if m_cel:
                sku = m_cel.group(1)
        elif is_matycuer:
            m_mat = re.search(r'ART\s*[:.\s]+([A-Za-z0-9.\-_]+)', page_text, re.I)
            if m_mat:
                sku = m_mat.group(1)
        elif is_lesedife and imagenes:
            # Lesedife suele nombrar la foto con el código exacto: .../91.1504.webp
            fname = imagenes[0].rsplit("/", 1)[-1].rsplit(".", 1)[0]
            sku_cand = fname.split("__")[0]
            if re.match(r'^[A-Za-z0-9.\-_]{3,20}$', sku_cand):
                sku = sku_cand

        if not sku:
            match_cod = re.search(r'(?:COD|ART|CÓDIGO|ARTICULO|SKU)[.:\s]+([A-Za-z0-9.\-_]+)', titulo, re.I)
            if match_cod:
                sku = match_cod.group(1).strip()
            else:
                match_num = re.search(r'[-_/](\d{4,12})(?:[-_/]|\.html|\?|$)', url)
                if match_num:
                    sku = match_num.group(1)

        # 6. JSON-LD (enriquecimiento si existe)
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                if not script.string:
                    continue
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
                            precio_costo = ScraperService._parse_precio_ar(str(offers["price"]))
                        elif isinstance(offers, list) and offers and offers[0].get("price"):
                            precio_costo = ScraperService._parse_precio_ar(str(offers[0]["price"]))
                    if ld.get("image"):
                        img_ld = ld["image"]
                        if isinstance(img_ld, str):
                            _add_img(img_ld)
                        elif isinstance(img_ld, list):
                            for il in img_ld:
                                if isinstance(il, str):
                                    _add_img(il)
            except Exception:
                pass

        return {
            "url_origen": url,
            "nombre_producto": titulo[:100],
            "sku": sku[:30],
            "descripcion": descripcion[:500],
            "precio_costo": precio_costo,
            "imagenes": imagenes[:6],
        }
