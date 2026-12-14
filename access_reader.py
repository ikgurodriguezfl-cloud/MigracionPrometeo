"""
Lectura de base de datos Access (.mdb) de Prometeo.
Extrae registros de FICHAS y EJEMPLARES y los devuelve como diccionarios.
"""
import os
import hashlib
from contextlib import closing
import re
import pyodbc
from typing import List, Dict, Optional, Iterator
from datetime import datetime


def huella_respaldo(ruta):
    digest = hashlib.sha256()
    with open(ruta, 'rb') as respaldo:
        for bloque in iter(lambda: respaldo.read(1024 * 1024), b''):
            digest.update(bloque)
    return digest.hexdigest()


class AccessReader:
    """Lee fichas y ejemplares de Prometeo mediante el controlador ODBC."""

    # Columnas consultadas posteriormente para convertir fichas y ejemplares.
    CAMPOS_REQUERIDOS = {
        "FICHAS": (
            "Ficha_No", "Fecha", "FechaMod", "DatosFijos", "EtiquetasMARC",
            "TipoMaterial", "ISBN", "Titulo", "Autor", "Clasificacion",
        ),
        "EJEMPLARES": (
            "Ficha_No", "NumAdqui", "FechaIngreso", "Biblioteca",
            "Volumen", "Ejemplar", "Tomo", "Accesible",
        ),
    }

    def __init__(self, mdb_path: str, driver: str = "{Microsoft Access Driver (*.mdb, *.accdb)}"):
        """Conserva la ruta y el controlador de la copia de Access."""
        self.mdb_path = mdb_path
        self.driver = driver
        self.conn_str = (
            f"DRIVER={driver};"
            f"DBQ={mdb_path};ReadOnly=1;"
        )
        self._conn = None

    def connect(self):
        """Abre la conexión ODBC al respaldo seleccionado."""
        self._conn = pyodbc.connect(self.conn_str)
        return self._conn

    def close(self):
        """Libera la conexión al archivo."""
        if self._conn:
            self._conn.close()
            self._conn = None

    @property
    def conn(self):
        """Abre la conexión bajo demanda y devuelve la conexión activa."""
        if self._conn is None:
            self.connect()
        return self._conn

    def test_connection(self) -> bool:
        """Comprueba que el respaldo se pueda abrir con el controlador instalado."""
        try:
            self.connect()
            self.close()
            return True
        except Exception:
            return False

    def validar_archivo(self) -> List[str]:
        """Valida extension, existencia, contenido y tablas/campos de la copia."""
        errores = []
        extension = os.path.splitext(self.mdb_path)[1].lower()
        if extension not in {".mdb", ".accdb"}:
            errores.append("El archivo debe tener extension .mdb o .accdb.")
        if not os.path.isfile(self.mdb_path):
            errores.append("El archivo seleccionado no existe o no es un archivo.")
        elif os.path.getsize(self.mdb_path) == 0:
            errores.append("El archivo seleccionado esta vacio.")

        if errores:
            return errores

        cursor = self.conn.cursor()
        for tabla, campos in self.CAMPOS_REQUERIDOS.items():
            seleccion = ", ".join(f"[{campo}]" for campo in campos)
            try:
                cursor.execute(f"SELECT {seleccion} FROM [{tabla}] WHERE 1=0")
            except pyodbc.Error as error:
                errores.append(
                    f"La tabla {tabla} no contiene la estructura requerida: {error}"
                )
        return errores

    def validar_relaciones(self):
        """Evita omitir ejemplares sin ficha o asignarlos a fichas duplicadas."""
        with closing(self.conn.cursor()) as cursor:
            cursor.execute('SELECT TOP 1 Ficha_No FROM FICHAS GROUP BY Ficha_No '
                           'HAVING Count(*) > 1 OR Ficha_No Is Null')
            if cursor.fetchone() is not None:
                raise ValueError('Hay fichas sin número o con número repetido en Access. Revisa Ficha_No.')
            cursor.execute('SELECT TOP 1 e.Ficha_No FROM EJEMPLARES AS e '
                           'LEFT JOIN FICHAS AS f ON e.Ficha_No = f.Ficha_No '
                           'WHERE f.Ficha_No IS NULL')
            if cursor.fetchone() is not None:
                raise ValueError('Hay ejemplares sin ficha asociada. Revisa Ficha_No en EJEMPLARES.')

    def leer_fichas(self, limite: Optional[int] = None) -> List[Dict]:
        """
        Lee la tabla FICHAS. Devuelve lista de diccionarios con las columnas:
        Ficha_No, Fecha, FechaMod, DatosFijos, EtiquetasMARC, TipoMaterial,
        ISBN, Titulo, Autor, Clasificacion
        """
        return [ficha for bloque in self.iterar_bloques(limite) for ficha in bloque]

    def iterar_bloques(self, limite=None, tamano=250):
        """Lee un bloque a la vez en un orden estable, incluso al repetir un lote."""
        cursor = self.conn.cursor()
        try:
            tope = f'TOP {int(limite)} ' if limite and limite > 0 else ''
            cursor.execute(
                f'SELECT {tope}Ficha_No, Fecha, FechaMod, DatosFijos, EtiquetasMARC, '
                'TipoMaterial, ISBN, Titulo, Autor, Clasificacion FROM FICHAS ORDER BY Ficha_No'
            )
            columnas = [desc[0] for desc in cursor.description]
            while filas := cursor.fetchmany(tamano):
                yield [dict(zip(columnas, fila)) for fila in filas]
        finally:
            cursor.close()

    def codigos_adquisicion_repetidos(self):
        """Detecta códigos de adquisición repetidos después de quitar espacios externos."""
        # Access Trim no elimina todos los espacios que sí se quitan al guardar.
        vistos, repetidos = set(), set()
        with closing(self.conn.cursor()) as cursor:
            cursor.execute('SELECT NumAdqui FROM EJEMPLARES WHERE NumAdqui IS NOT NULL')
            for (valor,) in cursor:
                codigo = str(valor).strip().casefold()
                if not codigo:
                    continue
                if codigo in vistos:
                    repetidos.add(codigo)
                vistos.add(codigo)
        return repetidos

    def leer_ejemplares_por_ficha(self, ficha_nos: List[int]) -> Dict[int, List[Dict]]:
        """
        Lee los ejemplares de EJEMPLARES para una lista de Ficha_No.
        Devuelve un diccionario: {Ficha_No: [ejemplar_dict, ...]}
        """
        if not ficha_nos:
            return {}

        cursor = self.conn.cursor()
        placeholders = ",".join(["?"] * len(ficha_nos))
        sql = f"""
            SELECT Ficha_No, NumAdqui, FechaIngreso, Biblioteca,
                   Volumen, Ejemplar, Tomo, Accesible
            FROM EJEMPLARES
            WHERE Ficha_No IN ({placeholders})
        """
        try:
            cursor.execute(sql, ficha_nos)
            columnas = [desc[0] for desc in cursor.description]
            filas = cursor.fetchall()
        finally:
            cursor.close()

        resultado: Dict[int, List[Dict]] = {}
        for fila in filas:
            d = dict(zip(columnas, fila))
            resultado.setdefault(d["Ficha_No"], []).append(d)
        return resultado

    def leer_todos_ejemplares(self) -> List[Dict]:
        """Recupera todos los ejemplares para las consultas que necesitan el inventario completo."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT Ficha_No, NumAdqui, FechaIngreso, Biblioteca,
                   Volumen, Ejemplar, Tomo, Accesible
            FROM EJEMPLARES
        """)
        columnas = [desc[0] for desc in cursor.description]
        return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]

    def contar_fichas(self) -> int:
        """Cuenta las fichas bibliográficas del respaldo."""
        with closing(self.conn.cursor()) as cursor:
            cursor.execute("SELECT COUNT(*) FROM FICHAS")
            return cursor.fetchone()[0]

    def contar_ejemplares(self) -> int:
        """Cuenta los ejemplares del respaldo."""
        with closing(self.conn.cursor()) as cursor:
            cursor.execute("SELECT COUNT(*) FROM EJEMPLARES")
            return cursor.fetchone()[0]

    def obtener_bibliotecas(self) -> List[Dict]:
        """
        Intenta leer la tabla Bibliotecas para mapear códigos.
        Si no existe o falla, devuelve lista vacía.
        """
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT * FROM Bibliotecas")
            columnas = [desc[0] for desc in cursor.description]
            return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]
        except Exception:
            return []


def parsear_etiquetas_marc(texto: Optional[str]) -> List[Dict]:
    """
    Parsea el campo EtiquetasMARC de Access.
    Formato compacto de Prometeo: ¦020ISBN¦041SPA¦082Clasificación.
    Devuelve lista de diccionarios: {"tag": "020", "content": "..."}
    """
    if not texto:
        return []

    texto = texto.strip()
    if not texto.startswith("¦"):
        return []

    # Ì es el terminador del bloque, no parte del último campo bibliográfico.
    texto = texto.removesuffix('Ì')
    campos = []
    for parte in re.split(r'¦(?=\d{3})', texto[1:]):
        coincidencia = re.fullmatch(r'(\d{3})(.*)', parte, re.DOTALL)
        if coincidencia:
            tag, contenido = coincidencia.groups()
            campos.append({'tag': tag, 'content': contenido.replace('¦', ' ').strip()})
    return campos


def formatear_fecha_marc(dt: Optional[datetime]) -> str:
    """Convierte datetime de Access a formato MARC 005: YYYYMMDDHHMMSS.0"""
    if dt is None:
        return datetime.now().strftime("%Y%m%d%H%M%S.0")
    return dt.strftime("%Y%m%d%H%M%S.0")
