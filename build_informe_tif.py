import json
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import parse_xml, OxmlElement
from docx.oxml.ns import nsdecls, qn

def set_cell_background(cell, color_hex):
    shading_xml = f'<w:shd {nsdecls("w")} w:fill="{color_hex}"/>'
    cell._tc.get_or_add_tcPr().append(parse_xml(shading_xml))

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('w:top', top), ('w:bottom', bottom), ('w:left', left), ('w:right', right)]:
        node = OxmlElement(m)
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def add_code_block(doc, text):
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.rows[0].cells[0]
    set_cell_background(cell, "F8FAFC")
    set_cell_margins(cell, 120, 120, 180, 180)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.15
    run = p.add_run(text.strip())
    run.font.name = "Consolas"
    run.font.size = Pt(8.5)
    run.font.color.rgb = RGBColor(30, 41, 59)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)

def build_informe():
    doc = docx.Document()

    # Márgenes de 2.2 cm
    for s in doc.sections:
        s.top_margin = Inches(0.85)
        s.bottom_margin = Inches(0.85)
        s.left_margin = Inches(0.85)
        s.right_margin = Inches(0.85)

    # -------------------------------------------------------------
    # PORTADA
    # -------------------------------------------------------------
    p_header = doc.add_paragraph()
    p_header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_uni = p_header.add_run("UNIVERSIDAD TECNOLÓGICA NACIONAL / FACULTAD REGIONAL\nCÁTEDRA DE BASES DE DATOS")
    r_uni.font.name = "Arial"
    r_uni.font.size = Pt(11)
    r_uni.font.bold = True
    r_uni.font.color.rgb = RGBColor(71, 85, 105)

    doc.add_paragraph().paragraph_format.space_after = Pt(12)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_title = p_title.add_run("TRABAJO INTEGRADOR FINAL\nINFORME TÉCNICO Y DEFENSIVO")
    r_title.font.name = "Arial"
    r_title.font.size = Pt(20)
    r_title.font.bold = True
    r_title.font.color.rgb = RGBColor(15, 23, 42)

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_sub = p_sub.add_run("Sistema de Gestión Comercial para Marroquinería:\nModelado Relacional en 3FN, Integridad a Nivel Motor y Optimización en Álgebra Relacional")
    r_sub.font.name = "Arial"
    r_sub.font.size = Pt(12)
    r_sub.font.color.rgb = RGBColor(51, 65, 85)

    doc.add_paragraph().paragraph_format.space_after = Pt(16)

    # Cuadro de Metadatos
    t_meta = doc.add_table(rows=4, cols=2)
    t_meta.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta_info = [
        ("Integrantes:", "Augusto Barzola & Lucas Duarte"),
        ("Asignatura:", "Bases de Datos — Proyecto Integrador Parte 1 y 2"),
        ("Motor Seleccionado:", "PostgreSQL 14+ (Procedural PL/pgSQL y Conexión Nativa)"),
        ("Fecha de Entrega:", "Noviembre 2026")
    ]
    for idx, (label, val) in enumerate(meta_info):
        r = t_meta.rows[idx]
        set_cell_background(r.cells[0], "F1F5F9")
        set_cell_background(r.cells[1], "FFFFFF")
        set_cell_margins(r.cells[0], 60, 60, 100, 100)
        set_cell_margins(r.cells[1], 60, 60, 100, 100)
        p0 = r.cells[0].paragraphs[0]
        p0.add_run(label).font.bold = True
        p0.runs[0].font.name = "Arial"
        p0.runs[0].font.size = Pt(9.5)
        p1 = r.cells[1].paragraphs[0]
        p1.add_run(val).font.name = "Arial"
        p1.runs[0].font.size = Pt(9.5)

    doc.add_page_break()

    # -------------------------------------------------------------
    # SECCIÓN 1: Contexto y Objetivo
    # -------------------------------------------------------------
    h1 = doc.add_heading("1. Contexto del Negocio y Objetivos del Modelo", level=1)
    h1.runs[0].font.name = "Arial"
    h1.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "El presente proyecto formaliza el diseño, implementación y optimización de una base de datos relacional orientada "
        "a la gestión comercial integral de una marroquinería (fábrica y venta minorista/mayorista de mochilas, bolsos, carteras, "
        "billeteras y valijas de viaje). En este dominio existen particularidades operativas que exigen un estricto rigor relacional:\n\n"
        "• Gestión Multidimensional de Artículos: Un producto base (por ejemplo, una 'Mochila Porta Notebook') no se vende en abstracto, "
        "sino en variantes físicas concretas definidas por la combinación ortogonal de color y tamaño. El inventario real debe controlarse "
        "estrictamente a nivel de variante y no a nivel de producto.\n"
        "• Integridad en las Operaciones de Post-Venta: En el rubro son sumamente habituales los cambios por talle o color, las reparaciones "
        "de cierres o costuras, y las devoluciones definitivas. Si el modelo no vincula la devolución exactamente con el renglón de la venta original, "
        "el negocio se expone a inconsistencias graves como registrar devoluciones de artículos que nunca fueron facturados o de tickets ajenos.\n"
        "• Autonomía del Motor para el Control de Inventario: La actualización de stock no debe delegarse a la lógica externa de las aplicaciones cliente. "
        "Tanto la compra de mercadería como la venta en mostrador o la devolución deben gobernar el stock directamente mediante triggers en el motor relacional, "
        "garantizando atomicidad y consistencia bajo cualquier canal de acceso."
    )

    # -------------------------------------------------------------
    # SECCIÓN 2: DER y Diagrama de Tablas
    # -------------------------------------------------------------
    h2 = doc.add_heading("2. Modelo Conceptual (DER) y Modelo Lógico Relacional", level=1)
    h2.runs[0].font.name = "Arial"
    h2.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "El diseño conceptual fue estructurado mediante un Diagrama Entidad-Relación (DER) que modela 13 entidades esenciales, "
        "diferenciando entidades maestras independientes y entidades débiles dependientes de identificación:"
    )

    # Insertar Imagen del DER
    doc.add_paragraph().paragraph_format.space_before = Pt(6)
    p_img_der = doc.add_paragraph()
    p_img_der.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_picture("der_diagrama.png", width=Inches(6.2))
    p_ep_der = doc.add_paragraph()
    p_ep_der.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_ep = p_ep_der.add_run("Figura 1: Diagrama Entidad-Relación (DER) formal del Sistema de Marroquinería.")
    r_ep.font.name = "Arial"
    r_ep.font.size = Pt(9)
    r_ep.font.italic = True

    p2 = doc.add_paragraph()
    p2.paragraph_format.line_spacing = 1.15
    p2.add_run(
        "A partir del DER se derivó el Diagrama de Tablas Relacionales (esquema lógico físico). En este esquema se destaca "
        "la resolución de las relaciones muchos a muchos y la definición de las entidades débiles 'detalle_venta' y 'detalle_compra', "
        "cuyas claves primarias son compuestas por el identificador del comprobante cabecera y el número secuencial de renglón. "
        "Asimismo, se aprecia el enlace referencial compuesto hacia la tabla 'devolucion':"
    )

    # Insertar Imagen del Diagrama de Tablas
    p_img_tab = doc.add_paragraph()
    p_img_tab.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_picture("diagrama_tablas.png", width=Inches(6.2))
    p_ep_tab = doc.add_paragraph()
    p_ep_tab.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_ep2 = p_ep_tab.add_run("Figura 2: Diagrama de Tablas Relacionales con especificación de PKs, FKs y restricciones de integridad.")
    r_ep2.font.name = "Arial"
    r_ep2.font.size = Pt(9)
    r_ep2.font.italic = True

    # -------------------------------------------------------------
    # SECCIÓN 3: Normalización en 3FN
    # -------------------------------------------------------------
    h3 = doc.add_heading("3. Justificación Teórica de Normalización en 3FN", level=1)
    h3.runs[0].font.name = "Arial"
    h3.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "El esquema relacional de 13 tablas se diseñó cumpliendo estrictamente con la Tercera Forma Normal (3FN), "
        "eliminando riesgos de anomalías de inserción, borrado y actualización:\n\n"
        "1. Primera Forma Normal (1FN): Cada atributo contiene exclusivamente valores atómicos e indivisibles. No existen grupos repetitivos "
        "ni listas dentro de columnas (por ejemplo, los colores y talles no se almacenan como cadenas concatenadas dentro del producto, sino en registros tabulares independientes). "
        "Cada tabla posee una clave primaria formalmente definida.\n\n"
        "2. Segunda Forma Normal (2FN): Cumpliendo 1FN, ningún atributo no clave depende funcionalmente de una parte propia de una clave primaria compuesta. "
        "En 'detalle_venta(id_venta, renglon_venta)', la 'cantidad' y el 'precio_unitario_cobrado' dependen de la combinación completa del comprobante y el ítem, "
        "mientras que la descripción del producto o el porcentaje de descuento del medio de pago residen en sus entidades correspondientes y no en el detalle.\n\n"
        "3. Tercera Forma Normal (3FN): Cumpliendo 2FN, ningún atributo no clave depende transitivamente de la clave primaria. "
        "Por ejemplo, el nombre del material o de la categoría no se duplican en la tabla 'producto', sino que se referencian mediante sus claves foráneas 'id_material' e 'id_categoria'. "
        "De igual manera, el recargo o descuento financiero se asocia unívocamente a 'medio_pago' y no a la venta, evitando inconsistencias si las condiciones comerciales varían."
    )

    # -------------------------------------------------------------
    # SECCIÓN 4: Triggers y FK Compuesta
    # -------------------------------------------------------------
    h4 = doc.add_heading("4. Integridad Transaccional: Triggers de Stock y Clave Foránea Compuesta", level=1)
    h4.runs[0].font.name = "Arial"
    h4.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "En respuesta a las observaciones formuladas en la Segunda Entrega, se auditó e implementó la lógica procedural en el motor PostgreSQL:\n\n"
        "4.1. Garantía de Integridad en Devoluciones (FK Compuesta y CHECK)\n"
        "La tabla 'devolucion' vincula la operación de cambio o devolución directamente contra la entidad débil 'detalle_venta'. "
        "Si se utilizara una clave foránea simple únicamente hacia 'id_venta', el SGBD permitiría que un cliente devuelva una variante "
        "que jamás formó parte de ese ticket de venta. Con la clave foránea compuesta (id_venta, renglon_venta), PostgreSQL rechaza cualquier intento "
        "de ingresar un renglón no vendido en esa transacción:\n"
    )

    add_code_block(doc, """-- Definición rigurosa de clave foránea compuesta y restricción CHECK
FOREIGN KEY (id_venta, renglon_venta)
    REFERENCES detalle_venta(id_venta, renglon_venta)
    ON DELETE CASCADE,

-- CHECK: si el motivo es CAMBIO, es obligatorio indicar la variante nueva de reemplazo;
-- si el motivo es DEVOLUCION o REPARACION, id_variante_nueva debe permanecer en NULL.
CONSTRAINT chk_cambio CHECK ((motivo = 'CAMBIO') = (id_variante_nueva IS NOT NULL))""")

    p_trg = doc.add_paragraph()
    p_trg.paragraph_format.line_spacing = 1.15
    p_trg.add_run(
        "4.2. Triggers de Inventario en PL/pgSQL\n"
        "Para asegurar que el stock físico sea incorruptible e independiente de cualquier aplicación cliente, "
        "se implementaron triggers procedurales que operan ante eventos AFTER INSERT/DELETE:\n"
        "• Venta: Dispara 'fn_venta_stock_ins()', decrementando automáticamente el 'stock_actual' de la variante involucrada.\n"
        "• Compra: Dispara 'fn_compra_stock_ins()', incrementando el stock al ingresar mercadería del proveedor.\n"
        "• Devolución: Dispara 'fn_devolucion_stock_ins()', recuperando la variante original a través de (id_venta, renglon_venta). "
        "Si el motivo es 'DEVOLUCION', reintegra la cantidad al stock; si es 'CAMBIO', reintegra la variante devuelta y descuenta la variante nueva entregada; "
        "y si es 'REPARACION', mantiene el stock inalterado ya que el producto retornará al cliente tras el servicio técnico."
    )

    doc.add_page_break()

    # -------------------------------------------------------------
    # SECCIÓN 5: Consultas Complejas y Resultados
    # -------------------------------------------------------------
    h5 = doc.add_heading("5. Consultas Complejas Implementadas y Resultados Reales", level=1)
    h5.runs[0].font.name = "Arial"
    h5.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "Se corrigió y enriqueció el script DML de poblado ('dml-poblado_tif.sql') con datos consistentes y suficientes "
        "para que cada una de las consultas de negocio devuelva información real y verificable. A continuación se detallan las 8 consultas requeridas, "
        "su justificación técnica y la tabla con los resultados obtenidos directamente en PostgreSQL:"
    )

    with open('data_consultas_res.json', 'r', encoding='utf-8') as f:
        res_data = json.load(f)

    # Detalle de cada consulta
    consultas_info = [
        ("Consulta 1: Stock Total por Producto, Color y Tamaño (JOIN 4 Tablas)",
         "Permite conocer el inventario discriminado por variante física, uniendo variante_producto con producto, color y tamano.",
         """SELECT p.nombre_producto, c.nombre_color, t.nombre_tamano, v.stock_actual, v.stock_minimo
FROM variante_producto v
JOIN producto p ON p.id_producto = v.id_producto
JOIN color    c ON c.id_color    = v.id_color
JOIN tamano   t ON t.id_tamano   = v.id_tamano
ORDER BY p.nombre_producto, c.nombre_color, t.nombre_tamano;""",
         "c1", ["nombre_producto", "nombre_color", "nombre_tamano", "stock_actual", "stock_minimo"],
         ["Producto", "Color", "Talle", "Stock Act.", "Stock Mín."]),

        ("Consulta 2: Variantes en Nivel Crítico o Bajo Stock Mínimo (Filtro Comparativo)",
         "Identifica faltantes de reposición comparando columnas de una misma tabla (stock_actual <= stock_minimo).",
         """SELECT p.nombre_producto, c.nombre_color, t.nombre_tamano, v.stock_actual, v.stock_minimo
FROM variante_producto v
JOIN producto p ON p.id_producto = v.id_producto
JOIN color    c ON c.id_color    = v.id_color
JOIN tamano   t ON t.id_tamano   = v.id_tamano
WHERE v.stock_actual <= v.stock_minimo
ORDER BY p.nombre_producto;""",
         "c2", ["nombre_producto", "nombre_color", "nombre_tamano", "stock_actual", "stock_minimo"],
         ["Producto", "Color", "Talle", "Stock Act.", "Stock Mín."]),

        ("Consulta 3: Ventas del Último Día de Actividad (Subconsulta Escalar)",
         "Calcula dinámicamente las ventas de la fecha más reciente registrada usando MAX(DATE(fecha_hora)).",
         """SELECT v.id_venta, v.fecha_hora, mp.nombre_medio, v.monto_total
FROM venta v
JOIN medio_pago mp ON mp.id_medio_pago = v.id_medio_pago
WHERE DATE(v.fecha_hora) = (SELECT MAX(DATE(fecha_hora)) FROM venta)
ORDER BY v.fecha_hora;""",
         "c3", ["id_venta", "fecha_hora", "nombre_medio", "monto_total"],
         ["ID Venta", "Fecha y Hora", "Medio de Pago", "Monto Total"]),

        ("Consulta 4: Devoluciones del Último Mes Registrado (JOIN 5 Tablas con FK Compuesta)",
         "Trae el historial de devoluciones del período más reciente utilizando el enlace compuesto (id_venta, renglon_venta).",
         """SELECT d.id_devolucion, d.fecha, d.motivo, p.nombre_producto, c.nombre_color, d.cantidad, d.monto_diferencia
FROM devolucion d
JOIN detalle_venta     dv ON dv.id_venta      = d.id_venta
                          AND dv.renglon_venta = d.renglon_venta
JOIN variante_producto v  ON v.id_variante    = dv.id_variante
JOIN producto          p  ON p.id_producto    = v.id_producto
JOIN color             c  ON c.id_color       = v.id_color
WHERE DATE_TRUNC('month', d.fecha) = (
    SELECT DATE_TRUNC('month', MAX(fecha)) FROM devolucion
)
ORDER BY d.fecha;""",
         "c4", ["id_devolucion", "fecha", "motivo", "nombre_producto", "nombre_color", "cantidad", "monto_diferencia"],
         ["ID Dev.", "Fecha", "Motivo", "Producto", "Color", "Cant.", "Diferencia"]),

        ("Consulta 5: Productos que Registraron Ventas Efectivas (Subconsulta Correlacionada EXISTS)",
         "Filtra los artículos que tuvieron al menos un movimiento de salida en el historial de ventas.",
         """SELECT p.id_producto, p.nombre_producto, p.precio_lista
FROM producto p
WHERE EXISTS (
    SELECT 1
    FROM variante_producto v
    JOIN detalle_venta dv ON dv.id_variante = v.id_variante
    WHERE v.id_producto = p.id_producto
)
ORDER BY p.nombre_producto;""",
         "c5", ["id_producto", "nombre_producto", "precio_lista"],
         ["ID Prod.", "Nombre del Producto", "Precio Lista"]),

        ("Consulta 6: Variantes que NUNCA se Vendieron (NOT EXISTS)",
         "Detecta inventario estancado o sin tracción comercial mediante una subconsulta negada hacia detalle_venta.",
         """SELECT v.id_variante, p.nombre_producto, c.nombre_color, t.nombre_tamano, v.stock_actual
FROM variante_producto v
JOIN producto p ON p.id_producto = v.id_producto
JOIN color    c ON c.id_color    = v.id_color
JOIN tamano   t ON t.id_tamano   = v.id_tamano
WHERE NOT EXISTS (
    SELECT 1
    FROM detalle_venta dv
    WHERE dv.id_variante = v.id_variante
)
ORDER BY p.nombre_producto, c.nombre_color;""",
         "c6", ["id_variante", "nombre_producto", "nombre_color", "nombre_tamano", "stock_actual"],
         ["ID Var.", "Producto", "Color", "Talle", "Stock Actual"]),

        ("Consulta 7: Productos con al Menos una Variante Agotada (Subconsulta IN)",
         "Determina productos que tienen stock cero en cualquiera de sus combinaciones para emitir órdenes de compra.",
         """SELECT p.id_producto, p.nombre_producto, p.precio_lista
FROM producto p
WHERE p.id_producto IN (
    SELECT v.id_producto
    FROM variante_producto v
    WHERE v.stock_actual = 0
)
ORDER BY p.nombre_producto;""",
         "c7", ["id_producto", "nombre_producto", "precio_lista"],
         ["ID Prod.", "Nombre del Producto", "Precio Lista"]),

        ("Consulta 8: Categorías con Más de 4 Productos Distintos (GROUP BY + HAVING)",
         "Agrupa los productos por su categoría y filtra únicamente aquellas que superan el umbral establecido mediante HAVING.",
         """SELECT c.id_categoria, c.nombre_categoria, COUNT(p.id_producto) AS cantidad_productos
FROM categoria c
JOIN producto p ON p.id_categoria = c.id_categoria
GROUP BY c.id_categoria, c.nombre_categoria
HAVING COUNT(p.id_producto) > 4
ORDER BY cantidad_productos DESC;""",
         "c8", ["id_categoria", "nombre_categoria", "cantidad_productos"],
         ["ID Cat.", "Nombre de la Categoría", "Cantidad de Productos"])
    ]

    for title, desc, sql, key, fields, headers in consultas_info:
        h = doc.add_heading(title, level=2)
        h.runs[0].font.name = "Arial"
        h.runs[0].font.size = Pt(11)
        h.runs[0].font.color.rgb = RGBColor(30, 41, 59)

        p_desc = doc.add_paragraph()
        p_desc.paragraph_format.line_spacing = 1.15
        p_desc.add_run(desc).font.italic = True

        add_code_block(doc, sql)

        # Tabla de resultados
        filas = res_data.get(key, [])
        if filas:
            t = doc.add_table(rows=1 + len(filas), cols=len(headers))
            t.alignment = WD_TABLE_ALIGNMENT.CENTER
            hdr = t.rows[0].cells
            for c_idx, h_text in enumerate(headers):
                hdr[c_idx].text = h_text
                set_cell_background(hdr[c_idx], "0F172A")
                set_cell_margins(hdr[c_idx], 50, 50, 80, 80)
                p_c = hdr[c_idx].paragraphs[0]
                p_c.runs[0].font.bold = True
                p_c.runs[0].font.name = "Arial"
                p_c.runs[0].font.size = Pt(8.5)
                p_c.runs[0].font.color.rgb = RGBColor(255, 255, 255)

            for r_idx, row_dict in enumerate(filas, start=1):
                r_cells = t.rows[r_idx].cells
                bg_color = "F8FAFC" if r_idx % 2 == 0 else "FFFFFF"
                for c_idx, f_name in enumerate(fields):
                    val = row_dict.get(f_name, "")
                    r_cells[c_idx].text = str(val)
                    set_cell_background(r_cells[c_idx], bg_color)
                    set_cell_margins(r_cells[c_idx], 40, 40, 80, 80)
                    p_val = r_cells[c_idx].paragraphs[0]
                    p_val.runs[0].font.name = "Arial"
                    p_val.runs[0].font.size = Pt(8)
                    p_val.runs[0].font.color.rgb = RGBColor(30, 41, 59)

            p_filas = doc.add_paragraph()
            p_filas.paragraph_format.space_before = Pt(3)
            p_filas.paragraph_format.space_after = Pt(10)
            r_cnt = p_filas.add_run(f"Total tuplas devueltas: {len(filas)} fila(s).")
            r_cnt.font.size = Pt(8.5)
            r_cnt.font.bold = True
            r_cnt.font.color.rgb = RGBColor(16, 185, 129)

    doc.add_page_break()

    # -------------------------------------------------------------
    # SECCIÓN 6: Consulta Especial y Álgebra Relacional
    # -------------------------------------------------------------
    h6 = doc.add_heading("6. Consulta Especial de Tres Tablas y Optimización Heurística en Álgebra Relacional", level=1)
    h6.runs[0].font.name = "Arial"
    h6.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "En estricto cumplimiento del Punto 3 de la Parte 2 de la consigna, se formuló una consulta que involucra "
        "tres relaciones ('producto', 'categoria' y 'variante_producto'), combinando enlaces por clave foránea, "
        "una condición de igualdad unaria y una condición de rango numérico:\n\n"
        "Enunciado Comercial:\n"
        "«Listar el nombre del producto, la categoría y el stock actual de aquellos artículos pertenecientes a la categoría "
        "'Mochilas y Monomochilas' que cuenten con variantes cuyo stock físico actual sea mayor a 20 unidades.»\n\n"
        "6.1. Expresión SQL Original (Forma Canónica con Producto Cartesiano):"
    )

    sql_canonica = """SELECT p.nombre_producto,
       c.nombre_categoria,
       v.stock_actual
FROM producto p, categoria c, variante_producto v
WHERE p.id_categoria = c.id_categoria                -- Enlace por igualdad
  AND v.id_producto  = p.id_producto                 -- Enlace por igualdad
  AND c.nombre_categoria = 'Mochilas y Monomochilas' -- Filtro de igualdad
  AND v.stock_actual > 20;                           -- Filtro de rango (>)"""
    add_code_block(doc, sql_canonica)

    p_alg = doc.add_paragraph()
    p_alg.paragraph_format.line_spacing = 1.15
    p_alg.add_run(
        "6.2. Árbol de Ejecución Canónico y Cálculo de Cardinalidad Real\n"
        "En la representación canónica sin optimizar, el motor ejecuta en primer término el producto cartesiano completo "
        "de las tres relaciones y recién en la cúspide aplica la conjunción total de filtros y reuniones:\n"
    )

    arbol_canonico_text = """        π [ p.nombre_producto, c.nombre_categoria, v.stock_actual ]
                                   |
        σ [ c.nombre_categoria = 'Mochilas y Monomochilas' ∧ v.stock_actual > 20 
            ∧ p.id_categoria = c.id_categoria ∧ v.id_producto = p.id_producto ]
                                   |
                                   ×  (Producto Cartesiano)
                                  / \\
                                 ×   [ variante_producto v ]  (|V| = 26)
                                / \\
            [ producto p ]     [ categoria c ]  (|P| = 16, |C| = 6)

Análisis del Costo Intermedio Real en PostgreSQL:
• Cardinalidad de las tablas base pobladas: |Producto| = 16, |Categoria| = 6, |Variante| = 26.
• Producto cartesiano total: |P| × |C| × |V| = 16 × 6 × 26 = 2.496 TUPLAS INTERMEDIAS.
• Ineficiencia: Se combinan millones de bytes en memoria temporal antes de descartar registros irrelevantes."""
    add_code_block(doc, arbol_canonico_text)

    p_opt = doc.add_paragraph()
    p_opt.paragraph_format.line_spacing = 1.15
    p_opt.add_run(
        "6.3. Aplicación Formal de Reglas de Equivalencia Heurística\n"
        "Siguiendo las directivas dictadas por la cátedra, se aplicaron tres heurísticas formales de optimización:\n\n"
        "1. Push-Down de Selecciones (σ): Bajar las condiciones unarias lo más cerca posible de las hojas del árbol relacional:\n"
        "   • σ[c.nombre_categoria = 'Mochilas y Monomochilas'](categoria): Reduce la relación de 6 tuplas a únicamente 1 tupla.\n"
        "   • σ[v.stock_actual > 20](variante_producto): Reduce la relación de 26 variantes a 6 tuplas filtradas.\n\n"
        "2. Push-Down de Proyecciones (π): Proyectar de manera anticipada exclusivamente los atributos requeridos para los enlaces posteriores y la proyección final, "
        "eliminando columnas innecesarias como costos, precios, descripciones o identificadores secundarios:\n"
        "   • Sobre Categoria: π [id_categoria, nombre_categoria]\n"
        "   • Sobre Producto: π [id_producto, id_categoria, nombre_producto]\n"
        "   • Sobre Variante: π [id_producto, stock_actual]\n\n"
        "3. Transformación de Productos Cartesianos en Reuniones Naturales (⋈): Se sustituyen los operadores '×' por reuniones condicionales "
        "aprovechando las restricciones de clave foránea preexistentes.\n\n"
        "6.4. Árbol de Ejecución Optimizado:"
    )

    arbol_optimizado_text = """               π [ p.nombre_producto, c.nombre_categoria, v.stock_actual ]
                                            |
                         ⋈ [ v.id_producto = p.id_producto ]
                        /                                  \\
         π [ id_producto, stock_actual ]      π [ id_producto, nombre_producto, c.nombre_categoria ]
                        |                                            |
            σ [ v.stock_actual > 20 ]               ⋈ [ p.id_categoria = c.id_categoria ]
                        |                          /                                  \\
              [ variante_producto v ]    π [ id_producto, id_categoria,     π [ id_categoria, nombre_categoria ]
                                             nombre_producto ]                                |
                                                     |                      σ [ nombre_cat = 'Mochilas...' ]
                                               [ producto p ]                                 |
                                                                                        [ categoria c ]

Costo Intermedio Optimizado:
• Rama Categoria filtrada: 1 tupla.
• Rama Join Categoria ⋈ Producto: 5 tuplas (solo los artículos de la categoría elegida).
• Rama Variante filtrada: 6 tuplas.
• Reunión final: 6 tuplas.
• Reducción de Costo: De 2.496 tuplas cartesianas iniciales a menos de 15 tuplas intermedias en memoria."""
    add_code_block(doc, arbol_optimizado_text)

    p_sql_opt = doc.add_paragraph()
    p_sql_opt.paragraph_format.line_spacing = 1.15
    p_sql_opt.add_run("6.5. Consulta SQL Optimizada (Reflejando la estructura del árbol relacional):")

    sql_optimizada = """SELECT p.nombre_producto,
       c.nombre_categoria,
       v.stock_actual
FROM (
    SELECT id_categoria, nombre_categoria
    FROM categoria
    WHERE nombre_categoria = 'Mochilas y Monomochilas'  -- Selección bajada a Categoria
) c
JOIN (
    SELECT id_producto, id_categoria, nombre_producto
    FROM producto                                      -- Proyección bajada a Producto
) p ON p.id_categoria = c.id_categoria
JOIN (
    SELECT id_producto, stock_actual
    FROM variante_producto
    WHERE stock_actual > 20                            -- Selección bajada a Variante
) v ON v.id_producto = p.id_producto
ORDER BY p.nombre_producto, v.stock_actual DESC;"""
    add_code_block(doc, sql_optimizada)

    # Resultados devueltos por el álgebra
    p_res_alg = doc.add_paragraph()
    p_res_alg.paragraph_format.space_before = Pt(4)
    p_res_alg.add_run("Resultado Obtenido en PostgreSQL (Coincidencia determinística entre canónica y optimizada):").font.bold = True

    t_alg = doc.add_table(rows=1 + len(res_data["algebra"]), cols=3)
    t_alg.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_a = t_alg.rows[0].cells
    hdr_a[0].text = "Nombre del Producto"
    hdr_a[1].text = "Categoría"
    hdr_a[2].text = "Stock Físico Actual"
    for cell in hdr_a:
        set_cell_background(cell, "0F172A")
        set_cell_margins(cell, 50, 50, 80, 80)
        p_c = cell.paragraphs[0]
        p_c.runs[0].font.bold = True
        p_c.runs[0].font.name = "Arial"
        p_c.runs[0].font.size = Pt(8.5)
        p_c.runs[0].font.color.rgb = RGBColor(255, 255, 255)

    for r_idx, row in enumerate(res_data["algebra"], start=1):
        cells = t_alg.rows[r_idx].cells
        bg = "F8FAFC" if r_idx % 2 == 0 else "FFFFFF"
        cells[0].text = row["nombre_producto"]
        cells[1].text = row["nombre_categoria"]
        cells[2].text = str(row["stock_actual"])
        for cell in cells:
            set_cell_background(cell, bg)
            set_cell_margins(cell, 40, 40, 80, 80)
            p_val = cell.paragraphs[0]
            p_val.runs[0].font.name = "Arial"
            p_val.runs[0].font.size = Pt(8)
            p_val.runs[0].font.color.rgb = RGBColor(30, 41, 59)

    doc.add_page_break()

    # -------------------------------------------------------------
    # SECCIÓN 7: Interfaz de Acceso a Datos
    # -------------------------------------------------------------
    h7 = doc.add_heading("7. Interfaz de Acceso a Datos y Gestión de Transacciones (Python / FastAPI)", level=1)
    h7.runs[0].font.name = "Arial"
    h7.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.add_run(
        "En cumplimiento de la Parte 2 (Punto 4 de la consigna oficial), se implementó una interfaz visual de acceso a datos "
        "desarrollada en Python utilizando el framework FastAPI, Jinja2 y Bootstrap 5, alojada en el directorio adjunto 'interfaz/'.\n\n"
        "7.1. Justificación de Diseño: SQL Directo vs ORM\n"
        "La aplicación no utiliza capas ORM (Object-Relational Mapping como SQLAlchemy o Tortoise), sino que implementa acceso directo "
        "mediante 'psycopg2' con un pool de conexiones multihilo ('ThreadedConnectionPool'). Esta decisión persigue dos objetivos fundamentales:\n"
        "• Control Transaccional Estricto: Delimitación explícita de bloques ACID con 'BEGIN', 'COMMIT' y 'ROLLBACK' ante fallos, sin transacciones implícitas ocultas.\n"
        "• Seguridad e Inyección SQL: Todas las consultas se ejecutan con tuplas de parámetros independientes (%s), forzando al motor a compilar el plan de ejecución de forma aislada de los literales ingresados por el usuario.\n\n"
        "7.2. Valor Agregado Comercial y Prevención de Errores en la Base de Datos\n"
        "La interfaz proporciona un valor sustancial que excede la ejecución de comandos SQL planos:\n"
        "• Verificación Previa al COMMIT (Punto de Venta): En el POS se diseñó un carrito interactivo que valida existencias físicas en tiempo real. "
        "Antes de impactar la venta, se genera un ticket de previsualización que exige confirmación explícita del operario. Esto evita transacciones erróneas en PostgreSQL "
        "que requerirían costosas transacciones compensatorias (anulaciones o notas de crédito).\n"
        "• Bloqueo Pesimista contra Sobreventas: En el backend, la venta ejecuta 'SELECT ... FOR UPDATE' sobre la variante seleccionada, "
        "previniendo condiciones de carrera si dos cajas intentan facturar el último artículo disponible.\n"
        "• Reportes y KPIs Analíticos: La interfaz calcula en tiempo real métricas de inventario inmovilizado, márgenes de ganancia estimados y saldos críticos.\n\n"
        "7.3. Instrucciones de Despliegue Local de la Interfaz\n"
        "Para ejecutar la interfaz en un entorno de evaluación local:\n"
        "1. Disponer de Python 3.11+ y el motor PostgreSQL activo con la base 'marroquineria' ya poblada con 'ddl_tif.sql' y 'dml-poblado_tif.sql'.\n"
        "2. Abrir una terminal en la carpeta 'interfaz/' e instalar dependencias: pip install -r requirements.txt\n"
        "3. Iniciar el servidor web: python run.py\n"
        "4. Acceder desde cualquier navegador a: http://127.0.0.1:8000/dashboard"
    )

    # -------------------------------------------------------------
    # SECCIÓN 8: Conclusiones
    # -------------------------------------------------------------
    h8 = doc.add_heading("8. Conclusiones Académicas", level=1)
    h8.runs[0].font.name = "Arial"
    h8.runs[0].font.color.rgb = RGBColor(15, 23, 42)

    p_fin = doc.add_paragraph()
    p_fin.paragraph_format.line_spacing = 1.15
    p_fin.add_run(
        "El desarrollo del Trabajo Integrador Final permitió consolidar los principios teóricos y prácticos de la ingeniería de bases de datos relacionales:\n\n"
        "1. La robustez y soberanía de los datos debe radicar en el SGBD y no en las aplicaciones cliente. La implementación de triggers procedurales "
        "y claves foráneas compuestas en PostgreSQL garantiza que el inventario y las devoluciones sean íntegros independientemente de la herramienta que inserte los datos.\n\n"
        "2. La normalización formal en 3FN es la herramienta determinante para erradicar redundancias y anomalías operativas en esquemas complejos multidimensionales.\n\n"
        "3. El análisis formal en Álgebra Relacional demuestra empíricamente cómo la heurística de push-down de selecciones y proyecciones "
        "reduce drásticamente la cardinalidad de tuplas intermedias (en nuestro caso, de 2.496 tuplas cartesianas a menos de 15 tuplas optimizadas), "
        "aliviando el consumo de memoria de trabajo y optimizando el tiempo de respuesta del motor.\n\n"
        "4. El acceso mediante SQL directo parametrizado otorga un control transparente sobre los planes de ejecución y el aislamiento transaccional, "
        "garantizando un sistema comercial confiable, seguro y escalable."
    )

    doc.save("Informe_TIF_Final.docx")
    print("Documento Informe_TIF_Final.docx generado con éxito!")

if __name__ == "__main__":
    build_informe()
