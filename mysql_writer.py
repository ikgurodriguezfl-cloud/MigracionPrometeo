"""Escritura de registros MARC21 y ejemplares a MySQL."""
from hashlib import sha256
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from validacion_marc import ERROR, inspeccionar_copias
import pymysql
from typing import Dict, Optional
from avisos import AvisoUsuario
from permissions import requerir_permiso, motivo_bloqueo_correccion


class MySQLWriter:
    """Persiste y consulta el catálogo intermedio y su revisión en MySQL."""

    def __init__(self, config: Dict):
        """Prepara el acceso al destino para una colección y difiere la conexión."""
        self.config = config
        self.coleccion_id = config.get('coleccion_id') or ''
        self.framework = {}
        self._conn = None
        self._en_transaccion_ficha = False

    def connect(self):
        """Abre una conexión con modo estricto y comprueba el esquema por colección."""
        self._conn = pymysql.connect(
            host=self.config.get('host', 'localhost'),
            port=int(self.config.get('port', 3306)),
            user=self.config.get('user', 'root'),
            password=self.config.get('password', ''),
            database=self.config.get('database', 'prometeo_marc'),
            charset=self.config.get('charset', 'utf8mb4'),
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=False,
            # Evitar recortes silenciosos si el servidor tiene un modo permisivo.
            init_command="SET SESSION sql_mode = CONCAT_WS(',', NULLIF(@@SESSION.sql_mode, ''), 'STRICT_TRANS_TABLES')",
            connect_timeout=8,
            read_timeout=30,
            write_timeout=30,
        )
        try:
            self._actualizar_esquema_colecciones()
        except Exception:
            self.close()
            raise
        return self._conn

    def _actualizar_esquema_colecciones(self):
        """Actualiza catálogos previos. Cada ALTER conserva filas, claves primarias y relaciones."""
        consulta = ("SELECT TABLE_NAME AS tabla FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('registros_marc','ejemplares_marc',"
                    "'importaciones_koha','detalle_importacion_koha') "
                    "GROUP BY TABLE_NAME HAVING SUM(COLUMN_NAME='coleccion_id')=0")
        cambios = {
            'importaciones_koha': ', DROP INDEX uk_lote_importacion, ADD UNIQUE KEY uk_lote_importacion (coleccion_id,lote_id)',
            'detalle_importacion_koha': '',
            'registros_marc': ', DROP INDEX uk_id_ficha, ADD UNIQUE KEY uk_id_ficha (coleccion_id,id_ficha_acceso)',
            'ejemplares_marc': ', DROP INDEX uk_num_adqui, ADD UNIQUE KEY uk_num_adqui (coleccion_id,num_adqui)',
        }
        with self.conn.cursor() as cur:
            cur.execute(consulta)
            if not cur.fetchall():
                return
            cur.execute("SELECT GET_LOCK(CONCAT('nexomarc.',MD5(DATABASE())),30) AS adquirido")
            if cur.fetchone()['adquirido'] != 1:
                raise AvisoUsuario('Otro proceso está actualizando el catálogo. Vuelve a comprobar la conexión.')
            try:
                cur.execute(consulta)
                for fila in cur.fetchall():
                    tabla = fila['tabla']
                    cur.execute(f"ALTER TABLE {tabla} ADD coleccion_id CHAR(32) NOT NULL DEFAULT ''{cambios[tabla]}")
            finally:
                cur.execute("SELECT RELEASE_LOCK(CONCAT('nexomarc.',MD5(DATABASE())))")

    def close(self):
        """Libera la conexión al catálogo."""
        if self._conn:
            self._conn.close()
            self._conn = None

    @property
    def conn(self):
        """Devuelve la conexión activa o la abre bajo demanda."""
        if self._conn is None:
            self.connect()
        return self._conn

    def ensure_database(self):
        """Crea la base de datos si no existe."""
        db_name = self.config.get('database', 'prometeo_marc')
        identificador = db_name.replace('`', '``')
        tmp = pymysql.connect(
            host=self.config.get('host', 'localhost'),
            port=int(self.config.get('port', 3306)),
            user=self.config.get('user', 'root'),
            password=self.config.get('password', ''),
            charset=self.config.get('charset', 'utf8mb4'),
            autocommit=True,
            connect_timeout=8,
            read_timeout=30,
            write_timeout=30,
        )
        try:
            with tmp.cursor() as cur:
                cur.execute(f"CREATE DATABASE IF NOT EXISTS `{identificador}` "
                            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        finally:
            tmp.close()

    def test_connection(self) -> bool:
        """Comprueba si el destino acepta la conexión."""
        try:
            self.connect()
            self.close()
            return True
        except Exception:
            return False

    def crear_tablas(self):
        """Crea las tablas de catálogo, revisión y conciliación y verifica su estructura."""
        with self.conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS registros_marc (
                    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    coleccion_id CHAR(32) NOT NULL DEFAULT '',
                    id_ficha_acceso INT UNSIGNED NOT NULL COMMENT 'PK original en Access FICHAS',
                    id_control VARCHAR(50) COMMENT 'MARC 001',
                    marca_marcxml LONGTEXT NOT NULL COMMENT 'Registro MARC21 en MARCXML',
                    marca_iso2709 LONGBLOB COMMENT 'Registro MARC21 en ISO2709',
                    fecha_creacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    fecha_actualizacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    estado ENUM('NUEVO','VALIDADO','ERROR','DUPLICADO') DEFAULT 'NUEVO',
                    UNIQUE KEY uk_id_ficha (coleccion_id,id_ficha_acceso),
                    INDEX idx_id_control (id_control)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ejemplares_marc (
                    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    coleccion_id CHAR(32) NOT NULL DEFAULT '',
                    id_registro_marc INT UNSIGNED NOT NULL,
                    id_ficha_acceso INT UNSIGNED NOT NULL COMMENT 'FK a FICHAS en Access',
                    num_adqui VARCHAR(100) COMMENT 'Numero de adquisicion / codigo de barras',
                    biblioteca VARCHAR(50) COMMENT 'Codigo de biblioteca en Access',
                    branch_koha VARCHAR(50) COMMENT 'Codigo de sucursal en Koha',
                    volumen INT UNSIGNED,
                    ejemplar INT UNSIGNED,
                    tomo INT UNSIGNED,
                    accesible INT UNSIGNED,
                    fecha_ingreso DATE,
                    signatura VARCHAR(200) COMMENT 'Clasificacion / signatura',
                    FOREIGN KEY (id_registro_marc) REFERENCES registros_marc(id) ON DELETE CASCADE,
                    UNIQUE KEY uk_num_adqui (coleccion_id,num_adqui),
                    INDEX idx_id_ficha (id_ficha_acceso)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS log_migracion (
                    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    nivel ENUM('INFO','WARN','ERROR') DEFAULT 'INFO',
                    mensaje TEXT,
                    id_ficha INT UNSIGNED,
                    id_ejemplar VARCHAR(100)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS borradores_revision_marc (
                    id_registro INT UNSIGNED PRIMARY KEY,
                    campos_json LONGTEXT NOT NULL,
                    FOREIGN KEY (id_registro) REFERENCES registros_marc(id) ON DELETE CASCADE
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            # La tabla conserva propuesta y decisión sin sobrescribir el original.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS correcciones_marc (
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    lote_id VARCHAR(40) NOT NULL,
                    id_ficha_acceso INT UNSIGNED NOT NULL,
                    marca_marcxml_propuesta LONGTEXT NOT NULL,
                    marca_iso2709_propuesta LONGBLOB NOT NULL,
                    huella_original CHAR(64) NOT NULL,
                    propuesto_por VARCHAR(100) NOT NULL,
                    estado ENUM('PENDIENTE','APROBADA','RECHAZADA')
                        NOT NULL DEFAULT 'PENDIENTE',
                    decidido_por VARCHAR(100),
                    fecha_creacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    fecha_decision TIMESTAMP NULL,
                    INDEX idx_lote_estado (lote_id, estado),
                    INDEX idx_ficha_estado (id_ficha_acceso, estado)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            # El índice agiliza la consulta del historial por lote y ficha.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS observaciones_revision (
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    lote_id VARCHAR(40) NOT NULL,
                    id_ficha_acceso INT UNSIGNED NOT NULL,
                    usuario VARCHAR(100) NOT NULL,
                    observacion TEXT NOT NULL,
                    fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_lote_ficha_fecha (lote_id, id_ficha_acceso, fecha)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS importaciones_koha (
                    coleccion_id CHAR(32) NOT NULL DEFAULT '',
                    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    lote_id VARCHAR(40) NOT NULL,
                    fecha_importacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    usuario VARCHAR(100) NOT NULL,
                    total_enviados INT UNSIGNED NOT NULL,
                    total_aceptados INT UNSIGNED NOT NULL,
                    total_rechazados INT UNSIGNED NOT NULL,
                    estado_conciliacion ENUM('CONCILIADO','DISCREPANCIA') NOT NULL,
                    UNIQUE KEY uk_lote_importacion (coleccion_id,lote_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS detalle_importacion_koha (
                    coleccion_id CHAR(32) NOT NULL DEFAULT '',
                    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                    lote_id VARCHAR(40) NOT NULL,
                    id_ficha_acceso INT UNSIGNED NOT NULL,
                    id_control VARCHAR(50),
                    biblionumber_koha INT UNSIGNED NULL,
                    resultado ENUM('ACEPTADO','RECHAZADO') NOT NULL,
                    causa_rechazo TEXT NULL,
                    fecha_proceso TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_lote_res (lote_id, resultado),
                    INDEX idx_ficha_koha (id_ficha_acceso)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            self._verificar_tablas(cur)
        self.conn.commit()

    @staticmethod
    def _verificar_tablas(cur):
        """Las tablas preexistentes pueden carecer de transacciones o claves únicas."""
        tablas = ('registros_marc', 'ejemplares_marc', 'borradores_revision_marc',
                  'correcciones_marc', 'observaciones_revision', 'log_migracion',
                  'importaciones_koha', 'detalle_importacion_koha')
        cur.execute(
            'SELECT TABLE_NAME AS nombre, ENGINE AS motor FROM information_schema.TABLES '
            'WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN %s', (tablas,))
        motores = {fila['nombre'].lower(): fila['motor'] for fila in cur.fetchall()}
        invalidas = [tabla for tabla in tablas if motores.get(tabla) != 'InnoDB']
        if invalidas:
            raise ValueError('No se puede garantizar la reversión. Revisa las tablas InnoDB: '
                             + ', '.join(invalidas))
        claves = {'registros_marc': 'id_ficha_acceso', 'ejemplares_marc': 'num_adqui',
                  'importaciones_koha': 'lote_id'}
        cur.execute(
            'SELECT TABLE_NAME AS nombre, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS columna '
            'FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() '
            'AND TABLE_NAME IN %s AND NON_UNIQUE=0 GROUP BY TABLE_NAME, INDEX_NAME '
            'HAVING COUNT(*)=2 AND COUNT(SUB_PART)=0', (tuple(claves),))
        unicas = {(f['nombre'].lower(), (f['columna'] or '').lower()) for f in cur.fetchall()}
        for tabla, columna in claves.items():
            if (tabla, 'coleccion_id,' + columna) not in unicas:
                raise ValueError(f'Falta una clave única en {tabla}.{columna}. Revisa el esquema de destino.')

    def insertar_log(self, nivel: str, mensaje: str,
                     id_ficha: Optional[int] = None,
                     id_ejemplar: Optional[str] = None):
        """Registra un evento de migración con su referencia de ficha o ejemplar."""
        with self.conn.cursor() as cur:
            cur.execute(
                'INSERT INTO log_migracion (nivel, mensaje, id_ficha, id_ejemplar) VALUES (%s,%s,%s,%s)',
                (nivel, mensaje, id_ficha, id_ejemplar),
            )
        if not self._en_transaccion_ficha:
            self.conn.commit()

    def registrar_existe(self, id_ficha: int) -> bool:
        """Busca una ficha por su número de origen dentro de la colección."""
        with self.conn.cursor() as cur:
            cur.execute('SELECT id FROM registros_marc WHERE id_ficha_acceso = %s AND coleccion_id = %s', (id_ficha, self.coleccion_id))
            return cur.fetchone() is not None

    @contextmanager
    def transaccion_ficha(self):
        """Confirma la ficha junto con todos sus ejemplares."""
        if self._en_transaccion_ficha:
            raise RuntimeError('Ya hay una ficha en proceso.')
        conexion = self.conn
        self._en_transaccion_ficha = True
        try:
            try:
                yield
            except BaseException:
                try:
                    conexion.rollback()
                except Exception as error:
                    raise pymysql.err.InterfaceError(
                        'No se pudo confirmar la reversión. Verifica el destino antes de reintentar.'
                    ) from error
                raise
            try:
                conexion.commit()
            except Exception as error:
                # Si se perdió la respuesta, el servidor pudo haber aplicado el COMMIT.
                raise pymysql.err.InterfaceError(
                    'No se pudo confirmar el guardado. Verifica el destino antes de reintentar.'
                ) from error
        finally:
            self._en_transaccion_ficha = False

    def insertar_registro_marc(self, id_ficha: int, id_control: str,
                               marcxml: str, iso2709: bytes) -> int:
        """Guarda las representaciones MARCXML e ISO 2709 de una ficha nueva."""
        with self.conn.cursor() as cur:
            cur.execute(
                'INSERT INTO registros_marc '
                '(id_ficha_acceso, id_control, marca_marcxml, marca_iso2709, estado, coleccion_id) '
                'VALUES (%s, %s, %s, %s, %s, %s)',
                (id_ficha, id_control, marcxml, iso2709, 'NUEVO', self.coleccion_id),
            )
            if not self._en_transaccion_ficha:
                self.conn.commit()
            return cur.lastrowid

    def actualizar_registro_marc(self, id_ficha: int, id_control: str,
                                 marcxml: str, iso2709: bytes) -> int:
        """Actualiza el registro existente y protege las correcciones ya aprobadas."""
        with self.conn.cursor() as cur:
            cur.execute(
                'SELECT id, estado FROM registros_marc '
                'WHERE id_ficha_acceso = %s AND coleccion_id = %s FOR UPDATE',
                (id_ficha, self.coleccion_id),
            )
            registro = cur.fetchone()
            if registro is None:
                raise ValueError('No se encontró el registro MARC que se intentaba actualizar.')
            if registro['estado'] == 'VALIDADO':
                raise ValueError('La ficha ya tiene una corrección aprobada. Usa la revisión MARC para modificarla.')
            id_registro = registro['id']
            cur.execute(
                "UPDATE registros_marc SET id_control = %s, marca_marcxml = %s, "
                "marca_iso2709 = %s, estado = 'NUEVO' WHERE id = %s",
                (id_control, marcxml, iso2709, id_registro),
            )
            cur.execute(
                'DELETE FROM borradores_revision_marc WHERE id_registro = %s',
                (id_registro,),
            )
        if not self._en_transaccion_ficha:
            self.conn.commit()
        return id_registro

    def insertar_borrador(self, id_ficha, campos_json):
        """Conserva los campos recuperables de un registro que necesita revisión."""
        # La transacción exterior conserva juntos el borrador, la ficha y sus ejemplares.
        id_registro = self.insertar_registro_marc(id_ficha, str(id_ficha), '', None)
        with self.conn.cursor() as cur:
            cur.execute('INSERT INTO borradores_revision_marc (id_registro, campos_json) VALUES (%s,%s)',
                        (id_registro, campos_json))
            cur.execute("UPDATE registros_marc SET estado='ERROR' WHERE id=%s", (id_registro,))
        return id_registro

    def insertar_ejemplar(self, id_registro_marc: int, id_ficha: int,
                          ejemplar: Dict, branch_koha: Optional[str],
                          signatura: Optional[str] = None):
        """Vincula un ejemplar convertido con su ficha en MySQL."""
        with self.conn.cursor() as cur:
            cur.execute(
                'INSERT INTO ejemplares_marc '
                '(id_registro_marc, id_ficha_acceso, num_adqui, biblioteca, '
                'branch_koha, volumen, ejemplar, tomo, accesible, fecha_ingreso, signatura, coleccion_id) '
                'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                (
                    id_registro_marc,
                    id_ficha,
                    *self._valores_ejemplar(ejemplar, branch_koha, signatura), self.coleccion_id,
                ),
            )
        if not self._en_transaccion_ficha:
            self.conn.commit()

    @staticmethod
    def _valores_ejemplar(ejemplar, branch_koha, signatura):
        """Normaliza los datos de origen al orden de columnas usado en MySQL."""
        fecha = ejemplar.get('FechaIngreso')
        numero = ejemplar.get('NumAdqui')
        if numero is not None:
            numero = str(numero).strip() or None
        if isinstance(fecha, datetime):
            fecha = fecha.date()
        return (
            numero,
            str(ejemplar.get('Biblioteca', ''))
            if ejemplar.get('Biblioteca') is not None else '',
            branch_koha,
            int(ejemplar['Volumen']) if ejemplar.get('Volumen') is not None else None,
            int(ejemplar['Ejemplar']) if ejemplar.get('Ejemplar') is not None else None,
            int(ejemplar['Tomo']) if ejemplar.get('Tomo') is not None else None,
            int(ejemplar['Accesible']) if ejemplar.get('Accesible') is not None else None,
            fecha,
            signatura,
        )

    @staticmethod
    def _clave_ejemplar(valores):
        """Genera la referencia para comparar ejemplares al reprocesar."""
        if valores[0] is not None:
            return ('num_adqui', str(valores[0]).strip().casefold())
        return ('datos', *valores[1:])

    def completar_campos_952(self, id_ficha, origen, conversor, perfil):
        """Añade ejemplares al MARC vigente sin reemplazar correcciones bibliográficas."""
        if not self._en_transaccion_ficha:
            raise RuntimeError('Se requiere una transacción de ficha.')
        with self.conn.cursor() as cur:
            cur.execute(
                'SELECT marca_marcxml, marca_iso2709 FROM registros_marc '
                'WHERE id_ficha_acceso=%s AND coleccion_id=%s FOR UPDATE', (id_ficha, self.coleccion_id))
            fila = cur.fetchone()
        if not fila:
            raise ValueError('La ficha ya no existe en el destino.')
        actual, errores = inspeccionar_copias(fila['marca_marcxml'], fila['marca_iso2709'], perfil)
        if actual is None or any(i.campo in ('MARCXML', 'ISO2709', 'MARCXML/ISO2709') for i in errores):
            raise ValueError('Revisa el borrador o las copias MARC antes de agregar ejemplares.')

        def clave(campo):
            codigo = (campo.get('p') or '').strip().casefold()
            return ('p', codigo) if codigo else ('sin_codigo', str(campo))

        disponibles = Counter(clave(c) for c in actual.get_fields('952'))
        nuevos = []
        for campo in origen.get_fields('952'):
            k = clave(campo)
            if disponibles[k]:
                disponibles[k] -= 1
            else:
                nuevos.append(campo)
        if any(disponibles.values()):
            raise ValueError('Los ejemplares MARC difieren del respaldo. Revisa los campos 952 antes de combinar.')
        if not nuevos:
            return False, []
        for campo in nuevos:
            actual.add_ordered_field(campo)
        xml = conversor.record_a_marcxml(actual)
        iso = conversor.record_a_iso2709(actual)
        _, incidencias = inspeccionar_copias(xml, iso, perfil)
        with self.conn.cursor() as cur:
            # La ampliación del inventario no debe quitar la protección de un título aprobado.
            cur.execute("UPDATE registros_marc SET marca_marcxml=%s, marca_iso2709=%s, "
                        "estado=IF(estado='VALIDADO','VALIDADO','NUEVO') WHERE id_ficha_acceso=%s AND coleccion_id=%s",
                        (xml, iso, id_ficha, self.coleccion_id))
        return True, incidencias

    def insertar_ejemplares_faltantes(self, id_ficha, ejemplares,
                                      branch_mapping, signatura=None, *, verificar_origen=False):
        """Completa los ejemplares sin volver a insertar los ya registrados."""
        with self.conn.cursor() as cur:
            cur.execute(
                'SELECT id FROM registros_marc WHERE id_ficha_acceso = %s AND coleccion_id = %s FOR UPDATE',
                (id_ficha, self.coleccion_id),
            )
            registro = cur.fetchone()
            if registro is None:
                raise ValueError('No existe el registro MARC que contiene estos ejemplares.')
            id_registro = registro['id']
            cur.execute(
                'SELECT num_adqui, biblioteca, branch_koha, volumen, ejemplar, '
                'tomo, accesible, fecha_ingreso, signatura '
                'FROM ejemplares_marc WHERE id_ficha_acceso = %s AND coleccion_id = %s FOR UPDATE',
                (id_ficha, self.coleccion_id),
            )
            existentes = cur.fetchall()

        conteo = Counter(
            self._clave_ejemplar((
                item['num_adqui'], item['biblioteca'], item['branch_koha'],
                item['volumen'], item['ejemplar'], item['tomo'],
                item['accesible'], item['fecha_ingreso'], item['signatura'],
            ))
            for item in existentes
        )
        insertados = 0
        sucursales_sin_mapeo = []
        for ejemplar in ejemplares:
            biblioteca = ejemplar.get('Biblioteca')
            codigo = str(biblioteca).strip() if biblioteca is not None else ''
            branch_koha = branch_mapping.get(codigo) if codigo else None
            valores = self._valores_ejemplar(
                ejemplar, branch_koha, signatura,
            )
            clave = self._clave_ejemplar(valores)
            if conteo[clave]:
                conteo[clave] -= 1
                continue
            if not codigo or branch_koha is None:
                sucursales_sin_mapeo.append(codigo or '(vacío)')
            self.insertar_ejemplar(
                id_registro, id_ficha, ejemplar, branch_koha, signatura,
            )
            insertados += 1
        if verificar_origen and any(conteo.values()):
            raise ValueError('Hay ejemplares en MySQL ausentes del respaldo. Se conservó la ficha anterior.')
        return insertados, sucursales_sin_mapeo

    def registrar_observacion_revision(self, lote_id, id_ficha, usuario,
                                       observacion):
        """Guarda una nota de revisión para una ficha del lote."""
        if (not isinstance(lote_id, str) or not lote_id.strip()
                or len(lote_id) > 40 or type(id_ficha) is not int
                or id_ficha < 0 or not isinstance(usuario, str)
                or not usuario.strip() or len(usuario) > 100
                or not isinstance(observacion, str)
                or not observacion.strip() or len(observacion.strip()) > 5000):
            raise ValueError('La observación requiere lote, ficha, usuario y texto de hasta 5000 caracteres.')
        texto = observacion.strip()
        self.conn.begin()
        try:
            # La nota y su evento de auditoría se confirman juntos.
            with self.conn.cursor() as cur:
                cur.execute(
                    'INSERT INTO observaciones_revision '
                    '(lote_id, id_ficha_acceso, usuario, observacion) '
                    'VALUES (%s,%s,%s,%s)',
                    (lote_id, id_ficha, usuario.strip(), texto),
                )
                observacion_id = cur.lastrowid
                cur.execute(
                    'INSERT INTO log_migracion (nivel, mensaje, id_ficha) '
                    'VALUES (%s,%s,%s)',
                    (
                        'INFO',
                        f'Observación de revisión #{observacion_id} registrada por {usuario.strip()} en lote {lote_id}.',
                        id_ficha,
                    ),
                )
            self.conn.commit()
            return observacion_id
        except Exception:
            self.conn.rollback()
            raise

    def listar_observaciones_revision(self, lote_id, id_ficha):
        """Recupera las notas registradas para una ficha del lote."""
        if (not isinstance(lote_id, str) or not lote_id.strip()
                or len(lote_id) > 40 or type(id_ficha) is not int
                or id_ficha < 0):
            raise ValueError('El lote o la ficha de las observaciones no es válido.')
        with self.conn.cursor() as cur:
            cur.execute(
                'SELECT id, usuario, observacion, fecha '
                'FROM observaciones_revision WHERE lote_id = %s '
                'AND id_ficha_acceso = %s ORDER BY fecha, id',
                (lote_id, id_ficha),
            )
            return cur.fetchall()

    def auditoria_revision(self, lote_id):
        """Recupera las correcciones y observaciones que respaldan la revisión."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT id, id_ficha_acceso, estado, propuesto_por, fecha_creacion, decidido_por, "
                        "fecha_decision FROM correcciones_marc WHERE lote_id=%s ORDER BY id", (lote_id,))
            correcciones = cur.fetchall()
            cur.execute("SELECT id_ficha_acceso, usuario, observacion, fecha FROM observaciones_revision "
                        "WHERE lote_id=%s ORDER BY fecha,id", (lote_id,))
            observaciones = cur.fetchall()
        return correcciones, observaciones

    def obtener_estadisticas(self) -> Dict:
        """Consulta los conteos del catálogo intermedio para la colección."""
        with self.conn.cursor() as cur:
            cur.execute('SELECT COUNT(*) AS total FROM registros_marc WHERE coleccion_id=%s', (self.coleccion_id,))
            total_registros = cur.fetchone()['total']
            cur.execute('SELECT COUNT(*) AS total FROM ejemplares_marc WHERE coleccion_id=%s', (self.coleccion_id,))
            total_ejemplares = cur.fetchone()['total']
            cur.execute('SELECT estado, COUNT(*) AS cnt FROM registros_marc WHERE coleccion_id=%s GROUP BY estado', (self.coleccion_id,))
            por_estado = {row['estado']: row['cnt'] for row in cur.fetchall()}
        return {
            'total_registros': total_registros,
            'total_ejemplares': total_ejemplares,
            'por_estado': por_estado,
        }

    def obtener_copias(self, fichas):
        """Recupera las versiones XML y binarias de un grupo acotado de fichas."""
        if not fichas:
            return []
        if len(fichas) > 100 or any(type(f) is not int or f < 0 for f in fichas):
            raise ValueError('La lista de fichas para revisión no es válida.')
        marcadores = ','.join(['%s'] * len(fichas))
        with self.conn.cursor() as cur:
            cur.execute(
                'SELECT r.id_ficha_acceso, r.id_control, r.marca_marcxml, r.marca_iso2709, '
                'r.estado, r.fecha_creacion, r.fecha_actualizacion, '
                'EXISTS(SELECT 1 FROM registros_marc d WHERE d.id_control = r.id_control '
                'AND d.coleccion_id=r.coleccion_id AND d.id <> r.id) AS duplicado FROM registros_marc r '
                f'WHERE r.coleccion_id=%s AND r.id_ficha_acceso IN ({marcadores}) ORDER BY r.id_ficha_acceso',
                (self.coleccion_id, *fichas),
            )
            return cur.fetchall()

    def obtener_registros_revision(self, fichas):
        """Coteja las fichas solicitadas y adjunta sus ejemplares y datos de revisión."""
        if not fichas:
            return []
        registros = self.obtener_copias(fichas)
        marcadores = ','.join(['%s'] * len(fichas))
        with self.conn.cursor() as cur:
            # Evita mostrar una revisión parcial si faltan fichas en MySQL.
            if len(registros) != len(set(fichas)):
                raise ValueError(
                    'El destino no contiene todos los registros del grupo solicitado. '
                    'Revisa la base de datos antes de continuar.'
                )
            cur.execute(
                    'SELECT r.id_ficha_acceso, e.num_adqui, e.biblioteca, '
                    'e.branch_koha, e.volumen, e.ejemplar, e.tomo, e.accesible, '
                    'e.fecha_ingreso, e.signatura '
                    'FROM ejemplares_marc e '
                    'JOIN registros_marc r ON r.id = e.id_registro_marc '
                    f'WHERE r.coleccion_id=%s AND r.id_ficha_acceso IN ({marcadores}) '
                    'ORDER BY r.id_ficha_acceso, e.id',
                    (self.coleccion_id, *fichas),
                )
            ejemplares = cur.fetchall()
            for registro in registros:
                if registro.get('estado') == 'ERROR' and not registro.get('marca_marcxml') and not registro.get('marca_iso2709'):
                    cur.execute('SELECT b.campos_json FROM borradores_revision_marc b JOIN registros_marc r '
                                'ON r.id=b.id_registro WHERE r.id_ficha_acceso=%s AND r.coleccion_id=%s', (registro['id_ficha_acceso'], self.coleccion_id))
                    borrador = cur.fetchone()
                    if borrador:
                        registro['borrador_marc'] = borrador['campos_json']

        por_ficha = {ficha: [] for ficha in fichas}
        for ejemplar in ejemplares:
            por_ficha[ejemplar['id_ficha_acceso']].append(ejemplar)
        for registro in registros:
            registro['ejemplares'] = por_ficha[registro['id_ficha_acceso']]
            registro['huella_revision'] = self.huella_registro(
                registro['marca_marcxml'], registro['marca_iso2709'],
            )
        return registros

    @staticmethod
    def huella_registro(marcxml, iso2709):
        """Identifica la versión exacta de las dos representaciones MARC."""
        xml_bytes = marcxml if isinstance(marcxml, bytes) else str(marcxml or '').encode('utf-8')
        iso_bytes = bytes(iso2709) if iso2709 is not None else b''
        return sha256(xml_bytes + b'\0' + iso_bytes).hexdigest()

    @staticmethod
    def _validar_registro_propuesto(marcxml, iso2709, framework=None):
        """Comprueba ambas copias de la propuesta antes de permitir su aplicación."""
        record, incidencias = inspeccionar_copias(marcxml, iso2709, framework)
        errores = [i.texto() for i in incidencias if i.gravedad == ERROR]
        if errores:
            raise ValueError('\n'.join(errores))
        return record

    def proponer_correccion(self, lote_id, id_ficha, marcxml, iso2709,
                            huella_original, usuario, *, antes_de_confirmar=None):
        """Guarda una propuesta pendiente vinculada a la versión original de la ficha."""
        self._validar_registro_propuesto(marcxml, iso2709, self.framework)
        self.conn.begin()
        try:
            with self.conn.cursor() as cur:
                # Bloqueo y huella detectan cambios concurrentes al proponer.
                cur.execute(
                    'SELECT marca_marcxml, marca_iso2709 FROM registros_marc '
                    'WHERE id_ficha_acceso = %s AND coleccion_id = %s FOR UPDATE',
                    (id_ficha, self.coleccion_id),
                )
                actual = cur.fetchone()
                if actual is None:
                    raise AvisoUsuario('No se encontró la ficha que deseas corregir. Actualiza la lista e inténtalo de nuevo.')
                if self.huella_registro(
                    actual['marca_marcxml'], actual['marca_iso2709'],
                ) != huella_original:
                    raise AvisoUsuario(
                        'El registro cambió desde que se abrió para revisión. '
                        'Actualiza la vista y vuelve a proponer la corrección.'
                    )
                cur.execute(
                    "SELECT id FROM correcciones_marc WHERE lote_id = %s "
                    "AND id_ficha_acceso = %s AND estado = 'PENDIENTE' "
                    'FOR UPDATE',
                    (lote_id, id_ficha),
                )
                if cur.fetchone() is not None:
                    raise AvisoUsuario(
                        'Ya hay una corrección pendiente para esta ficha. '
                        'Espera a que se apruebe o rechace antes de enviar otra.'
                    )
                cur.execute(
                    'INSERT INTO correcciones_marc '
                    '(lote_id, id_ficha_acceso, marca_marcxml_propuesta, '
                    'marca_iso2709_propuesta, huella_original, propuesto_por) '
                    'VALUES (%s,%s,%s,%s,%s,%s)',
                    (lote_id, id_ficha, marcxml, iso2709, huella_original, usuario),
                )
                propuesta_id = cur.lastrowid
                cur.execute(
                    'INSERT INTO log_migracion (nivel, mensaje, id_ficha) '
                    'VALUES (%s,%s,%s)',
                    ('INFO', f'Corrección MARC #{propuesta_id} propuesta por {usuario}; pendiente de aprobación.', id_ficha),
                )
            if antes_de_confirmar:
                antes_de_confirmar()
            self.conn.commit()
            return propuesta_id
        except Exception:
            self.conn.rollback()
            raise

    def contar_propuestas_pendientes(self, lote_id):
        """Cuenta las decisiones aún pendientes en el lote."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS pendientes FROM correcciones_marc "
                        "WHERE lote_id=%s AND estado='PENDIENTE'", (lote_id,))
            return cur.fetchone()['pendientes']

    def iniciar_confirmacion(self, lote_id):
        """Mantiene bloqueado el intervalo del lote hasta archivar la revisión."""
        self.conn.rollback()
        with self.conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            self.conn.begin()
            cur.execute("SELECT id FROM correcciones_marc WHERE lote_id=%s "
                        "AND estado='PENDIENTE' FOR UPDATE", (lote_id,))
            return len(cur.fetchall())

    def listar_correcciones_pendientes(self, lote_id):
        """Recupera las propuestas que todavía requieren una decisión."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT c.id, c.lote_id, c.id_ficha_acceso, "
                "c.marca_marcxml_propuesta, c.marca_iso2709_propuesta, "
                "c.huella_original, c.propuesto_por, c.fecha_creacion, "
                "r.marca_marcxml AS marca_marcxml_actual, "
                "r.marca_iso2709 AS marca_iso2709_actual "
                "FROM correcciones_marc c JOIN registros_marc r "
                "ON r.id_ficha_acceso = c.id_ficha_acceso AND r.coleccion_id=%s "
                "WHERE c.lote_id = %s AND c.estado = 'PENDIENTE' "
                "ORDER BY c.fecha_creacion, c.id",
                (self.coleccion_id, lote_id),
            )
            return cur.fetchall()

    def resolver_correccion(self, propuesta_id, lote_id, usuario,
                            aprobar, *, perfil_actual=None, antes_de_aplicar=None):
        """Aprueba o rechaza una propuesta y protege la ficha frente a cambios simultáneos."""
        # El perfil viene de la sesión, nunca del autor o del contenido de la propuesta.
        requerir_permiso(perfil_actual, 'aprobar_correccion' if aprobar else 'rechazar_correccion')
        estado_final = 'APROBADA' if aprobar else 'RECHAZADA'
        self.conn.begin()
        try:
            with self.conn.cursor() as cur:
                cur.execute(
                    "SELECT id, id_ficha_acceso, marca_marcxml_propuesta, "
                    "marca_iso2709_propuesta, huella_original, propuesto_por "
                    "FROM correcciones_marc WHERE id = %s AND lote_id = %s "
                    "AND estado = 'PENDIENTE' FOR UPDATE",
                    (propuesta_id, lote_id),
                )
                propuesta = cur.fetchone()
                if propuesta is None:
                    raise AvisoUsuario(
                        'Esta corrección ya no está pendiente en este lote. Actualiza la lista de propuestas.'
                    )
                motivo = motivo_bloqueo_correccion(
                    perfil_actual, usuario, propuesta['propuesto_por'], aprobar,
                )
                if motivo:
                    raise AvisoUsuario(motivo)
                if aprobar:
                    # Antes de aplicar, se valida el formato y que el original siga intacto.
                    registro_propuesto = self._validar_registro_propuesto(
                        propuesta['marca_marcxml_propuesta'],
                        bytes(propuesta['marca_iso2709_propuesta']), self.framework,
                    )
                    cur.execute(
                        'SELECT marca_marcxml, marca_iso2709 FROM registros_marc '
                        'WHERE id_ficha_acceso = %s AND coleccion_id = %s FOR UPDATE',
                        (propuesta['id_ficha_acceso'], self.coleccion_id),
                    )
                    actual = cur.fetchone()
                    if actual is None or self.huella_registro(
                        actual['marca_marcxml'], actual['marca_iso2709'],
                    ) != propuesta['huella_original']:
                        raise AvisoUsuario(
                            'La ficha cambió después de enviar la propuesta. '
                            'Revisa la versión actual antes de proponer otra corrección.'
                        )
                    id_control = registro_propuesto['001'].data
                    cur.execute(
                        "UPDATE registros_marc SET marca_marcxml = %s, "
                        "marca_iso2709 = %s, id_control = %s, estado = 'VALIDADO' "
                        'WHERE id_ficha_acceso = %s AND coleccion_id = %s',
                        (
                            propuesta['marca_marcxml_propuesta'],
                            propuesta['marca_iso2709_propuesta'],
                            id_control, propuesta['id_ficha_acceso'], self.coleccion_id,
                        ),
                    )
                cur.execute(
                    'UPDATE correcciones_marc SET estado = %s, decidido_por = %s, '
                    'fecha_decision = CURRENT_TIMESTAMP WHERE id = %s',
                    (estado_final, usuario, propuesta_id),
                )
                cur.execute(
                    'INSERT INTO log_migracion (nivel, mensaje, id_ficha) '
                    'VALUES (%s,%s,%s)',
                    (
                        'INFO',
                        f'Corrección MARC #{propuesta_id} {estado_final.lower()} por {usuario}.',
                        propuesta['id_ficha_acceso'],
                    ),
                )

            if antes_de_aplicar:
                antes_de_aplicar()
            self.conn.commit()
            return estado_final
        except Exception:
            self.conn.rollback()
            raise

        # --- 2. AGREGAR AL FINAL DE LA CLASE MySQLWriter EN mysql_writer.py ---

    def registrar_resultado_importacion_koha(
        self, lote_id: str, usuario: str, resultados_registros: list,
        conteo_koha_aceptados: int, conteo_koha_rechazados: int,
        fichas_enviadas_lote: Optional[list] = None,
    ) -> dict:
        """
        Concilia los resultados reales de Koha contra los registros aprobados en MySQL
        y el historial del lote.
        """
        if not resultados_registros:
            raise ValueError("El archivo de respuesta de Koha no contiene registros para conciliar.")

        if not fichas_enviadas_lote:
            raise ValueError('Se necesitan los identificadores realmente enviados a Koha.')
        total_enviados = len(fichas_enviadas_lote)
        ids_koha = [r.get('id_ficha_acceso') for r in resultados_registros]
        for valores in (fichas_enviadas_lote, ids_koha):
            if any(type(i) is not int or not 0 <= i <= 4294967295 for i in valores):
                raise ValueError('Identificador de ficha no válido.')
            if len(set(valores)) != len(valores):
                raise ValueError('Hay identificadores de ficha repetidos en la conciliación.')
        if set(ids_koha).difference(fichas_enviadas_lote):
            raise ValueError('La respuesta contiene fichas que no se enviaron en este lote.')
        if any(r.get('resultado') not in ('ACEPTADO', 'RECHAZADO') for r in resultados_registros):
            raise ValueError('Resultado de Koha desconocido.')
        if any(type(n) is not int or n < 0 for n in (conteo_koha_aceptados, conteo_koha_rechazados)):
            raise ValueError('Los conteos de Koha deben ser enteros no negativos.')
        aceptados_lista = sum(1 for r in resultados_registros if r['resultado'] == 'ACEPTADO')
        rechazados_lista = sum(1 for r in resultados_registros if r['resultado'] == 'RECHAZADO')

        # Verificar que cada ficha reportada por Koha exista en registros_marc
        existentes_mysql = set()
        with self.conn.cursor() as cur:
            for inicio in range(0, len(ids_koha), 500):
                bloque = ids_koha[inicio:inicio + 500]
                marcadores = ','.join(['%s'] * len(bloque))
                cur.execute(
                    f"SELECT id_ficha_acceso FROM registros_marc WHERE coleccion_id=%s AND id_ficha_acceso IN ({marcadores})",
                    (self.coleccion_id, *bloque),
                )
                existentes_mysql.update(row['id_ficha_acceso'] for row in cur.fetchall())

        huerfanos = [fid for fid in ids_koha if fid not in existentes_mysql]
        if huerfanos:
            muestra = ', '.join(str(x) for x in huerfanos[:5])
            raise ValueError(
                f"La respuesta de Koha contiene {len(huerfanos)} registro(s) que no existen "
                f"en MySQL (ej. fichas: {muestra}). Verifica que corresponda a este lote."
            )

        conciliado = (
            total_enviados == (conteo_koha_aceptados + conteo_koha_rechazados)
            and len(resultados_registros) == total_enviados
            and aceptados_lista == conteo_koha_aceptados
            and rechazados_lista == conteo_koha_rechazados
        )
        estado_conciliacion = 'CONCILIADO' if conciliado else 'DISCREPANCIA'

        self.conn.begin()
        try:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO importaciones_koha
                    (coleccion_id, lote_id, usuario, total_enviados, total_aceptados, total_rechazados, estado_conciliacion)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        usuario = VALUES(usuario),
                        total_enviados = VALUES(total_enviados),
                        total_aceptados = VALUES(total_aceptados),
                        total_rechazados = VALUES(total_rechazados),
                        estado_conciliacion = VALUES(estado_conciliacion),
                        fecha_importacion = CURRENT_TIMESTAMP
                    """,
                    (self.coleccion_id, lote_id, usuario, total_enviados, conteo_koha_aceptados,
                     conteo_koha_rechazados, estado_conciliacion)
                )
                cur.execute("DELETE FROM detalle_importacion_koha WHERE lote_id = %s AND coleccion_id=%s", (lote_id, self.coleccion_id))

                for reg in resultados_registros:
                    cur.execute(
                        """
                        INSERT INTO detalle_importacion_koha
                        (coleccion_id, lote_id, id_ficha_acceso, id_control, biblionumber_koha, resultado, causa_rechazo)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            self.coleccion_id, lote_id,
                            reg['id_ficha_acceso'],
                            reg.get('id_control', ''),
                            reg.get('biblionumber_koha'),
                            reg['resultado'],
                            reg.get('causa_rechazo'),
                        )
                    )
                    # El resultado pertenece al envío. El MARC vigente pudo cambiar desde entonces.

                cur.execute(
                    "INSERT INTO log_migracion (nivel, mensaje) VALUES (%s, %s)",
                    (
                        'INFO' if conciliado else 'WARN',
                        f"Importación Koha lote {lote_id}: enviados={total_enviados}, "
                        f"aceptados={conteo_koha_aceptados}, rechazados={conteo_koha_rechazados} ({estado_conciliacion})."
                    )
                )
            self.conn.commit()
            return {
                'lote_id': lote_id,
                'enviados': total_enviados,
                'aceptados': conteo_koha_aceptados,
                'rechazados': conteo_koha_rechazados,
                'estado_conciliacion': estado_conciliacion,
            }
        except Exception:
            self.conn.rollback()
            raise

    def obtener_resumen_koha(self, lote_id: str) -> Optional[dict]:
        """Devuelve los totales de importación del lote para la colección."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT * FROM importaciones_koha WHERE lote_id = %s AND coleccion_id=%s", (lote_id, self.coleccion_id))
            return cur.fetchone()

    def listar_detalle_koha(self, lote_id: str, filtro_estado: str = 'TODOS', busqueda: str = '') -> list:
        """Consulta los resultados por ficha con filtros de estado y búsqueda."""
        sql = """
            SELECT d.id_ficha_acceso, d.id_control, d.biblionumber_koha,
                   d.resultado, d.causa_rechazo, r.estado AS estado_marc
            FROM detalle_importacion_koha d
            LEFT JOIN registros_marc r ON r.id_ficha_acceso = d.id_ficha_acceso AND r.coleccion_id=d.coleccion_id
            WHERE d.coleccion_id=%s AND d.lote_id = %s
        """
        params = [self.coleccion_id, lote_id]
        if filtro_estado in ('ACEPTADO', 'RECHAZADO'):
            sql += " AND d.resultado = %s"
            params.append(filtro_estado)
        if busqueda.strip():
            sql += " AND (CAST(d.id_ficha_acceso AS CHAR) LIKE %s OR d.id_control LIKE %s OR d.causa_rechazo LIKE %s)"
            patron = f"%{busqueda.strip()}%"
            params.extend([patron, patron, patron])
        sql += " ORDER BY d.resultado DESC, d.id_ficha_acceso ASC"

        with self.conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            return cur.fetchall()
        
    def listar_lotes_koha(self) -> list:
        """Devuelve los IDs de lote registrados en importaciones_koha ordenados del más reciente al más antiguo."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT lote_id FROM importaciones_koha WHERE coleccion_id=%s ORDER BY fecha_importacion DESC, id DESC",
                (self.coleccion_id,),
            )
            return [row['lote_id'] for row in cur.fetchall()]
