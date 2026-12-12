import os
import hmac
import html
import hashlib
import secrets
import uuid
import logging
import time
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, List, Optional
import mercadopago

from app.config import settings
from app.database import get_db_transaction, get_db_cursor, DatabaseError, RecordNotFoundError
from app.models.ecommerce import (
    CheckoutTransferenciaCreate,
    CheckoutMercadoPagoCreate,
    ItemCarrito
)
from app.repositories.ecommerce_repo import EcommerceRepository

logger = logging.getLogger("app.services.ecommerce")


class EcommerceService:
    """Lógica de negocio comercial, precios web, checkout, pagos y control de stock."""

    RESERVA_PEDIDO_MINUTOS = 10

    @staticmethod
    def generar_token_pedido(codigo: str) -> str:
        """Genera un token HMAC-SHA256 firmado para acceder al seguimiento y subida de comprobante."""
        secret = settings.ADMIN_SESSION_SECRET.strip().encode("utf-8")
        return hmac.new(secret, f"pedido:{codigo}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    @staticmethod
    def verificar_token_pedido(codigo: str, token: Optional[str]) -> bool:
        """Verifica de forma constante (anti timing-attack) el token HMAC del pedido."""
        if not token:
            return False
        expected = EcommerceService.generar_token_pedido(codigo)
        return hmac.compare_digest(token.strip(), expected)

    # =========================================================================
    # LÓGICA MATEMÁTICA DE PRECIOS Y COSTOS DE ENVÍO
    # =========================================================================

    @staticmethod
    def calcular_precios(precio_base: Decimal) -> Dict[str, Decimal]:
        """
        Calcula la estructura de precios para la tienda web (sin recargos extra):
        - Precio Lista Web: igual al Precio de Lista base
        - Precio Transferencia: Precio Lista Web * 0.80 (20% OFF)
        - Ahorro Transferencia: Precio Lista Web - Precio Transferencia
        """
        base = Decimal(str(precio_base)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        lista_web = base
        # Precio abonando por transferencia (20% de descuento directo sobre el precio de lista web)
        transferencia = (lista_web * Decimal("0.80")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        ahorro = (lista_web - transferencia).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return {
            "precio_base": base,
            "precio_lista_web": lista_web,
            "precio_transferencia": transferencia,
            "ahorro_transferencia": ahorro
        }

    @staticmethod
    def calcular_costo_envio(subtotal: Decimal, zona: str) -> Decimal:
        """
        Las opciones web son 'Envío con cadete' (a coordinar) o 'Retiro en local' sin recargo en el total.
        """
        return Decimal("0.00")

    # =========================================================================
    # PROCESAMIENTO DE CHECKOUT CON TRANSFERENCIA
    # =========================================================================

    @staticmethod
    def checkout_transferencia(datos: CheckoutTransferenciaCreate) -> Dict[str, Any]:
        """
        Genera una orden web con método 'TRANSFERENCIA' en estado 'PENDIENTE_PAGO'.
        Aplica el 20% OFF (Precio Transferencia) y expira en 10 minutos si no se envía el comprobante.
        """
        if not datos.items:
            raise DatabaseError("El carrito está vacío.")

        # Control de idempotencia (evita duplicados por doble clic o reintento dentro de 2 min)
        existente = EcommerceRepository.find_recent_identical_pedido(
            email_cliente=str(datos.email_cliente),
            telefono_cliente=datos.telefono_cliente,
            direccion_envio=datos.direccion_envio,
            zona_envio=datos.zona_envio,
            metodo_pago="TRANSFERENCIA",
            items=[{"id_variante": i.id_variante, "cantidad": i.cantidad} for i in datos.items],
        )
        if existente:
            codigo_ex = existente["codigo_seguimiento"]
            exp_ex = existente["fecha_expiracion"].strftime("%d/%m/%Y %H:%M") if existente.get("fecha_expiracion") else ""
            return {
                "id_pedido": existente["id_pedido"],
                "codigo_seguimiento": codigo_ex,
                "tracking_token": EcommerceService.generar_token_pedido(codigo_ex),
                "total": float(existente["total"]),
                "subtotal": float(existente["subtotal"]),
                "costo_envio": float(existente["costo_envio"]),
                "expira": exp_ex,
                "idempotent": True,
                "datos_bancarios": {
                    "alias": settings.BANK_ALIAS,
                    "cbu": settings.BANK_CBU,
                    "titular": settings.BANK_TITULAR,
                    "banco": settings.BANK_BANCO
                }
            }

        with get_db_transaction() as conn:
            cur = conn.cursor()

            # 1. Validar variantes y descontar stock dentro de la transacción atómica (FOR UPDATE)
            items_procesados = []
            subtotal_acumulado = Decimal("0.00")

            for item in datos.items:
                cur.execute("""
                    SELECT 
                        v.id_variante,
                        v.stock_actual,
                        p.nombre_producto,
                        p.precio_lista AS precio_base,
                        col.nombre_color,
                        tam.nombre_tamano
                    FROM variante_producto v
                    JOIN producto p ON v.id_producto = p.id_producto
                    JOIN color col ON v.id_color = col.id_color
                    JOIN tamano tam ON v.id_tamano = tam.id_tamano
                    WHERE v.id_variante = %s
                    FOR UPDATE OF v
                """, (item.id_variante,))
                row = cur.fetchone()
                if not row:
                    raise RecordNotFoundError(f"Variante #{item.id_variante} no encontrada.")

                id_var, stock, prod_nombre, p_base, col_nom, tam_nom = row
                if stock < item.cantidad:
                    raise DatabaseError(
                        f"Stock insuficiente para '{prod_nombre} ({col_nom} - {tam_nom})'. "
                        f"Disponibles: {stock}, Solicitados: {item.cantidad}."
                    )

                cur.execute(
                    "UPDATE variante_producto SET stock_actual = stock_actual - %s WHERE id_variante = %s",
                    (item.cantidad, id_var),
                )

                precios = EcommerceService.calcular_precios(p_base)
                precio_cobrado = precios["precio_transferencia"]
                subtotal_item = precio_cobrado * item.cantidad
                subtotal_acumulado += subtotal_item

                items_procesados.append({
                    "id_variante": id_var,
                    "cantidad": item.cantidad,
                    "precio_unitario_cobrado": precio_cobrado,
                    "subtotal": subtotal_item,
                    "nombre": f"{prod_nombre} ({col_nom} - {tam_nom})"
                })

            # 2. Calcular costo de envío y total
            costo_envio = EcommerceService.calcular_costo_envio(subtotal_acumulado, datos.zona_envio)
            total_final = subtotal_acumulado + costo_envio

            # 3. Código único de seguimiento de alta entropía y expiración en 10 minutos
            ahora = datetime.now()
            fecha_str = ahora.strftime("%y%m%d")
            random_suf = secrets.token_hex(6).upper()
            codigo_seguimiento = f"WEB-{fecha_str}-{random_suf}"

            # 4. Insertar pedido_web usando reloj de PostgreSQL para expiración exacta de 10 minutos
            cur.execute("""
                INSERT INTO pedido_web (
                    codigo_seguimiento, fecha_creacion, nombre_cliente, email_cliente, telefono_cliente,
                    direccion_envio, zona_envio, costo_envio, metodo_pago, estado,
                    subtotal, total, fecha_expiracion, observaciones
                ) VALUES (
                    %s, CURRENT_TIMESTAMP, %s, %s, %s,
                    %s, %s, %s, 'TRANSFERENCIA', 'PENDIENTE_PAGO',
                    %s, %s, CURRENT_TIMESTAMP + INTERVAL '10 minutes', %s
                ) RETURNING id_pedido, fecha_expiracion
            """, (
                codigo_seguimiento, datos.nombre_cliente, datos.email_cliente, datos.telefono_cliente,
                datos.direccion_envio, datos.zona_envio, costo_envio,
                subtotal_acumulado, total_final, datos.observaciones
            ))
            id_pedido, expiracion = cur.fetchone()

            # 5. Insertar renglones en detalle_pedido_web
            for idx, it in enumerate(items_procesados, start=1):
                cur.execute("""
                    INSERT INTO detalle_pedido_web (
                        id_pedido, renglon, id_variante, cantidad, precio_unitario_cobrado, subtotal
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                """, (id_pedido, idx, it["id_variante"], it["cantidad"], it["precio_unitario_cobrado"], it["subtotal"]))

            return {
                "id_pedido": id_pedido,
                "codigo_seguimiento": codigo_seguimiento,
                "tracking_token": EcommerceService.generar_token_pedido(codigo_seguimiento),
                "total": float(total_final),
                "subtotal": float(subtotal_acumulado),
                "costo_envio": float(costo_envio),
                "expira": expiracion.strftime("%d/%m/%Y %H:%M"),
                "datos_bancarios": {
                    "alias": settings.BANK_ALIAS,
                    "cbu": settings.BANK_CBU,
                    "titular": settings.BANK_TITULAR,
                    "banco": settings.BANK_BANCO
                }
            }

    # =========================================================================
    # CHECKOUT MERCADO PAGO (CHECKOUT PRO)
    # =========================================================================

    @staticmethod
    def checkout_mercadopago(datos: CheckoutMercadoPagoCreate) -> Dict[str, Any]:
        """
        Genera orden web y preferencia de pago en Mercado Pago Checkout Pro con Precio Lista Web.
        """
        if not datos.items:
            raise DatabaseError("El carrito está vacío.")

        # Control de idempotencia (evita duplicados por doble clic o reintento dentro de 2 min)
        existente = EcommerceRepository.find_recent_identical_pedido(
            email_cliente=str(datos.email_cliente),
            telefono_cliente=datos.telefono_cliente,
            direccion_envio=datos.direccion_envio,
            zona_envio=datos.zona_envio,
            metodo_pago="MERCADOPAGO",
            items=[{"id_variante": i.id_variante, "cantidad": i.cantidad} for i in datos.items],
        )
        if existente:
            codigo_ex = existente["codigo_seguimiento"]
            token_ex = EcommerceService.generar_token_pedido(codigo_ex)
            fallback_url = f"/tienda/pedido/{codigo_ex}?status=mp_link&token={token_ex}"
            return {
                "id_pedido": existente["id_pedido"],
                "codigo_seguimiento": codigo_ex,
                "tracking_token": token_ex,
                "preference_id": existente.get("mp_preference_id") or "link-mp-manual",
                "init_point": fallback_url,
                "sandbox_init_point": fallback_url,
                "total": float(existente["total"]),
                "idempotent": True,
            }

        sdk = mercadopago.SDK(settings.MP_ACCESS_TOKEN)

        with get_db_transaction() as conn:
            cur = conn.cursor()

            items_mp = []
            items_procesados = []
            subtotal_acumulado = Decimal("0.00")

            for item in datos.items:
                cur.execute("""
                    SELECT 
                        v.id_variante,
                        v.stock_actual,
                        p.nombre_producto,
                        p.precio_lista AS precio_base,
                        col.nombre_color,
                        tam.nombre_tamano
                    FROM variante_producto v
                    JOIN producto p ON v.id_producto = p.id_producto
                    JOIN color col ON v.id_color = col.id_color
                    JOIN tamano tam ON v.id_tamano = tam.id_tamano
                    WHERE v.id_variante = %s
                    FOR UPDATE OF v
                """, (item.id_variante,))
                row = cur.fetchone()
                if not row:
                    raise RecordNotFoundError(f"Variante #{item.id_variante} no encontrada.")

                id_var, stock, prod_nombre, p_base, col_nom, tam_nom = row
                if stock < item.cantidad:
                    raise DatabaseError(
                        f"Stock insuficiente para '{prod_nombre} ({col_nom} - {tam_nom})'. "
                        f"Disponibles: {stock}, Solicitados: {item.cantidad}."
                    )

                cur.execute(
                    "UPDATE variante_producto SET stock_actual = stock_actual - %s WHERE id_variante = %s",
                    (item.cantidad, id_var),
                )

                precios = EcommerceService.calcular_precios(p_base)
                precio_cobrado = precios["precio_lista_web"]  # Tarjeta paga lista web
                subtotal_item = precio_cobrado * item.cantidad
                subtotal_acumulado += subtotal_item

                items_procesados.append({
                    "id_variante": id_var,
                    "cantidad": item.cantidad,
                    "precio_unitario_cobrado": precio_cobrado,
                    "subtotal": subtotal_item,
                    "nombre": f"{prod_nombre} ({col_nom} - {tam_nom})"
                })

                items_mp.append({
                    "title": f"{prod_nombre} ({col_nom} - {tam_nom})",
                    "quantity": int(item.cantidad),
                    "unit_price": float(precio_cobrado),
                    "currency_id": "ARS"
                })

            # Costo de envío
            costo_envio = EcommerceService.calcular_costo_envio(subtotal_acumulado, datos.zona_envio)
            if costo_envio > 0:
                items_mp.append({
                    "title": f"Costo de Envío - Zona {datos.zona_envio}",
                    "quantity": 1,
                    "unit_price": float(costo_envio),
                    "currency_id": "ARS"
                })

            total_final = subtotal_acumulado + costo_envio

            # Código de seguimiento de alta entropía
            ahora = datetime.now()
            fecha_str = ahora.strftime("%y%m%d")
            codigo_seguimiento = f"WEB-{fecha_str}-{secrets.token_hex(6).upper()}"
            tracking_token = EcommerceService.generar_token_pedido(codigo_seguimiento)

            # Crear preferencia en Mercado Pago (o usar Link de Pago si no hay token Checkout Pro real)
            token_es_dummy = (not settings.MP_ACCESS_TOKEN) or settings.MP_ACCESS_TOKEN.startswith("TEST-00000000")
            if token_es_dummy:
                mp_pref_id = "link-mp-manual"
                init_point = f"/tienda/pedido/{codigo_seguimiento}?status=mp_link&token={tracking_token}"
                sandbox_init_point = init_point
            else:
                preference_data = {
                    "items": items_mp,
                    "payer": {
                        "name": datos.nombre_cliente,
                        "email": datos.email_cliente,
                        "phone": {"number": datos.telefono_cliente},
                        "address": {"street_name": datos.direccion_envio}
                    },
                    "back_urls": {
                        "success": f"{settings.BASE_URL}/tienda/pedido/{codigo_seguimiento}?status=success&token={tracking_token}",
                        "failure": f"{settings.BASE_URL}/tienda/pedido/{codigo_seguimiento}?status=failure&token={tracking_token}",
                        "pending": f"{settings.BASE_URL}/tienda/pedido/{codigo_seguimiento}?status=pending&token={tracking_token}"
                    },
                    "auto_return": "approved",
                    "external_reference": codigo_seguimiento,
                    "statement_descriptor": "C&F MULTITIENDA",
                    "notification_url": f"{settings.BASE_URL}/api/tienda/webhook/mercadopago"
                }

                try:
                    preference_response = sdk.preference().create(preference_data)
                    preference = preference_response.get("response", {})
                    mp_pref_id = preference.get("id")
                    init_point = preference.get("init_point")
                    sandbox_init_point = preference.get("sandbox_init_point")
                    if not init_point:
                        raise ValueError("Mercado Pago no devolvió init_point válido")
                except Exception as e:
                    logger.error("Error al generar preferencia en Mercado Pago: %s", e)
                    mp_pref_id = "link-mp-manual"
                    init_point = f"/tienda/pedido/{codigo_seguimiento}?status=mp_link&token={tracking_token}"
                    sandbox_init_point = init_point

            # Guardar pedido con reserva de 10 minutos
            cur.execute("""
                INSERT INTO pedido_web (
                    codigo_seguimiento, fecha_creacion, nombre_cliente, email_cliente, telefono_cliente,
                    direccion_envio, zona_envio, costo_envio, metodo_pago, estado,
                    subtotal, total, fecha_expiracion, mp_preference_id
                ) VALUES (
                    %s, CURRENT_TIMESTAMP, %s, %s, %s,
                    %s, %s, %s, 'MERCADOPAGO', 'PENDIENTE_PAGO',
                    %s, %s, CURRENT_TIMESTAMP + INTERVAL '10 minutes', %s
                ) RETURNING id_pedido
            """, (
                codigo_seguimiento, datos.nombre_cliente, datos.email_cliente, datos.telefono_cliente,
                datos.direccion_envio, datos.zona_envio, costo_envio,
                subtotal_acumulado, total_final, mp_pref_id
            ))
            id_pedido = cur.fetchone()[0]

            for idx, it in enumerate(items_procesados, start=1):
                cur.execute("""
                    INSERT INTO detalle_pedido_web (
                        id_pedido, renglon, id_variante, cantidad, precio_unitario_cobrado, subtotal
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                """, (id_pedido, idx, it["id_variante"], it["cantidad"], it["precio_unitario_cobrado"], it["subtotal"]))

            return {
                "id_pedido": id_pedido,
                "codigo_seguimiento": codigo_seguimiento,
                "tracking_token": tracking_token,
                "preference_id": mp_pref_id,
                "init_point": init_point,
                "sandbox_init_point": sandbox_init_point,
                "total": float(total_final)
            }

    # =========================================================================
    # WEBHOOK DE MERCADO PAGO CON IDEMPOTENCIA Y SELECT FOR UPDATE
    # =========================================================================

    @staticmethod
    def procesar_webhook_mercadopago(
        payload: dict,
        x_signature: Optional[str] = None,
        x_request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Procesa la notificación de pago de Mercado Pago de forma segura, idempotente y atómica:
        - Verifica token real de MP y firma x-signature antes de tocar la base de datos.
        - Verifica unicidad del evento para evitar procesamientos duplicados.
        - Bloquea filas de variante_producto con FOR UPDATE para prevenir sobreventa.
        """
        event_id = str(payload.get("id") or payload.get("data", {}).get("id") or uuid.uuid4().hex)
        event_type = payload.get("type") or payload.get("action") or "payment"

        payment_id = payload.get("data", {}).get("id") or payload.get("id")
        if not payment_id:
            return {"status": "no_payment_id"}

        # 1. Rechazar webhooks si no hay token real de MP y validar firma ANTES de escribir en BD
        if (not settings.MP_ACCESS_TOKEN) or settings.MP_ACCESS_TOKEN.startswith("TEST-00000000"):
            logger.warning("Webhook MP rechazado: no hay MP_ACCESS_TOKEN real configurado.")
            return {"status": "unconfigured_mp_token"}

        if settings.MP_WEBHOOK_SECRET:
            if not x_signature:
                logger.warning("Webhook MP rechazado por falta de encabezado x-signature.")
                return {"status": "missing_signature"}
            sig_parts = {}
            for part in x_signature.split(","):
                if "=" in part:
                    k, _, v = part.partition("=")
                    sig_parts[k.strip().lower()] = v.strip()
            v1 = sig_parts.get("v1", "")
            ts = sig_parts.get("ts", "")
            if ts.isdigit():
                ts_num = float(ts)
                if ts_num > 1e12:
                    ts_num /= 1000.0
                if abs(time.time() - ts_num) > 900:
                    logger.warning("Webhook MP rechazado: timestamp expirado (%s) para pago %s.", ts, payment_id)
                    return {"status": "expired_signature"}

            manifest = (
                f"id:{payment_id};request-id:{x_request_id};ts:{ts};"
                if x_request_id
                else f"id:{payment_id};ts:{ts};"
            )
            expected = hmac.new(
                settings.MP_WEBHOOK_SECRET.encode("utf-8"),
                manifest.encode("utf-8"),
                hashlib.sha256
            ).hexdigest()
            if not v1 or not hmac.compare_digest(v1, expected):
                logger.warning("Webhook MP rechazado: firma x-signature inválida para pago %s.", payment_id)
                return {"status": "invalid_signature"}

        # 1b. Garantía de Idempotencia (solo después de validar autenticidad)
        if EcommerceRepository.existe_webhook_log(event_id):
            logger.info("Webhook %s ya fue procesado con anterioridad (Idempotente).", event_id)
            return {"status": "already_processed", "event_id": event_id}

        # Guardar en log de eventos
        EcommerceRepository.guardar_webhook_log(event_id, event_type, payload)

        # 2. Consultar el pago real en la API oficial de Mercado Pago (sin fallback auto-aprobado)
        sdk = mercadopago.SDK(settings.MP_ACCESS_TOKEN)
        try:
            payment_info = sdk.payment().get(str(payment_id))
            if payment_info.get("status") not in (200, 201):
                logger.warning("Respuesta inválida de MP SDK para pago %s: %s", payment_id, payment_info.get("status"))
                return {"status": "verification_failed"}
            payment_data = payment_info.get("response", {})
        except Exception as e:
            logger.error("Error verificando pago %s en Mercado Pago SDK: %s", payment_id, e)
            return {"status": "verification_failed"}

        payment_status = payment_data.get("status")
        external_reference = payment_data.get("external_reference")
        paid_amount = Decimal(str(payment_data.get("transaction_amount") or "0"))

        if not external_reference:
            logger.warning("Pago %s sin external_reference asociada.", payment_id)
            return {"status": "missing_external_reference"}

        if payment_status != "approved":
            logger.info("Pago %s en estado '%s', no se descuenta stock todavía.", payment_id, payment_status)
            return {"status": "not_approved", "payment_status": payment_status}

        # 3. Transacción atómica con bloqueo estricto (FOR UPDATE)
        with get_db_transaction() as conn:
            cur = conn.cursor()

            # Obtener pedido
            cur.execute("""
                SELECT id_pedido, estado, subtotal, total, nombre_cliente, email_cliente
                FROM pedido_web
                WHERE codigo_seguimiento = %s
                FOR UPDATE
            """, (external_reference,))
            pedido = cur.fetchone()

            if not pedido:
                logger.error("No se encontró el pedido con código %s para el pago %s.", external_reference, payment_id)
                return {"status": "order_not_found"}

            id_pedido, estado, subtotal, total, cliente_nom, cliente_email = pedido

            if paid_amount + Decimal("0.50") < Decimal(str(total)):
                logger.critical(
                    "Intento de pago con monto inferior al total en pedido %s: pagado=%s, esperado=%s",
                    external_reference, paid_amount, total
                )
                return {"status": "amount_mismatch"}

            if estado == "PAGADO":
                logger.info("El pedido %s ya se encuentra pagado.", external_reference)
                return {"status": "already_paid"}

            # Obtener ítems del pedido
            cur.execute("""
                SELECT dp.id_variante, dp.cantidad, dp.precio_unitario_cobrado, p.nombre_producto
                FROM detalle_pedido_web dp
                JOIN variante_producto v ON dp.id_variante = v.id_variante
                JOIN producto p ON v.id_producto = p.id_producto
                WHERE dp.id_pedido = %s
            """, (id_pedido,))
            detalles = cur.fetchall()

            # El stock ya fue descontado atómicamente al crear el pedido en checkout_mercadopago.
            # Actualizar estado de la orden web
            cur.execute("""
                UPDATE pedido_web
                SET estado = 'PAGADO', mp_payment_id = %s
                WHERE id_pedido = %s
            """, (str(payment_id), id_pedido))

            # Asentar venta en tabla 'venta' para integrarlo al POS y reportes (idempotente vía pedido_web.id_venta)
            id_venta = EcommerceService.asentar_venta_pos_desde_pedido(
                cur=cur,
                id_pedido=id_pedido,
                metodo_pago="MERCADOPAGO",
                total=total,
            )

            logger.info("Pedido %s (#%s) confirmado y pagado vía Mercado Pago. Venta POS #%s generada.", external_reference, id_pedido, id_venta)

        # Enviar notificación por email
        EcommerceService.enviar_notificacion_venta(
            codigo=external_reference,
            cliente=cliente_nom,
            monto=total,
            metodo="Mercado Pago"
        )

        return {"status": "success", "pedido": external_reference, "payment_id": payment_id}

    # =========================================================================
    # APROBACIÓN MANUAL DE TRANSFERENCIAS BANCARIAS
    # =========================================================================

    @staticmethod
    def asentar_venta_pos_desde_pedido(cur, id_pedido: int, metodo_pago: str, total: Decimal) -> int:
        """
        Registra de forma idempotente un pedido web en las tablas 'venta' y 'detalle_venta'
        del POS y guarda su vínculo en pedido_web.id_venta.
        """
        cur.execute("SELECT id_venta FROM pedido_web WHERE id_pedido = %s", (id_pedido,))
        row = cur.fetchone()
        if row and row[0] is not None:
            return int(row[0])

        cur.execute(
            """
            SELECT dpw.id_variante, dpw.cantidad, dpw.precio_unitario_cobrado
            FROM detalle_pedido_web dpw
            JOIN variante_producto vp ON vp.id_variante = dpw.id_variante
            WHERE dpw.id_pedido = %s
            ORDER BY dpw.renglon ASC
            """,
            (id_pedido,),
        )
        detalles = cur.fetchall()

        metodo = (metodo_pago or "").upper()
        if metodo == "TRANSFERENCIA":
            cur.execute("SELECT id_medio_pago FROM medio_pago WHERE nombre_medio ILIKE '%Transferencia%' LIMIT 1")
        else:
            cur.execute(
                "SELECT id_medio_pago FROM medio_pago WHERE nombre_medio ILIKE '%Mercado Pago%' OR nombre_medio ILIKE '%Tarjeta%' LIMIT 1"
            )
        mp_row = cur.fetchone()
        id_mp = mp_row[0] if mp_row else 1

        cur.execute(
            """
            INSERT INTO venta (fecha_hora, monto_total, id_medio_pago)
            VALUES (CURRENT_TIMESTAMP, %s, %s)
            RETURNING id_venta
            """,
            (total, id_mp),
        )
        id_venta = cur.fetchone()[0]

        for idx, item in enumerate(detalles, start=1):
            cur.execute(
                """
                INSERT INTO detalle_venta (id_venta, renglon_venta, cantidad, precio_unitario_cobrado, id_variante)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (id_venta, idx, item[1], item[2], item[0]),
            )

        cur.execute("UPDATE pedido_web SET id_venta = %s WHERE id_pedido = %s", (id_venta, id_pedido))
        return int(id_venta)

    @staticmethod
    def aprobar_transferencia(id_pedido: int) -> Dict[str, Any]:
        """
        El administrador valida el comprobante y aprueba el pago:
        - Asienta venta en 'venta' y 'detalle_venta' (idempotente).
        - Cambia pedido a 'PAGADO'.
        - Dispara email de confirmación.
        """
        with get_db_transaction() as conn:
            cur = conn.cursor()

            cur.execute("""
                SELECT id_pedido, codigo_seguimiento, estado, subtotal, total, nombre_cliente, email_cliente, metodo_pago
                FROM pedido_web
                WHERE id_pedido = %s
                FOR UPDATE
            """, (id_pedido,))
            pedido = cur.fetchone()

            if not pedido:
                raise RecordNotFoundError(f"Pedido #{id_pedido} no encontrado.")

            _, codigo, estado, subtotal, total, cliente_nom, cliente_email, metodo_pago = pedido

            if estado == "PAGADO":
                raise DatabaseError("El pedido ya está marcado como PAGADO.")
            if estado == "CANCELADO":
                raise DatabaseError("No se puede aprobar un pedido que fue CANCELADO.")

            # El stock ya fue descontado atómicamente al crear el pedido en checkout_transferencia.
            # Actualizar estado a PAGADO
            cur.execute("UPDATE pedido_web SET estado = 'PAGADO' WHERE id_pedido = %s", (id_pedido,))

            # Registrar venta en el sistema POS (idempotente vía pedido_web.id_venta)
            id_venta = EcommerceService.asentar_venta_pos_desde_pedido(
                cur=cur,
                id_pedido=id_pedido,
                metodo_pago=metodo_pago or "TRANSFERENCIA",
                total=total,
            )

        # Enviar notificación por email
        EcommerceService.enviar_notificacion_venta(
            codigo=codigo,
            cliente=cliente_nom,
            monto=total,
            metodo="Transferencia Bancaria (Aprobada por Admin)"
        )

        return {"id_pedido": id_pedido, "codigo": codigo, "id_venta": id_venta, "estado": "PAGADO"}

    # =========================================================================
    # CANCELACIÓN AUTOMÁTICA DE PEDIDOS EXPIRADOS (10 MINUTOS SIN COMPROBANTE)
    # =========================================================================

    @staticmethod
    def _restituir_stock_pedidos(cur, ids_cancelados: List[int]) -> None:
        if not ids_cancelados:
            return
        cur.execute(
            """
            UPDATE variante_producto v
            SET stock_actual = v.stock_actual + d.cant_total
            FROM (
                SELECT id_variante, SUM(cantidad) AS cant_total
                FROM detalle_pedido_web
                WHERE id_pedido = ANY(%s)
                GROUP BY id_variante
            ) d
            WHERE v.id_variante = d.id_variante
            """,
            (ids_cancelados,),
        )

    @staticmethod
    def expirar_pedidos_vencidos() -> int:
        """Busca pedidos pendientes vencidos (>10 min sin comprobante), los cancela y restituye su stock."""
        query = """
            UPDATE pedido_web
            SET estado = 'CANCELADO',
                observaciones = COALESCE(observaciones, '') || ' [Cancelado automáticamente tras 10 min sin comprobante]'
            WHERE estado = 'PENDIENTE_PAGO'
              AND fecha_expiracion IS NOT NULL
              AND fecha_expiracion < CURRENT_TIMESTAMP
              AND comprobante_url IS NULL
              AND COALESCE(comprobante_enviado_wa, FALSE) = FALSE
            RETURNING id_pedido
        """
        with get_db_transaction() as conn:
            cur = conn.cursor()
            cur.execute(query)
            filas = cur.fetchall()
            cant = len(filas)
            if cant > 0:
                ids_cancelados = [f[0] for f in filas]
                EcommerceService._restituir_stock_pedidos(cur, ids_cancelados)
                logger.info("Se cancelaron automáticamente %d pedidos web vencidos (10 min) y se restituyó su stock.", cant)
            return cant

    @staticmethod
    def expirar_pedido_si_vencido(codigo: str) -> bool:
        """Cancela un pedido específico y restituye su stock si venció su reserva de 10 minutos sin comprobante."""
        with get_db_transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE pedido_web
                SET estado = 'CANCELADO',
                    observaciones = COALESCE(observaciones, '') || ' [Cancelado automáticamente tras 10 min sin comprobante]'
                WHERE codigo_seguimiento = %s
                  AND estado = 'PENDIENTE_PAGO'
                  AND fecha_expiracion IS NOT NULL
                  AND fecha_expiracion < CURRENT_TIMESTAMP
                  AND comprobante_url IS NULL
                  AND COALESCE(comprobante_enviado_wa, FALSE) = FALSE
                RETURNING id_pedido
                """,
                (codigo,),
            )
            row = cur.fetchone()
            if not row:
                return False
            EcommerceService._restituir_stock_pedidos(cur, [row[0]])
            logger.info("Pedido %s cancelado automáticamente por tiempo agotado (10 min).", codigo)
            return True

    @staticmethod
    def marcar_comprobante_whatsapp(codigo: str) -> Dict[str, Any]:
        """Marca que el cliente envió el comprobante por WhatsApp y detiene la cancelación automática."""
        with get_db_transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id_pedido, estado
                FROM pedido_web
                WHERE codigo_seguimiento = %s
                FOR UPDATE
                """,
                (codigo,),
            )
            row = cur.fetchone()
            if not row:
                raise RecordNotFoundError("Pedido no encontrado.")
            id_pedido, estado = row
            if estado == "CANCELADO":
                raise DatabaseError("Este pedido ya fue cancelado por tiempo agotado.")
            if estado == "PENDIENTE_PAGO":
                cur.execute(
                    "UPDATE pedido_web SET comprobante_enviado_wa = TRUE WHERE id_pedido = %s",
                    (id_pedido,),
                )
        return {"status": "ok", "comprobante_enviado_wa": True}

    # =========================================================================
    # NOTIFICACIONES POR CORREO (SMTP)
    # =========================================================================

    @staticmethod
    def enviar_notificacion_venta(codigo: str, cliente: str, monto: Decimal, metodo: str) -> bool:
        """Envía correo informativo al dueño ante un pago confirmado."""
        if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
            logger.info("Notificación por correo omitida: credenciales SMTP no configuradas en .env.")
            return False

        try:
            import smtplib
            from email.mime.text import MIMEText
            from email.mime.multipart import MIMEMultipart

            msg = MIMEMultipart("alternative")
            safe_codigo = html.escape(str(codigo))
            safe_cliente = html.escape(str(cliente))
            safe_metodo = html.escape(str(metodo))
            msg["Subject"] = f"🔔 ¡Nueva Venta Web Aprobada! - {safe_codigo}"
            msg["From"] = settings.SMTP_USER
            msg["To"] = settings.NOTIFICATION_EMAIL

            cuerpo = f"""
            <h3>¡Felicitaciones! Tenés una nueva venta online confirmada</h3>
            <p><strong>Código de Pedido:</strong> {safe_codigo}</p>
            <p><strong>Cliente:</strong> {safe_cliente}</p>
            <p><strong>Monto Total:</strong> ${monto:,.2f}</p>
            <p><strong>Método de Pago:</strong> {safe_metodo}</p>
            <p>El stock ha sido descontado automáticamente del sistema y asentado en el POS.</p>
            <p>Podés coordinar el envío por Moto Uber ingresando al panel de administración.</p>
            """
            msg.attach(MIMEText(cuerpo, "html", "utf-8"))

            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
                server.starttls()
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.sendmail(settings.SMTP_USER, [settings.NOTIFICATION_EMAIL], msg.as_string())

            logger.info("Correo de notificación de venta enviado exitosamente a %s.", settings.NOTIFICATION_EMAIL)
            return True
        except Exception as e:
            logger.error("Error al enviar notificación por correo electrónico: %s", e)
            return False

    @staticmethod
    def validar_producto_para_anuncio_meta(producto_ref: int | str) -> Dict[str, Any]:
        """Valida stock (> 0) y obtiene precio_lista desde producto/variante_producto para anuncios Meta."""
        base_query = """
            SELECT
                p.id_producto,
                p.sku,
                p.precio_lista,
                COALESCE(SUM(v.stock_actual), 0) AS stock_total
            FROM producto p
            LEFT JOIN variante_producto v ON p.id_producto = v.id_producto
            WHERE {where_clause}
            GROUP BY p.id_producto, p.sku, p.precio_lista
            LIMIT 1
        """
        if isinstance(producto_ref, int) and not isinstance(producto_ref, bool):
            where_clause, params = "p.id_producto = %s", (producto_ref,)
        else:
            ref = str(producto_ref).strip()
            if ref.isdigit():
                where_clause, params = "(p.sku = %s OR p.id_producto = %s)", (ref, int(ref))
            else:
                where_clause, params = "p.sku = %s", (ref,)

        with get_db_cursor() as cur:
            cur.execute(base_query.format(where_clause=where_clause), params)
            row = cur.fetchone()

        if not row:
            raise RecordNotFoundError(f"Producto no encontrado para anuncio Meta: {producto_ref}")

        stock_actual = int(row["stock_total"] or 0)
        if stock_actual <= 0:
            raise ValueError(f"Anuncio bloqueado: el producto {row['sku'] or row['id_producto']} tiene stock 0.")

        return {
            "id_producto": row["id_producto"],
            "sku": row["sku"],
            "stock": stock_actual,
            "precio": float(row["precio_lista"]),
        }
