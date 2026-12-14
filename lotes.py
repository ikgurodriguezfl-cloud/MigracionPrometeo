"""Seguimiento local de ejecuciones; no modifica el esquema de Access o MySQL."""
from contextlib import closing
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
import copy
import json
import os
from pathlib import Path
from itertools import islice
import sqlite3
import tempfile
from threading import RLock
from typing import Optional
from uuid import uuid4
from avisos import AvisoUsuario, comprobar_propuestas_resueltas


ESTADOS = {
    'en_espera': 'En espera', 'en_proceso': 'En proceso',
    'concluido': 'Concluido', 'con_incidencias': 'Con incidencias',
    'detenido': 'Detenido',
}
ETAPAS = {
    'recepcion': 'Respaldo validado', 'conexion': 'Conexión al destino',
    'lectura': 'Lectura de fichas', 'conversion': 'Conversión y guardado MARC21',
    'revision': 'Revisión de incidencias', 'finalizado': 'Procesamiento finalizado',
}
ESTADOS_FICHA = ('Convertida', 'Omitida', 'Rechazada')


def _validar_resultado(fila):
    """Comprueba la estructura de un resultado por ficha."""
    if (not isinstance(fila, dict) or fila.get('estado') not in ESTADOS_FICHA
            or not isinstance(fila.get('referencia'), str)
            or not isinstance(fila.get('titulo'), str)
            or not isinstance(fila.get('motivos'), list)
            or not all(isinstance(motivo, str) for motivo in fila['motivos'])):
        raise ValueError('El detalle de una ficha no es válido.')


def ahora():
    """Devuelve la fecha local para los eventos del historial."""
    return datetime.now().astimezone().isoformat(timespec='seconds')


def ruta_historial():
    """Resuelve la ruta del historial para el perfil de Windows."""
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home())
    return base / 'PrometeoMigrator' / 'lotes.json'


def _nuevo_id_lote(lotes, coleccion_id=None):
    """Genera un identificador que no se repita en el historial."""
    if coleccion_id:
        # El destino puede recibir lotes desde instalaciones con historiales locales distintos.
        return f'LOTE-{datetime.now():%Y%m%d}-{uuid4().hex[:16].upper()}'
    prefijo = f'L-{datetime.now():%Y-%m-%d}-'
    consecutivos = [
        int(lote.id[len(prefijo):])
        for lote in lotes
        if lote.id.startswith(prefijo) and lote.id[len(prefijo):].isdigit()
    ]
    return f'{prefijo}{max(consecutivos, default=0) + 1:03d}'


