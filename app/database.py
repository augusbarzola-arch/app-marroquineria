import logging
from contextlib import contextmanager
from typing import Generator, Optional
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from app.config import settings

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
    Si commit=True, confirma automáticamente al terminar sin excepciones.
    Si ocurre una excepción, ejecuta rollback.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor(cursor_factory=RealDictCursor)
        try:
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
    Garantiza COMMIT al finalizar con éxito o ROLLBACK ante cualquier excepción.
    """
    with get_db_connection() as conn:
        try:
            conn.autocommit = False
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _cleanup_requested_products(cur) -> None:
    """Elimina de forma segura e idempotente los dos artículos solicitados por el usuario."""
    cur.execute(
        """
        SELECT id_producto
        FROM producto
        WHERE (LOWER(TRIM(nombre_producto)) = 'asdas' AND TRIM(COALESCE(sku, '')) = '1212')
           OR (TRIM(COALESCE(sku, '')) = '515-22532' AND UPPER(TRIM(nombre_producto)) = 'MOCHILA BOCA DE PEZ EVERLAST')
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

    cur.execute("DELETE FROM producto_imagen WHERE id_producto = ANY(%s)", (prod_ids,))
    cur.execute("DELETE FROM variante_producto WHERE id_producto = ANY(%s)", (prod_ids,))
    cur.execute("DELETE FROM producto WHERE id_producto = ANY(%s)", (prod_ids,))
    logger.info("Limpieza de productos solicitados completada (IDs eliminados: %s).", prod_ids)


def ensure_schema_migrations() -> None:
    """Asegura de forma idempotente columnas e índices requeridos por la app al iniciar."""
    try:
        with get_db_cursor(commit=True) as cur:
            cur.execute("ALTER TABLE producto ADD COLUMN IF NOT EXISTS genero VARCHAR(20)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_producto_genero ON producto (genero)")
            cur.execute("ALTER TABLE pedido_web ADD COLUMN IF NOT EXISTS comprobante_enviado_wa BOOLEAN NOT NULL DEFAULT FALSE")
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
                END $$;
                """
            )
            _cleanup_requested_products(cur)
    except Exception as e:
        logger.warning("No se pudo verificar migración automática de esquema: %s", e)
