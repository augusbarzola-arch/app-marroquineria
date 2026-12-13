import logging
from contextlib import contextmanager
from typing import Generator, Optional
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from app.config import settings, BASE_DIR, APP_TIMEZONE_NAME

logger = logging.getLogger("app.database")

# Instancia global del pool
_pool: Optional[pool.ThreadedConnectionPool] = None


class DatabaseError(Exception):
    """Excepción base para operaciones de base de datos."""
    pass


class RecordNotFoundError(DatabaseError):
    """Excepción cuando no se encuentra un registro requerido."""
    pass


class UniqueConstraintError(DatabaseError):
    """Excepción por duplicación en campo UNIQUE."""
    pass


class ForeignKeyConstraintError(DatabaseError):
    """Excepción cuando no se puede eliminar un registro por estar referenciado."""
    def __init__(self, message: str, count: int = 0):
        super().__init__(message)
        self.count = count


def init_db_pool() -> pool.ThreadedConnectionPool:
    """Inicializa el pool de conexiones seguras y multihilo a PostgreSQL (local o Supabase)."""
    global _pool
    if _pool is None or _pool.closed:
        try:
            logger.info("Inicializando ThreadedConnectionPool a PostgreSQL...")
            if settings.DATABASE_URL:
                dsn = settings.DATABASE_URL.strip()
                if dsn.startswith("postgres://"):
                    dsn = dsn.replace("postgres://", "postgresql://", 1)
                if "sslmode=" not in dsn and "localhost" not in dsn and "127.0.0.1" not in dsn:
                    sep = "&" if "?" in dsn else "?"
                    dsn = f"{dsn}{sep}sslmode=require"
                host_info = dsn.split("@")[-1].split("/")[0] if "@" in dsn else "configurado"
                logger.info("Conectando con DATABASE_URL a %s...", host_info)
                _pool = pool.ThreadedConnectionPool(
                    minconn=settings.DB_MIN_CONN,
                    maxconn=settings.DB_MAX_CONN,
                    dsn=dsn
                )
            else:
                _pool = pool.ThreadedConnectionPool(
                    minconn=settings.DB_MIN_CONN,
                    maxconn=settings.DB_MAX_CONN,
                    **settings.db_params
                )
            logger.info("Pool de conexiones iniciado correctamente.")
        except Exception as e:
            logger.error("Fallo al inicializar el pool de conexiones: %s", e)
            raise DatabaseError(f"No se pudo conectar a la base de datos: {e}") from e
    return _pool


def get_pool() -> pool.ThreadedConnectionPool:
    """Obtiene el pool existente o lo inicializa si aún no existe."""
    global _pool
    if _pool is None or _pool.closed:
        return init_db_pool()
    return _pool


def close_db_pool() -> None:
    """Cierra todas las conexiones activas del pool al apagar el servidor."""
    global _pool
    if _pool is not None and not _pool.closed:
        logger.info("Cerrando todas las conexiones del pool...")
        _pool.closeall()
        _pool = None
        logger.info("Pool de conexiones cerrado con éxito.")


@contextmanager
def get_db_connection() -> Generator[psycopg2.extensions.connection, None, None]:
    """Context manager para obtener y devolver una conexión individual al pool."""
    p = get_pool()
    conn = p.getconn()
    try:
        if conn.encoding != "UTF8":
            conn.set_client_encoding("UTF8")
        yield conn
    finally:
        p.putconn(conn)