@dataclass
class Lote:
    """Representa una ejecución de migración, su progreso y su evidencia."""

    id: str
    fuente: str
    total_recibidos: int
    total_objetivo: int
    destino: dict = field(default_factory=dict)
    version_mapeo: Optional[str] = None
    huella_mapeo: Optional[str] = None
    estado: str = 'en_espera'
    etapa: str = 'recepcion'
    correctos: int = 0
    omitidos: int = 0
    errores: int = 0
    ejemplares: int = 0
    creado_en: str = field(default_factory=ahora)
    actualizado_en: str = field(default_factory=ahora)
    fichas_correctas: list = field(default_factory=list)
    incidencias: list = field(default_factory=list)
    actividad: list = field(default_factory=list)
    lote_origen: Optional[str] = None
    # Los historiales de la interfaz institucional conservan detalle por ficha.
    resultados: Optional[list] = None
    usuario: Optional[str] = None
    omitir_existentes: bool = True
    iniciado_en: Optional[str] = None
    bloqueos_marc: Optional[int] = None  # Fichas convertidas con errores MARC en el momento de migrar.
    revision_confirmada_en: Optional[str] = None
    revision_confirmada_por: Optional[str] = None
    coleccion_id: Optional[str] = None
    numero_coleccion: Optional[str] = None
    huella_respaldo: Optional[str] = None

    @property
    def procesados(self):
        """Suma las fichas guardadas, omitidas y rechazadas."""
        return self.correctos + self.omitidos + self.errores

    @property
    def pendientes(self):
        """Calcula cuántas fichas faltan para completar el lote."""
        return self.total_objetivo - self.procesados

    @property
    def progreso(self):
        """Expresa el avance del lote como porcentaje."""
        return round(self.procesados * 100 / self.total_objetivo, 1) if self.total_objetivo else 0

    def validar(self, *, detalle=True):
        """Comprueba la consistencia entre el estado, los conteos y el detalle disponible."""
        if self.huella_respaldo is not None and (
                not isinstance(self.huella_respaldo, str) or len(self.huella_respaldo) != 64
                or any(c not in '0123456789abcdef' for c in self.huella_respaldo)):
            raise ValueError('La huella del respaldo no es válida.')
        if self.estado not in ESTADOS or self.etapa not in ETAPAS:
            raise ValueError('Estado o etapa del lote no reconocido.')
        for campo in ('total_recibidos', 'total_objetivo', 'correctos', 'omitidos', 'errores', 'ejemplares'):
            valor = getattr(self, campo)
            if type(valor) is not int or valor < 0:
                raise ValueError(f'{campo}: el conteo debe ser un entero no negativo.')
        if not self.procesados <= self.total_objetivo <= self.total_recibidos:
            raise ValueError('Los conteos del lote son inconsistentes.')
        if self.bloqueos_marc is not None and (
                type(self.bloqueos_marc) is not int or not 0 <= self.bloqueos_marc <= self.correctos):
            raise ValueError('Los bloqueos MARC deben corresponder a fichas convertidas.')
        if detalle and (not isinstance(self.fichas_correctas, list)
                or any(type(ficha) is not int or ficha < 0 for ficha in self.fichas_correctas)
                or len(set(self.fichas_correctas)) != len(self.fichas_correctas)
                or len(self.fichas_correctas) != self.correctos):
            raise ValueError('El listado de fichas correctas no coincide con su conteo.')
        if self.estado == 'en_espera' and (self.procesados or self.etapa != 'recepcion'):
            raise ValueError('Un lote en espera no puede tener procesamiento iniciado.')
        if self.estado == 'concluido' and (self.pendientes or self.errores or self.bloqueos_marc or self.incidencias or not self.total_objetivo or self.etapa != 'finalizado'):
            raise ValueError('El lote no puede concluir con pendientes, errores o sin registros.')
        if self.estado == 'con_incidencias' and not (self.errores or self.incidencias):
            raise ValueError('Falta describir la incidencia del lote.')
        if self.estado == 'detenido' and (not self.pendientes or self.etapa == 'finalizado'):
            raise ValueError('Un lote detenido debe conservar registros pendientes y la etapa interrumpida.')
        if not isinstance(self.destino, dict) or set(self.destino) - {'host', 'port', 'database'}:
            raise ValueError('El historial no admite credenciales de conexión.')
        if ((self.version_mapeo is None) != (self.huella_mapeo is None)
                or (self.version_mapeo is not None
                    and (not isinstance(self.version_mapeo, str) or not self.version_mapeo.strip()))
                or (self.huella_mapeo is not None
                    and (not isinstance(self.huella_mapeo, str)
                         or len(self.huella_mapeo) != 64
                         or any(caracter not in '0123456789abcdef'
                                for caracter in self.huella_mapeo)))):
            raise ValueError('La versión y huella del mapeo deben ser válidas y registrarse juntas.')
        if not isinstance(self.fuente, str) or not self.fuente or not isinstance(self.id, str) or not self.id:
            raise ValueError('El lote necesita identificador y fuente.')
        if self.lote_origen is not None and (
                not isinstance(self.lote_origen, str) or not self.lote_origen):
            raise ValueError('El lote de origen del reprocesamiento no es válido.')
        if self.usuario is not None and not isinstance(self.usuario, str):
            raise ValueError('El usuario del lote no es válido.')
        if type(self.omitir_existentes) is not bool:
            raise ValueError('La opción de omitir existentes debe ser booleana.')
        if self.resultados is not None:
            if not isinstance(self.resultados, list) or len(self.resultados) != self.procesados:
                raise ValueError('El detalle de fichas no coincide con el total procesado.')
            conteos = dict.fromkeys(ESTADOS_FICHA, 0)
            convertidas = []
            for fila in self.resultados:
                _validar_resultado(fila)
                conteos[fila['estado']] += 1
                if fila['estado'] == 'Convertida':
                    convertidas.append(fila.get('id'))
            if (list(conteos.values()) != [self.correctos, self.omitidos, self.errores]
                    or convertidas != self.fichas_correctas):
                raise ValueError('Los resultados por ficha no coinciden con sus conteos.')
        for campo in ('creado_en', 'actualizado_en'):
            if datetime.fromisoformat(getattr(self, campo)).tzinfo is None:
                raise ValueError('Las fechas del lote requieren zona horaria.')
        if self.iniciado_en is not None and datetime.fromisoformat(self.iniciado_en).tzinfo is None:
            raise ValueError('La fecha de ejecución requiere zona horaria.')
        if self.revision_confirmada_en is not None:
            if (not isinstance(self.revision_confirmada_en, str)
                    or datetime.fromisoformat(self.revision_confirmada_en).tzinfo is None):
                raise ValueError('La fecha de revisión requiere zona horaria.')
            if (not isinstance(self.revision_confirmada_por, str)
                    or not self.revision_confirmada_por.strip()):
                raise ValueError('La persona que confirmó la revisión no es válida.')
            if (self.estado not in ('concluido', 'con_incidencias')
                    or self.pendientes or not self.correctos):
                raise ValueError('Solo se puede confirmar la revisión de un lote terminado.')
        elif self.revision_confirmada_por is not None:
            raise ValueError('Falta la fecha de confirmación de la revisión.')
        for campo, claves in (('incidencias', {'referencia', 'mensaje'}), ('actividad', {'fecha', 'mensaje'})):
            elementos = getattr(self, campo)
            if (not isinstance(elementos, list) or len(elementos) > 100
                    or any(not isinstance(item, dict) or set(item) != claves
                           or any(not isinstance(valor, str) for valor in item.values()) for item in elementos)):
                raise ValueError(f'{campo}: formato no válido.')

    def evento(self, mensaje):
        """Añade un mensaje fechado a la bitácora del lote."""
        self.actualizado_en = ahora()
        self.actividad.append({'fecha': self.actualizado_en, 'mensaje': mensaje})
        self.actividad = self.actividad[-100:]

    def datos_historial(self):
        """Prepara los datos del lote para su versión del historial."""
        # Las versiones anteriores construyen Lote(**resumen) y rechazan claves nuevas.
        datos = asdict(self)
        del datos['bloqueos_marc']
        del datos['coleccion_id']
        del datos['numero_coleccion']
        del datos['huella_respaldo']
        return datos


