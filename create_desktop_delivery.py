import os
import shutil
from pathlib import Path

desktop = Path(r"C:\Users\augus\OneDrive\Desktop")
entrega_dir = desktop / "Entrega_TIF_Final_Marroquineria"

if entrega_dir.exists():
    shutil.rmtree(entrega_dir)
entrega_dir.mkdir(parents=True, exist_ok=True)

# 1. Copiar informe final Word
shutil.copy("Informe_TIF_Final.docx", entrega_dir / "Informe_TIF_Final.docx")

# 2. Copiar scripts SQL corregidos
shutil.copy("Entrega_Final_TIF/ddl_tif.sql", entrega_dir / "ddl_tif.sql")
shutil.copy("Entrega_Final_TIF/dml-poblado_tif.sql", entrega_dir / "dml-poblado_tif.sql")
shutil.copy("Entrega_Final_TIF/consultas_tif.sql", entrega_dir / "consultas_tif.sql")

# 3. Copiar diagramas
diag_dir = entrega_dir / "diagramas"
diag_dir.mkdir(parents=True, exist_ok=True)
shutil.copy("der_diagrama.png", diag_dir / "DER_Marroquineria.png")
shutil.copy("diagrama_tablas.png", diag_dir / "Diagrama_Tablas_Marroquineria.png")
shutil.copy("Entrega_Final_TIF/DER_tif.drawio", diag_dir / "DER_tif.drawio")
shutil.copy("Entrega_Final_TIF/diagrama_tablas_tif.drawio", diag_dir / "diagrama_tablas_tif.drawio")

# 4. Copiar carpeta interfaz limpia (sin pycache)
def ignore_pycache(dir, files):
    return [f for f in files if f == "__pycache__" or f.endswith(".pyc")]

shutil.copytree("Entrega_Final_TIF/interfaz", entrega_dir / "interfaz", ignore=ignore_pycache)

# 5. Crear archivo de instrucciones para el docente
instrucciones = """============================================================
TRABAJO INTEGRADOR FINAL — CÁTEDRA DE BASES DE DATOS
Sistema de Gestión Comercial para Marroquinería
Alumnos: Augusto Barzola & Lucas Duarte
============================================================

CONTENIDO DEL PAQUETE DE ENTREGA:
1. Informe_TIF_Final.docx: Informe técnico completo con DER, Diagrama de Tablas,
   demostración formal en 3FN, explicación de triggers y FK compuesta,
   las 8 consultas complejas con sus tablas de resultados reales, y el desarrollo
   formal de Álgebra Relacional (árbol canónico de 2.496 tuplas vs optimizado).
2. ddl_tif.sql: Definición del esquema (13 tablas, restricciones CHECK, FK compuestas y triggers PL/pgSQL).
3. dml-poblado_tif.sql: Script de poblado corregido y consistente con datos reales.
4. consultas_tif.sql: Las 8 consultas complejas + consulta especial de 3 tablas con álgebra y SQL optimizado.
5. diagramas/: Diagramas vectoriales en .drawio y en formato de imagen .png.
6. interfaz/: Aplicación cliente transaccional desarrollada en Python (FastAPI + Bootstrap 5 + psycopg2 sin ORM).

------------------------------------------------------------
GUÍA RÁPIDA DE EJECUCIÓN:
------------------------------------------------------------
Paso 1: Crear y poblar la base de datos en PostgreSQL
   psql -U postgres -d postgres -c "CREATE DATABASE marroquineria;"
   psql -U postgres -d marroquineria -f ddl_tif.sql
   psql -U postgres -d marroquineria -f dml-poblado_tif.sql

Paso 2: Ejecutar las consultas SQL
   psql -U postgres -d marroquineria -f consultas_tif.sql

Paso 3 (Opcional): Iniciar la Interfaz de Gestión (POS y Reportes)
   1. Abrir una terminal en la carpeta 'interfaz/'.
   2. Instalar requerimientos:
      pip install -r requirements.txt
   3. Iniciar el servidor:
      python run.py
   4. Acceder en el navegador a:
      http://127.0.0.1:8000/dashboard
============================================================
"""

with open(entrega_dir / "INSTRUCCIONES_DE_EVALUACION.txt", "w", encoding="utf-8") as f:
    f.write(instrucciones)

print("Carpeta de Entrega creada exitosamente en:", entrega_dir)