@contextmanager
def get_db_cursor(commit: bool = False) -> Generator[RealDictCursor, None, None]:
    """Context manager que proporciona un cursor tipo diccionario (RealDictCursor).
    Fija la zona horaria de la sesión a Argentina (UTC-3).
    Si commit=True, confirma automáticamente al terminar sin excepciones.
    Si ocurre una excepción, ejecuta rollback.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor(cursor_factory=RealDictCursor)
        try:
            cursor.execute(f"SET TIME ZONE '{APP_TIMEZONE_NAME}'")
            yield cursor
            if commit:
                conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()


@contextmanager
def get_db_transaction() -> Generator[psycopg2.extensions.connection, None, None]:
    """Context manager explícito para transacciones multi-tabla.
    Fija la zona horaria de la transacción a Argentina (UTC-3).
    Garantiza COMMIT al finalizar con éxito o ROLLBACK ante cualquier excepción.
    """
    with get_db_connection() as conn:
        try:
            conn.autocommit = False
            with conn.cursor() as tz_cur:
                tz_cur.execute(f"SET TIME ZONE '{APP_TIMEZONE_NAME}'")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _cleanup_requested_products(cur) -> None:
    """Elimina de forma segura e idempotente los artículos solicitados por el usuario."""
    cur.execute(
        """
        SELECT id_producto
        FROM producto
        WHERE (LOWER(TRIM(nombre_producto)) = 'asdas' AND TRIM(COALESCE(sku, '')) = '1212')
           OR (TRIM(COALESCE(sku, '')) = '515-22532' AND UPPER(TRIM(nombre_producto)) = 'MOCHILA BOCA DE PEZ EVERLAST')
           OR LOWER(TRIM(COALESCE(sku, ''))) = '512-9215'
        """
    )
    prod_ids = [row["id_producto"] for row in cur.fetchall()]
    if not prod_ids:
        return

    cur.execute("SELECT id_variante FROM variante_producto WHERE id_producto = ANY(%s)", (prod_ids,))
    var_ids = [row["id_variante"] for row in cur.fetchall()]

    if var_ids:
        cur.execute(
            """
            DELETE FROM devolucion
            WHERE id_variante_nueva = ANY(%s)
               OR (id_venta, renglon_venta) IN (
                   SELECT id_venta, renglon_venta FROM detalle_venta WHERE id_variante = ANY(%s)
               )
            """,
            (var_ids, var_ids),
        )
        cur.execute("DELETE FROM detalle_venta WHERE id_variante = ANY(%s)", (var_ids,))
        cur.execute(
            """
            DELETE FROM venta v
            WHERE NOT EXISTS (SELECT 1 FROM detalle_venta dv WHERE dv.id_venta = v.id_venta)
            """
        )
        cur.execute("DELETE FROM detalle_compra WHERE id_variante = ANY(%s)", (var_ids,))
        cur.execute(
            """
            DELETE FROM compra c
            WHERE NOT EXISTS (SELECT 1 FROM detalle_compra dc WHERE dc.id_compra = c.id_compra)
            """
        )
        cur.execute("DELETE FROM detalle_pedido_web WHERE id_variante = ANY(%s)", (var_ids,))
        cur.execute(
            """
            DELETE FROM pedido_web pw
            WHERE NOT EXISTS (SELECT 1 FROM detalle_pedido_web dpw WHERE dpw.id_pedido = pw.id_pedido)
            """
        )

    cur.execute(
        """
        SELECT url_imagen
        FROM producto_imagen
        WHERE id_producto = ANY(%s)
          AND url_imagen LIKE '/api/tienda/media/%%'
        """,
        (prod_ids,),
    )
    media_ids = [
        (row["url_imagen"] or "").removeprefix("/api/tienda/media/").split("?")[0].strip()
        for row in cur.fetchall()
    ]
    media_ids = [mid for mid in media_ids if mid]
    if media_ids:
        cur.execute("DELETE FROM media_archivo WHERE id_media = ANY(%s)", (media_ids,))

    cur.execute("DELETE FROM producto_imagen WHERE id_producto = ANY(%s)", (prod_ids,))
    cur.execute("DELETE FROM variante_producto WHERE id_producto = ANY(%s)", (prod_ids,))
    cur.execute("DELETE FROM producto WHERE id_producto = ANY(%s)", (prod_ids,))
    logger.info("Limpieza de productos solicitados completada (IDs eliminados: %s).", prod_ids)


def _cleanup_missing_local_uploads(cur) -> None:
    """Limpia filas de producto_imagen que apuntan a /static/uploads/productos/* ya inexistentes en disco."""
    cur.execute(
        """
        SELECT id_imagen, url_imagen
        FROM producto_imagen
        WHERE url_imagen LIKE '/static/uploads/productos/%'
        """
    )
    rows = cur.fetchall()
    if not rows:
        return

    app_static_root = (BASE_DIR / "app").resolve()
    broken_ids = []
    for row in rows:
        rel_url = (row["url_imagen"] or "").lstrip("/")
        candidate = (app_static_root / rel_url).resolve()
        if candidate.parent.parent.parent != app_static_root or not candidate.is_file():
            broken_ids.append(row["id_imagen"])

    if broken_ids:
        cur.execute("DELETE FROM producto_imagen WHERE id_imagen = ANY(%s)", (broken_ids,))
        logger.info(
            "Limpieza de enlaces locales rotos en producto_imagen: %d registro(s) eliminados (%s).",
            len(broken_ids),
            broken_ids,
        )


def _sync_paid_web_orders_to_pos(cur) -> None:
    """Sincroniza de forma idempotente pedidos web PAGADO/ENVIADO que aún no tienen venta asociada en el POS."""
    cur.execute(
        """
        SELECT id_pedido, codigo_seguimiento, fecha_creacion, metodo_pago, total
        FROM pedido_web
        WHERE estado IN ('PAGADO', 'ENVIADO')
          AND id_venta IS NULL
        ORDER BY id_pedido ASC
        """
    )
    pendientes = cur.fetchall()
    if not pendientes:
        return

    for ped in pendientes:
        id_pedido = ped["id_pedido"]
        total = ped["total"]
        fecha_creacion = ped["fecha_creacion"]
        metodo = (ped["metodo_pago"] or "").upper()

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
        if not detalles:
            continue

        # Evitar duplicar si el pedido ya había generado una venta POS antes de existir pedido_web.id_venta
        cur.execute(
            """
            SELECT v.id_venta
            FROM venta v
            LEFT JOIN pedido_web pw ON pw.id_venta = v.id_venta
            WHERE pw.id_pedido IS NULL
              AND v.monto_total = %s
              AND v.fecha_hora >= %s - INTERVAL '5 minutes'
              AND (
                  SELECT COUNT(*) FROM detalle_venta dv WHERE dv.id_venta = v.id_venta
              ) = %s
              AND NOT EXISTS (
                  SELECT 1
                  FROM detalle_pedido_web dpw
                  WHERE dpw.id_pedido = %s
                    AND NOT EXISTS (
                        SELECT 1
                        FROM detalle_venta dv2
                        WHERE dv2.id_venta = v.id_venta
                          AND dv2.id_variante = dpw.id_variante
                          AND dv2.cantidad = dpw.cantidad
                    )
              )
            ORDER BY v.fecha_hora ASC
            LIMIT 1
            """,
            (total, fecha_creacion, len(detalles), id_pedido),
        )
        existing_venta = cur.fetchone()
        if existing_venta:
            cur.execute(
                "UPDATE pedido_web SET id_venta = %s WHERE id_pedido = %s",
                (existing_venta["id_venta"], id_pedido),
            )
            continue

        if metodo == "TRANSFERENCIA":
            cur.execute("SELECT id_medio_pago FROM medio_pago WHERE nombre_medio ILIKE '%Transferencia%' LIMIT 1")
        else:
            cur.execute(
                "SELECT id_medio_pago FROM medio_pago WHERE nombre_medio ILIKE '%Mercado Pago%' OR nombre_medio ILIKE '%Tarjeta%' LIMIT 1"
            )
        mp_row = cur.fetchone()
        id_mp = mp_row["id_medio_pago"] if mp_row else 1

        cur.execute(
            """
            INSERT INTO venta (fecha_hora, monto_total, id_medio_pago)
            VALUES (%s, %s, %s)
            RETURNING id_venta
            """,
            (fecha_creacion, total, id_mp),
        )
        id_venta = cur.fetchone()["id_venta"]

        for idx, item in enumerate(detalles, start=1):
            cur.execute(
                """
                INSERT INTO detalle_venta (id_venta, renglon_venta, cantidad, precio_unitario_cobrado, id_variante)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (id_venta, idx, item["cantidad"], item["precio_unitario_cobrado"], item["id_variante"]),
            )

        cur.execute("UPDATE pedido_web SET id_venta = %s WHERE id_pedido = %s", (id_venta, id_pedido))
        logger.info(
            "Pedido web %s (#%s) sincronizado retroactivamente al POS como Venta #%s.",
            ped["codigo_seguimiento"],
            id_pedido,
            id_venta,
        )


def _apply_ar_timezone_migration(cur) -> None:
    """Desplaza una única vez (-3h) los timestamps históricos si la BD nativa estaba en UTC."""
    cur.execute(
        "SELECT 1 FROM app_migracion_aplicada WHERE clave = 'fix_utc_to_ar_timestamps_v1'"
    )
    if cur.fetchone():
        return

    cur.execute("SELECT reset_val FROM pg_settings WHERE name = 'TimeZone'")
    tz_row = cur.fetchone()
    native_tz = (tz_row["reset_val"] if tz_row and tz_row.get("reset_val") else "").strip()
    native_upper = native_tz.upper()
    is_utc = native_upper in {
        "UTC",
        "ETC/UTC",
        "GMT",
        "UCT",
        "GREENWICH",
        "UNIVERSAL",
        "ZULU",
    } or native_upper.startswith("UTC")

    if is_utc:
        cur.execute(
            """
            UPDATE pedido_web
            SET fecha_creacion = fecha_creacion - INTERVAL '3 hours',
                fecha_expiracion = CASE
                    WHEN fecha_expiracion IS NOT NULL THEN fecha_expiracion - INTERVAL '3 hours'
                    ELSE NULL
                END
            """
        )
        pedidos_upd = cur.rowcount

        cur.execute("UPDATE venta SET fecha_hora = fecha_hora - INTERVAL '3 hours'")
        ventas_upd = cur.rowcount

        cur.execute("UPDATE compra SET fecha_compra = fecha_compra - INTERVAL '3 hours'")
        compras_upd = cur.rowcount

        cur.execute("UPDATE devolucion SET fecha = fecha - INTERVAL '3 hours'")
        devoluciones_upd = cur.rowcount

        detalle = (
            f"Desplazamiento -3h desde {native_tz} "
            f"(pedido_web={pedidos_upd}, venta={ventas_upd}, compra={compras_upd}, devolucion={devoluciones_upd})"
        )
        logger.info("Migración horaria UTC->AR aplicada: %s", detalle)
    else:
        detalle = f"Sin desplazamiento: TimeZone nativa = {native_tz or 'desconocida'}"

    cur.execute(
        """
        INSERT INTO app_migracion_aplicada (clave, detalle)
        VALUES ('fix_utc_to_ar_timestamps_v1', %s)
        ON CONFLICT (clave) DO NOTHING
        """,
        (detalle,),
    )


def ensure_schema_migrations() -> None:
    """Asegura de forma idempotente columnas e índices requeridos por la app al iniciar."""
    try:
        with get_db_cursor(commit=True) as cur:
            cur.execute("ALTER TABLE producto ADD COLUMN IF NOT EXISTS genero VARCHAR(20)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_producto_genero ON producto (genero)")
            cur.execute("ALTER TABLE pedido_web ADD COLUMN IF NOT EXISTS comprobante_enviado_wa BOOLEAN NOT NULL DEFAULT FALSE")
            cur.execute("ALTER TABLE pedido_web ADD COLUMN IF NOT EXISTS id_venta INTEGER REFERENCES venta(id_venta) ON DELETE SET NULL")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_pedido_web_id_venta ON pedido_web (id_venta)")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS media_archivo (
                    id_media VARCHAR(40) PRIMARY KEY,
                    tipo VARCHAR(20) NOT NULL CHECK (tipo IN ('producto', 'comprobante')),
                    content_type VARCHAR(60) NOT NULL,
                    nombre_archivo VARCHAR(120) NOT NULL,
                    datos BYTEA NOT NULL,
                    tamano_bytes INT NOT NULL,
                    fecha_creacion TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_archivo_tipo ON media_archivo (tipo)")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS app_migracion_aplicada (
                    clave VARCHAR(100) PRIMARY KEY,
                    aplicada_en TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    detalle TEXT
                )
                """
            )
            cur.execute(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_producto_genero') THEN
                        ALTER TABLE producto
                            ADD CONSTRAINT chk_producto_genero
                            CHECK (genero IS NULL OR genero IN ('hombre', 'mujer', 'unisex'));
                    END IF;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                        EXECUTE 'GRANT SELECT (genero) ON public.producto TO anon';
                    END IF;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
                       AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                        ALTER TABLE public.media_archivo ENABLE ROW LEVEL SECURITY;
                        REVOKE ALL ON public.media_archivo FROM anon;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON public.media_archivo TO authenticated;
                        DROP POLICY IF EXISTS rls_authenticated_all ON public.media_archivo;
                        CREATE POLICY rls_authenticated_all ON public.media_archivo
                            FOR ALL TO authenticated USING (true) WITH CHECK (true);

                        ALTER TABLE public.app_migracion_aplicada ENABLE ROW LEVEL SECURITY;
                        REVOKE ALL ON public.app_migracion_aplicada FROM anon;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON public.app_migracion_aplicada TO authenticated;
                        DROP POLICY IF EXISTS rls_authenticated_all ON public.app_migracion_aplicada;
                        CREATE POLICY rls_authenticated_all ON public.app_migracion_aplicada
                            FOR ALL TO authenticated USING (true) WITH CHECK (true);
                    END IF;
                END $$;
                """
            )
            _apply_ar_timezone_migration(cur)
            _cleanup_requested_products(cur)
            _cleanup_missing_local_uploads(cur)
            _sync_paid_web_orders_to_pos(cur)
    except Exception as e:
        logger.warning("No se pudo verificar migración automática de esquema: %s", e)