def acciones_lote(lote, ocupado=False, fuente_validada=False, destino_coincide=False, demostracion=False,
                  lote_activo_id=None, detencion_solicitada=False):
    """Una sola política para botones y comprobaciones antes de ejecutar."""
    real = lote is not None and not demostracion
    activo = bool(real and ocupado and lote.id == lote_activo_id and lote.estado == 'en_proceso')
    return {
        'iniciar': bool(real and not ocupado and fuente_validada and lote.estado == 'en_espera'),
        'reprocesar': bool(
            real and not ocupado
            and lote.estado in ('concluido', 'con_incidencias', 'detenido')
            and bool(lote.pendientes or lote.errores or lote.bloqueos_marc)
        ),
        'resumen': bool(real and lote.revision_confirmada_en),
        'incidencias': bool(lote and (lote.errores or lote.incidencias)),
        'revision': bool(real and not ocupado and destino_coincide and lote.correctos),
        'confirmar_revision': bool(
            real and not ocupado and destino_coincide
            and lote.estado in ('concluido', 'con_incidencias')
            and not lote.pendientes and lote.correctos
            and not lote.revision_confirmada_en
        ),
        'exportar': bool(real and not ocupado and destino_coincide and lote.estado in ('concluido', 'con_incidencias')
                         and not lote.pendientes and lote.correctos
                         and lote.revision_confirmada_en
                         and not any(i['referencia'] == 'Ejecución' for i in lote.incidencias)),
        'detener': bool(activo and not detencion_solicitada),
        'detencion_solicitada': bool(activo and detencion_solicitada),
    }


