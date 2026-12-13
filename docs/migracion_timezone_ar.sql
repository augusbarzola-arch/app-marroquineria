-- ============================================================================
-- Migración: Corrección de Zona Horaria a Argentina (America/Argentina/Buenos_Aires, UTC-3)
-- ============================================================================
-- Las columnas TIMESTAMP de venta, compra, devolucion y pedido_web almacenan
-- hora local sin zona horaria (TIMESTAMP WITHOUT TIME ZONE).
-- En Supabase/Render (cuya zona horaria nativa por defecto es UTC), los registros
-- históricos quedaron guardados +3 horas adelantados respecto de hora argentina.
--
-- Esta migración también se ejecuta de forma automática e idempotente al iniciar
-- la aplicación mediante ensure_schema_migrations() en app/database.py, únicamente
-- cuando pg_settings.reset_val para 'TimeZone' corresponde a UTC/GMT.
-- ============================================================================

CREATE TABLE IF NOT EXISTS app_migracion_aplicada (
    clave VARCHAR(100) PRIMARY KEY,
    aplicada_en TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    detalle TEXT
);

DO $$
DECLARE
    v_native_tz TEXT;
    v_pedidos INT := 0;
    v_ventas INT := 0;
    v_compras INT := 0;
    v_devoluciones INT := 0;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
       AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        ALTER TABLE public.app_migracion_aplicada ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.app_migracion_aplicada FROM anon;
        GRANT SELECT, INSERT, UPDATE, DELETE ON public.app_migracion_aplicada TO authenticated;
        DROP POLICY IF EXISTS rls_authenticated_all ON public.app_migracion_aplicada;
        CREATE POLICY rls_authenticated_all ON public.app_migracion_aplicada
            FOR ALL TO authenticated USING (true) WITH CHECK (true);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM app_migracion_aplicada WHERE clave = 'fix_utc_to_ar_timestamps_v1'
    ) THEN
        SELECT reset_val INTO v_native_tz
        FROM pg_settings
        WHERE name = 'TimeZone';

        IF UPPER(COALESCE(v_native_tz, '')) IN ('UTC', 'ETC/UTC', 'GMT', 'UCT', 'GREENWICH', 'UNIVERSAL', 'ZULU')
           OR UPPER(COALESCE(v_native_tz, '')) LIKE 'UTC%' THEN
            UPDATE pedido_web
            SET fecha_creacion = fecha_creacion - INTERVAL '3 hours',
                fecha_expiracion = CASE
                    WHEN fecha_expiracion IS NOT NULL THEN fecha_expiracion - INTERVAL '3 hours'
                    ELSE NULL
                END;
            GET DIAGNOSTICS v_pedidos = ROW_COUNT;

            UPDATE venta
            SET fecha_hora = fecha_hora - INTERVAL '3 hours';
            GET DIAGNOSTICS v_ventas = ROW_COUNT;

            UPDATE compra
            SET fecha_compra = fecha_compra - INTERVAL '3 hours';
            GET DIAGNOSTICS v_compras = ROW_COUNT;

            UPDATE devolucion
            SET fecha = fecha - INTERVAL '3 hours';
            GET DIAGNOSTICS v_devoluciones = ROW_COUNT;

            INSERT INTO app_migracion_aplicada (clave, detalle)
            VALUES (
                'fix_utc_to_ar_timestamps_v1',
                format(
                    'Desplazamiento -3h desde %s (pedido_web=%s, venta=%s, compra=%s, devolucion=%s)',
                    v_native_tz, v_pedidos, v_ventas, v_compras, v_devoluciones
                )
            )
            ON CONFLICT (clave) DO NOTHING;
        ELSE
            INSERT INTO app_migracion_aplicada (clave, detalle)
            VALUES (
                'fix_utc_to_ar_timestamps_v1',
                format('Sin desplazamiento: TimeZone nativa = %s', COALESCE(v_native_tz, 'desconocida'))
            )
            ON CONFLICT (clave) DO NOTHING;
        END IF;
    END IF;
END $$;