class HistorialLotes:
    """Administra lotes, resultados y evidencias en el historial local."""

    def __init__(self, ruta=None):
        """Prepara las rutas del historial y carga los lotes registrados."""
        self.ruta = Path(ruta) if ruta is not None else ruta_historial()
        self.ruta_detalle = self.ruta.with_suffix('.sqlite3')
        self._lock = RLock()
        self._lotes = []
        self._incrementales = set()
        self.error_carga = None
        self.solo_lectura = False
        self._cargar()
        if not self.solo_lectura and self.ruta_detalle.exists():
            self._cargar_incrementales()

    def _conexion_detalle(self):
        """Abre o inicializa SQLite para los resultados y la evidencia de revisión."""
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        conexion = sqlite3.connect(self.ruta_detalle)
        try:
            with conexion:
                conexion.execute('CREATE TABLE IF NOT EXISTS lotes (id TEXT PRIMARY KEY, resumen TEXT NOT NULL)')
                conexion.execute('CREATE TABLE IF NOT EXISTS validacion_marc (lote TEXT PRIMARY KEY, bloqueos INTEGER NOT NULL)')
                conexion.execute('CREATE TABLE IF NOT EXISTS colecciones_lote (lote TEXT PRIMARY KEY, '
                                 'coleccion_id TEXT NOT NULL, numero TEXT NOT NULL)')
                conexion.execute('CREATE TABLE IF NOT EXISTS informes_revision (lote TEXT NOT NULL, fecha TEXT NOT NULL, '
                                 'documento TEXT NOT NULL, PRIMARY KEY(lote, fecha))')
                conexion.execute('CREATE TABLE IF NOT EXISTS constancias_revision (lote TEXT NOT NULL, '
                                 'fecha TEXT NOT NULL, pdf BLOB NOT NULL, vigente INTEGER NOT NULL, PRIMARY KEY(lote, fecha))')
                conexion.execute('CREATE TABLE IF NOT EXISTS respaldos (lote TEXT PRIMARY KEY, sha256 TEXT NOT NULL)')
                conexion.execute(
                    'CREATE TABLE IF NOT EXISTS resultados ('
                    'lote TEXT NOT NULL, posicion INTEGER NOT NULL, datos TEXT NOT NULL, '
                    'PRIMARY KEY (lote, posicion))'
                )
                conexion.execute(
                    "CREATE INDEX IF NOT EXISTS idx_convertidas_ficha "
                    "ON resultados(lote, json_extract(datos, '$.id')) "
                    "WHERE json_extract(datos, '$.estado')='Convertida'"
                )
                conexion.execute(
                    "CREATE INDEX IF NOT EXISTS idx_convertidas_posicion "
                    "ON resultados(lote, posicion) WHERE json_extract(datos, '$.estado')='Convertida'"
                )
            return conexion
        except Exception:
            conexion.close()
            raise

    def _cargar_incrementales(self):
        """Recupera los resúmenes SQLite y sus referencias auxiliares."""
        try:
            with closing(self._conexion_detalle()) as conexion:
                lotes = [Lote(**json.loads(resumen), bloqueos_marc=bloqueos, coleccion_id=clave, numero_coleccion=numero,
                              huella_respaldo=huella)
                         for resumen, bloqueos, clave, numero, huella in conexion.execute(
                    'SELECT l.resumen, v.bloqueos, c.coleccion_id, c.numero, r.sha256 FROM lotes l '
                    'LEFT JOIN validacion_marc v ON v.lote=l.id LEFT JOIN colecciones_lote c ON c.lote=l.id '
                    'LEFT JOIN respaldos r ON r.lote=l.id ORDER BY l.rowid'
                )]
            for lote in lotes:
                lote.validar(detalle=False)
                if lote.estado == 'en_proceso':
                    lote.estado = 'con_incidencias'
                    lote.incidencias = (lote.incidencias + [{
                        'referencia': 'Ejecución',
                        'mensaje': 'La aplicación se cerró antes de confirmar el resultado. Revisa los últimos conteos guardados.',
                    }])[-100:]
                    lote.evento('Se detectó una ejecución interrumpida; requiere revisión.')
                    self._guardar_incremental(lote)
            self._incrementales.update(lote.id for lote in lotes)
            self._lotes = [lote for lote in self._lotes if lote.id not in self._incrementales] + lotes
        except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
            self.error_carga = f'No se pudo cargar el detalle del historial: {exc}'
            self.solo_lectura = True

    def _guardar_incremental(self, lote, filas=(), informe=None):
        """Guarda avance, resultados y referencias con una transacción SQLite."""
        if self.solo_lectura:
            raise OSError('El historial está en modo de consulta.')
        lote.validar(detalle=False)
        inicio = lote.procesados - len(filas)
        try:
            with closing(self._conexion_detalle()) as conexion, conexion:
                if informe is not None:
                    conexion.execute('INSERT INTO informes_revision VALUES (?, ?, ?)',
                                     (lote.id, lote.revision_confirmada_en, informe))
                conexion.executemany(
                    'INSERT INTO resultados (lote, posicion, datos) VALUES (?, ?, ?)',
                    ((lote.id, pos, json.dumps(fila, ensure_ascii=False))
                     for pos, fila in enumerate(filas, inicio + 1)),
                )
                conexion.execute(
                    'INSERT INTO lotes (id, resumen) VALUES (?, ?) '
                    'ON CONFLICT(id) DO UPDATE SET resumen=excluded.resumen',
                    (lote.id, json.dumps(lote.datos_historial(), ensure_ascii=False)),
                )
                if lote.coleccion_id:
                    conexion.execute('INSERT INTO colecciones_lote VALUES (?, ?, ?) ON CONFLICT(lote) '
                                     'DO UPDATE SET numero=excluded.numero',
                                     (lote.id, lote.coleccion_id, lote.numero_coleccion))
                if lote.huella_respaldo:
                    conexion.execute('INSERT OR IGNORE INTO respaldos (lote,sha256) VALUES (?,?)',
                                     (lote.id, lote.huella_respaldo))
                if lote.bloqueos_marc is not None:
                    conexion.execute('INSERT INTO validacion_marc (lote,bloqueos) VALUES (?, ?) ON CONFLICT(lote) '
                                     'DO UPDATE SET bloqueos=excluded.bloqueos', (lote.id, lote.bloqueos_marc))
                else:
                    conexion.execute('DELETE FROM validacion_marc WHERE lote=?', (lote.id,))
        except sqlite3.Error as exc:
            raise OSError(f'No se pudo guardar el avance del lote: {exc}') from exc

    def _detalle(self, lote):
        """Recupera las filas que complementan el resumen de un lote."""
        if lote.id in self._incrementales:
            with closing(self._conexion_detalle()) as conexion:
                filas = [json.loads(fila[0]) for fila in conexion.execute(
                    'SELECT datos FROM resultados WHERE lote=? AND posicion<=? ORDER BY posicion',
                    (lote.id, lote.procesados),
                )]
            lote.resultados = filas
            lote.fichas_correctas = [f['id'] for f in filas if f['estado'] == 'Convertida']
            lote.validar()
        return lote

    def _cargar(self):
        """Carga el historial y detecta problemas que impiden escribirlo con seguridad."""
        if not self.ruta.exists():
            return
        try:
            documento = json.loads(self.ruta.read_text(encoding='utf-8'))
            if documento.get('version') != 1 or not isinstance(documento.get('lotes'), list):
                raise ValueError('Formato no reconocido.')
            bloqueos = documento.get('bloqueos_marc', {})
            colecciones = documento.get('colecciones_lote', {})
            lotes = [Lote(**dato, bloqueos_marc=bloqueos.get(dato['id']), **colecciones.get(dato['id'], {}))
                     for dato in documento['lotes']]
            if len({lote.id for lote in lotes}) != len(lotes):
                raise ValueError('Identificadores repetidos.')
            for lote in lotes:
                lote.validar()
            # Una ejecución de otro proceso no puede continuar por sí sola al reabrir.
            interrumpidos = False
            for lote in lotes:
                if lote.estado == 'en_proceso':
                    interrumpidos = True
                    lote.estado = 'con_incidencias'
                    lote.incidencias.append({'referencia': 'Ejecución', 'mensaje': 'La aplicación se cerró antes de confirmar el resultado. Revisa los últimos conteos guardados.'})
                    lote.incidencias = lote.incidencias[-100:]
                    lote.evento('Se detectó una ejecución interrumpida; requiere revisión.')
            self._lotes = lotes
            if interrumpidos:
                self._guardar(lotes)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self.error_carga = f'No se pudo cargar el historial de lotes: {exc}'
            self.solo_lectura = True

    def _guardar(self, lotes):
        """Publica el historial JSON mediante un archivo temporal."""
        if self.solo_lectura:
            raise OSError('El historial está en modo de consulta para conservar el archivo anterior.')
        lotes = [lote for lote in lotes if lote.id not in self._incrementales]
        for lote in lotes:
            lote.validar()
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.ruta.parent, delete=False) as archivo:
                temporal = archivo.name
                documento = {'version': 1, 'lotes': [lote.datos_historial() for lote in lotes]}
                bloqueos = {lote.id: lote.bloqueos_marc for lote in lotes if lote.bloqueos_marc is not None}
                if bloqueos:
                    documento['bloqueos_marc'] = bloqueos
                colecciones = {l.id: {'coleccion_id': l.coleccion_id, 'numero_coleccion': l.numero_coleccion}
                               for l in lotes if l.coleccion_id}
                if colecciones:
                    documento['colecciones_lote'] = colecciones
                json.dump(documento, archivo, ensure_ascii=False, indent=2)
            os.replace(temporal, self.ruta)
        finally:
            if temporal and os.path.exists(temporal):
                os.unlink(temporal)

    def listar(self, *, resumen=False):
        """Devuelve los lotes completos o solo sus resúmenes."""
        with self._lock:
            lotes = list(reversed(self._lotes))
        if resumen:
            return [self._resumen(lote) for lote in lotes]
        return [self._detalle(copy.deepcopy(lote)) for lote in lotes]

    @staticmethod
    def _resumen(lote):
        """Copia el lote sin incluir las listas de resultados por ficha."""
        return copy.deepcopy(replace(lote, fichas_correctas=[], resultados=None))

    def obtener(self, identificador, *, resumen=False):
        """Busca un lote por su identificador y carga el detalle cuando se solicita."""
        with self._lock:
            lote = next((lote for lote in self._lotes if lote.id == identificador), None)
        if lote is not None:
            return self._resumen(lote) if resumen else self._detalle(copy.deepcopy(lote))

    def confirmar_revision(self, identificador, usuario, revision):
        """Guarda la evidencia completa antes de publicar la confirmación en el historial."""
        comprobar_propuestas_resueltas(sum(c['estado'] == 'PENDIENTE' for c in revision['correcciones']))
        with self._lock:
            lote = self.obtener(identificador)
            if not lote or lote.estado not in ('concluido', 'con_incidencias') or lote.pendientes or not lote.correctos:
                raise AvisoUsuario('Solo puedes confirmar la revisión de un lote terminado.')
            fecha = datetime.now().astimezone().isoformat(timespec='microseconds')
            lote.revision_confirmada_en = fecha
            lote.revision_confirmada_por = usuario
            mensaje = f'Revisión confirmada por {usuario}.'
            lote.evento(mensaje)
            lote.validar()
            documento = json.dumps({'lote': asdict(lote), 'revision': revision}, ensure_ascii=False)
            if lote.id in self._incrementales:
                self._persistir(self._resumen(lote), informe=documento)
            else:
                # Los historiales JSON publican la referencia después de guardar su documento.
                with closing(self._conexion_detalle()) as db, db:
                    db.execute('INSERT INTO informes_revision VALUES (?, ?, ?)', (identificador, fecha, documento))
                self._persistir(lote)
            return lote, revision

    def invalidar_constancia(self, identificador):
        """Retira la vigencia de la constancia sin borrar las versiones emitidas."""
        # Conserva todas las versiones emitidas, incluso si otro proceso abrió este lote.
        with self._lock:
            with closing(self._conexion_detalle()) as db, db:
                db.execute('UPDATE constancias_revision SET vigente=0 WHERE lote=? AND vigente=1', (identificador,))
            self.actualizar(identificador, revision_confirmada_en=None, revision_confirmada_por=None,
                            evento='La revisión deberá confirmarse nuevamente por un cambio en las propuestas.')

    def constancia_disponible(self, lote):
        """Comprueba que exista el PDF de la confirmación actual."""
        if not lote or not lote.revision_confirmada_en or not self.ruta_detalle.exists():
            return False
        with closing(self._conexion_detalle()) as db:
            return bool(db.execute('SELECT 1 FROM constancias_revision WHERE lote=? AND fecha=? AND vigente=1',
                                   (lote.id, lote.revision_confirmada_en)).fetchone())

    def archivar_constancia(self, lote, pdf):
        """Archiva el PDF y deja vigente la versión de la revisión actual."""
        with self._lock, closing(self._conexion_detalle()) as db, db:
            db.execute('UPDATE constancias_revision SET vigente=0 WHERE lote=? AND fecha<>? AND vigente=1',
                       (lote.id, lote.revision_confirmada_en))
            db.execute('INSERT INTO constancias_revision (lote, fecha, pdf, vigente) VALUES (?,?,?,1) '
                       'ON CONFLICT(lote,fecha) DO NOTHING', (lote.id, lote.revision_confirmada_en, pdf))

    def leer_constancia(self, lote):
        """Devuelve los bytes de la constancia vigente."""
        if lote and lote.revision_confirmada_en and self.ruta_detalle.exists():
            with closing(self._conexion_detalle()) as db:
                fila = db.execute('SELECT pdf FROM constancias_revision WHERE lote=? AND fecha=? AND vigente=1',
                                  (lote.id, lote.revision_confirmada_en)).fetchone()
                if fila:
                    return fila[0]
        raise AvisoUsuario('La constancia de este lote aún no está disponible. Confirma la revisión para generarla.')

    def obtener_informe(self, identificador):
        """Recupera la evidencia guardada al confirmar la revisión."""
        lote = self.obtener(identificador)
        if lote.revision_confirmada_en and self.ruta_detalle.exists():
            with closing(self._conexion_detalle()) as db:
                fila = db.execute('SELECT documento FROM informes_revision WHERE lote=? AND fecha=?',
                                  (identificador, lote.revision_confirmada_en)).fetchone()
            if fila:
                datos = json.loads(fila[0])
                return Lote(**datos['lote']), datos['revision']
        return lote, None

    def preparar_exportacion(self, identificador):
        """Devuelve el resumen y un lector diferido para los lotes con detalle en SQLite."""
        with self._lock:
            if identificador not in self._incrementales:
                return self.obtener(identificador), None
            lote = self.obtener(identificador, resumen=True)
        return lote, self._filas_exportacion(lote)

    def _filas_exportacion(self, lote):
        """Lee los resultados en orden y comprueba la continuidad del historial."""
        conteos = dict.fromkeys(ESTADOS_FICHA, 0)
        ultima = 0
        with closing(self._conexion_detalle()) as conexion:
            # Liberar la lectura de SQLite antes de esperar los bloques de MySQL.
            while True:
                filas = conexion.execute(
                    'SELECT posicion, datos FROM resultados WHERE lote=? AND posicion>? '
                    'ORDER BY posicion LIMIT 500', (lote.id, ultima)).fetchall()
                if not filas:
                    break
                for posicion, datos in filas:
                    if posicion != ultima + 1 or posicion > lote.procesados:
                        raise ValueError('Las posiciones del historial no coinciden con el lote.')
                    ultima = posicion
                    fila = json.loads(datos)
                    _validar_resultado(fila)
                    conteos[fila['estado']] += 1
                    yield fila
        if list(conteos.values()) != [lote.correctos, lote.omitidos, lote.errores]:
            raise ValueError('Los resultados por ficha no coinciden con los conteos del lote.')

    def pagina_convertidas(self, identificador, inicio, cantidad):
        """Lee sólo las referencias de la página, también para el historial anterior."""
        with self._lock:
            lote = next((l for l in self._lotes if l.id == identificador), None)
            if not lote:
                return []
            if identificador not in self._incrementales:
                if lote.resultados is None:
                    return [{'id': ficha, 'motivos': []} for ficha in lote.fichas_correctas[inicio:inicio+cantidad]]
                return list(islice((f for f in lote.resultados if f['estado'] == 'Convertida'), inicio, inicio+cantidad))
        with closing(self._conexion_detalle()) as conexion:
            filas = conexion.execute(
                "SELECT datos FROM resultados WHERE lote=? AND json_extract(datos, '$.estado')='Convertida' "
                "ORDER BY posicion LIMIT ? OFFSET ?", (identificador, cantidad, inicio),
            )
            return [json.loads(f[0]) for f in filas]

    def posicion_convertida(self, identificador, ficha):
        """Índice dentro de las convertidas, en el mismo orden que pagina_convertidas."""
        with self._lock:
            lote = next((l for l in self._lotes if l.id == identificador), None)
            if lote is None:
                return None
            if identificador not in self._incrementales:
                return next((i for i, valor in enumerate(lote.fichas_correctas) if valor == ficha), None)
        with closing(self._conexion_detalle()) as conexion:
            fila = conexion.execute(
                "SELECT posicion FROM resultados WHERE lote=? AND json_extract(datos, '$.id')=? "
                "AND json_extract(datos, '$.estado')='Convertida' LIMIT 1", (identificador, ficha),
            ).fetchone()
            if fila:
                return conexion.execute(
                    "SELECT COUNT(*) FROM resultados WHERE lote=? AND posicion<? "
                    "AND json_extract(datos, '$.estado')='Convertida'", (identificador, fila[0]),
                ).fetchone()[0]

    def bloqueos_anteriores(self, identificador):
        """Recupera errores registrados por el validador 2.2 desde el detalle completo."""
        with self._lock:
            lote = next((l for l in self._lotes if l.id == identificador), None)
            if lote is None or lote.version_mapeo != '2.2':
                return None
            incremental = identificador in self._incrementales
        def contar(filas):
            cantidad = 0
            ejemplos = []
            for fila in filas:
                if fila['estado'] != 'Convertida':
                    continue
                for motivo in fila['motivos']:
                    _, _, detalle = motivo.partition(': ')
                    if detalle.startswith(('Error · ', 'Error de estructura. Borrador')):
                        cantidad += 1
                        if len(ejemplos) < 5:
                            ejemplos.append(f"Ficha {fila['id']} · {detalle}")
                        break
            return cantidad, ejemplos

        if not incremental:
            return contar(lote.resultados) if lote.resultados is not None else None
        with closing(self._conexion_detalle()) as conexion:
            filas = conexion.execute(
                "SELECT datos FROM resultados WHERE lote=? AND "
                "(instr(datos, ': Error · ') OR instr(datos, ': Error de estructura. Borrador')) "
                "ORDER BY posicion", (identificador,),
            )
            return contar(json.loads(dato) for dato, in filas)

    def _persistir(self, lote, *, incremental=False, filas=(), informe=None):
        """Dirige el guardado al almacenamiento correspondiente a la versión del lote."""
        lotes = self._lotes.copy()
        indice = next((i for i, anterior in enumerate(lotes) if anterior.id == lote.id), len(lotes))
        lotes[indice:indice + 1] = [lote]
        if incremental or lote.id in self._incrementales:
            self._guardar_incremental(lote, filas, informe)
            self._incrementales.add(lote.id)
        else:
            self._guardar(lotes)
        self._lotes = lotes

    def recibir(self, fuente, total, *, incremental=False, coleccion=None):
        """Crea un lote nuevo con su fuente, colección y objetivo de migración."""
        with self._lock:
            fuente = os.path.abspath(fuente)
            clave = coleccion['id'] if coleccion else None
            lote = next((item for item in reversed(self._lotes)
                         if item.fuente == fuente and item.coleccion_id == clave and item.estado == 'en_espera'), None)
            if lote is None:
                lote = Lote(_nuevo_id_lote(self._lotes, clave), fuente, total, total, coleccion_id=clave)
                lote.evento('Respaldo validado. Lote recibido y en espera de ejecución.')
            else:
                lote = copy.deepcopy(lote)
                lote.total_recibidos = lote.total_objetivo = total
                lote.evento('Se actualizó el conteo del respaldo validado.')
            lote.numero_coleccion = coleccion['numero'] if coleccion else None
            self._persistir(lote, incremental=incremental)
            return copy.deepcopy(lote)

    def recibir_reprocesamiento(self, identificador, total, *, incremental=False, coleccion=None):
        """Crea un lote vinculado a la ejecución que se reprocesa."""
        if type(total) is not int or total < 0:
            raise ValueError('El conteo del respaldo debe ser un entero no negativo.')
        with self._lock:
            origen = next(
                (item for item in self._lotes if item.id == identificador), None,
            )
            if origen is None:
                raise ValueError('No se encontró el lote que se desea reprocesar.')
            if origen.estado not in ('concluido', 'con_incidencias', 'detenido'):
                raise ValueError('Solo se pueden reprocesar lotes ya finalizados o detenidos.')
            if total != origen.total_recibidos:
                raise ValueError(
                    'El respaldo tiene un número de fichas distinto al lote original.'
                )
            if origen.coleccion_id and coleccion and origen.coleccion_id != coleccion['id']:
                raise ValueError('El reprocesamiento debe usar la colección del lote original.')
            if origen.total_objetivo > total:
                raise ValueError('El alcance del lote original no es válido para reprocesar.')

            nuevo = Lote(
                _nuevo_id_lote(self._lotes, coleccion['id'] if coleccion else origen.coleccion_id),
                origen.fuente, total, origen.total_objetivo,
                lote_origen=origen.id,
                coleccion_id=coleccion['id'] if coleccion else origen.coleccion_id,
                numero_coleccion=coleccion['numero'] if coleccion else origen.numero_coleccion,
            )
            nuevo.evento(
                f'Reprocesamiento del lote {origen.id}. Se conservarán los '
                'registros existentes y se completarán los faltantes.'
            )
            self._persistir(nuevo, incremental=incremental)
            return copy.deepcopy(nuevo)

    def actualizar(self, identificador, *, filas=None, **cambios):
        """Aplica cambios al lote y persiste los resultados nuevos."""
        permitidos = {'estado', 'etapa', 'total_objetivo', 'destino', 'version_mapeo', 'huella_respaldo',
                      'huella_mapeo', 'correctos', 'omitidos', 'errores', 'ejemplares',
                      'fichas_correctas', 'incidencias', 'resultados', 'usuario',
                      'omitir_existentes', 'iniciado_en', 'bloqueos_marc',
                      'revision_confirmada_en', 'revision_confirmada_por'}
        mensaje = cambios.pop('evento', None)
        if set(cambios) - permitidos:
            raise ValueError('Se intentó cambiar un campo no permitido del lote.')
        with self._lock:
            anterior = next((item for item in self._lotes if item.id == identificador), None)
            if anterior is None:
                raise ValueError('No se encontró el lote solicitado.')
            if 'huella_respaldo' in cambios and (anterior.huella_respaldo is not None
                    or anterior.estado != 'en_espera' or identificador not in self._incrementales):
                raise ValueError('La huella del respaldo solo se asigna al iniciar un lote incremental.')
            lote = copy.deepcopy(anterior)
            for campo, valor in cambios.items():
                setattr(lote, campo, copy.deepcopy(valor))
            if set(cambios).intersection({
                    'estado', 'etapa', 'total_objetivo', 'destino', 'version_mapeo',
                    'huella_mapeo', 'correctos', 'omitidos', 'errores', 'ejemplares',
                    'fichas_correctas', 'incidencias', 'resultados', 'iniciado_en',
                    'bloqueos_marc',
            }):
                lote.revision_confirmada_en = None
                lote.revision_confirmada_por = None
            if mensaje:
                lote.evento(mensaje)
            else:
                lote.actualizado_en = ahora()
            if identificador in self._incrementales or filas is not None:
                filas = filas or []
                for fila in filas:
                    _validar_resultado(fila)
                    id_ficha = fila.get('id')
                    if ((fila['estado'] != 'Rechazada' or id_ficha is not None)
                            and (type(id_ficha) is not int or id_ficha < 0)):
                        raise ValueError('El resultado requiere un identificador válido de Access.')
                conteos = [sum(f['estado'] == estado for f in filas) for estado in ESTADOS_FICHA]
                if (sum(conteos) != len(filas) or conteos != [
                    lote.correctos - anterior.correctos, lote.omitidos - anterior.omitidos,
                    lote.errores - anterior.errores,
                ] or (identificador not in self._incrementales and anterior.procesados)):
                    raise ValueError('Los resultados nuevos no coinciden con el avance del lote.')
                lote.resultados = None
                lote.fichas_correctas = []
                self._persistir(lote, incremental=True, filas=filas)
            else:
                self._persistir(lote)
            return copy.deepcopy(lote)


def lotes_de_ejemplo():
    """Escenarios aislados; nunca se guardan ni se ejecutan como migraciones."""
    resultado = []
    for indice, (estado, etapa, correctos, omitidos, errores) in enumerate((
        ('en_espera', 'recepcion', 0, 0, 0),
        ('en_proceso', 'conversion', 54, 6, 0),
        ('concluido', 'finalizado', 90, 10, 0),
        ('con_incidencias', 'revision', 80, 5, 10),
    ), start=1):
        lote = Lote(f'EJEMPLO-{indice:02}', f'Colección de ejemplo {indice}.mdb', 100, 100,
                    estado=estado, etapa=etapa, correctos=correctos, omitidos=omitidos, errores=errores,
                    fichas_correctas=list(range(1, correctos + 1)))
        if errores:
            lote.incidencias = [{'referencia': 'Ficha de ejemplo', 'mensaje': 'Falta información para convertir el registro. El detalle de este escenario es ilustrativo.'}]
        lote.evento('Escenario de demostración; no representa una migración real.')
        lote.validar()
        resultado.append(lote)
    return resultado
