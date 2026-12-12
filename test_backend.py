import json
import os
from pathlib import Path
import tempfile
import unittest
from pymysql.err import InterfaceError, OperationalError
from unittest.mock import MagicMock, patch

from configuracion import guardar_configuracion, leer_configuracion
from access_reader import AccessReader, huella_respaldo
from lotes import HistorialLotes
from koha_importer import KohaResponseParser
from mysql_writer import MySQLWriter
from marc_converter import MarcConverter
from validacion_marc import inspeccionar_copias


class BackendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = Path(tmp.name) / 'datos.json'
        self.writer = MySQLWriter({})
        self.writer._conn = MagicMock()
        self.cursor = self.writer.conn.cursor.return_value.__enter__.return_value

    def test_configuracion_no_persiste_claves(self):
        datos = {'mysql': {'password': 'anterior', 'port': 3307}}
        self.ruta.write_text(json.dumps(datos))
        with patch.dict(os.environ, PROMETEO_MYSQL_PASSWORD='sesion'):
            self.assertEqual(leer_configuracion(self.ruta)['mysql']['password'], 'sesion')
        guardar_configuracion(self.ruta, datos)
        self.assertEqual(json.loads(self.ruta.read_text()), {'mysql': {'port': 3307}})
        self.assertEqual(datos['mysql']['password'], 'anterior')

    def test_duplicados_se_normalizan_como_en_destino(self):
        lector = AccessReader('prueba.mdb')
        lector._conn = MagicMock()
        cursor = lector.conn.cursor.return_value
        cursor.__iter__.return_value = [(' 22679',), ('22679',), ('A01\t',), ('a01',),
                                        ('',), (' ',), ('0004',), ('4',), (0,), ('0',)]
        self.assertEqual(lector.codigos_adquisicion_repetidos(), {'22679', 'a01', '0'})
        cursor.close.assert_called_once()

    def test_fallo_commit_interrumpe_sin_reintento(self):
        conexion = self.writer.conn
        conexion.commit.side_effect = OperationalError(2013, 'Conexión perdida')
        with self.assertRaisesRegex(InterfaceError, 'guardado'), self.writer.transaccion_ficha():
            self.writer.insertar_log('INFO', 'prueba')
            conexion.commit.assert_not_called()
        conexion.commit.assert_called_once()
        self.assertFalse(self.writer._en_transaccion_ficha)

    def test_fallo_rollback_interrumpe_en_lugar_de_continuar(self):
        conexion = self.writer.conn
        conexion.rollback.side_effect = OperationalError(2006, 'Sin conexión')
        with self.assertRaisesRegex(InterfaceError, 'reversión'), self.writer.transaccion_ficha():
            raise ValueError('Ejemplar inválido')
        conexion.commit.assert_not_called()
        conexion.rollback.assert_called_once()

    def test_esquema_antiguo_sin_transacciones_o_claves(self):
        tablas = ['registros_marc', 'ejemplares_marc', 'borradores_revision_marc',
                  'correcciones_marc', 'observaciones_revision', 'log_migracion',
                  'importaciones_koha', 'detalle_importacion_koha']
        motores = [dict(nombre=t, motor='InnoDB') for t in tablas]
        self.cursor.fetchall.side_effect = [motores, []]
        with self.assertRaisesRegex(ValueError, 'clave única'):
            self.writer._verificar_tablas(self.cursor)
        motores[1]['motor'] = 'MyISAM'
        self.cursor.fetchall.side_effect = [motores]
        with self.assertRaisesRegex(ValueError, 'ejemplares_marc'):
            self.writer._verificar_tablas(self.cursor)

    def test_fallo_al_reemplazar_preserva_archivo_y_limpia_temporal(self):
        self.ruta.write_text('{}')
        with patch('configuracion.os.replace', side_effect=OSError), self.assertRaises(OSError):
            guardar_configuracion(self.ruta, {'mysql': {}})
        self.assertEqual(list(self.ruta.parent.iterdir()), [self.ruta])
        self.assertEqual(self.ruta.read_text(), '{}')

    def test_puerto_invalido_no_sobrescribe(self):
        for puerto in ('abc', 0, -1, 65536):
            with self.assertRaises(ValueError):
                guardar_configuracion(self.ruta, {'mysql': {'port': puerto}})
        self.assertFalse(self.ruta.exists())

    def test_koha_rechaza_identificadores_ambiguos_o_estado_ausente(self):
        for fila in ({'001': '7-8', 'status': 'OK'}, {'001': 7}, {'status': 'ERROR'},
                     {'001': -7, 'status': 'OK'}, {'001': 7, 'status': 'pendiente'}):
            self.ruta.write_text(json.dumps([fila]))
            with self.assertRaises(ValueError):
                KohaResponseParser.parsear_archivo(self.ruta)

    def test_koha_csv_y_json_coinciden(self):
        csv = self.ruta.with_suffix('.csv')
        csv.write_text('001,status\n0,1\n2,REJECTED\n', encoding='utf-8-sig')
        self.ruta.write_text('[{"001":0,"status":1},{"001":2,"status":"REJECTED"}]', encoding='utf-8-sig')
        for archivo in (csv, self.ruta):
            filas, ok, mal = KohaResponseParser.parsear_archivo(archivo)
            self.assertEqual((ok, mal), (1, 1))
            self.assertEqual([f['id_ficha_acceso'] for f in filas], [0, 2])

    def test_koha_rechaza_duplicados_y_fichas_ajenas_antes_de_escribir(self):
        for ids in ([1, 1], [1, 3]):
            filas = [dict(id_ficha_acceso=i, resultado='ACEPTADO') for i in ids]
            with self.assertRaises(ValueError):
                self.writer.registrar_resultado_importacion_koha('lote', 'usuario', filas, 2, 0, [1, 2])
        self.cursor.execute.assert_not_called()

    def test_reproceso_conserva_titulo_y_sincroniza_ambas_copias(self):
        conversor = MarcConverter()
        items = [dict(NumAdqui=c, Biblioteca='1') for c in ('A', 'B')]
        def crear(titulo, cantidad):
            return conversor.ficha_a_record(dict(Ficha_No=7, Titulo=titulo), items[:cantidad], {'1': 'CEN'})
        previo = crear('Corrección', 1)
        self.cursor.fetchone.return_value = dict(marca_marcxml=conversor.record_a_marcxml(previo),
                                                  marca_iso2709=previo.as_marc())
        with self.writer.transaccion_ficha():
            cambio, _ = self.writer.completar_campos_952(7, crear('Original', 2), conversor, {})
        self.assertTrue(cambio)
        xml, iso, ficha, coleccion = self.cursor.execute.call_args.args[1]
        self.assertEqual(coleccion, self.writer.coleccion_id)
        record, errores = inspeccionar_copias(xml, iso)
        self.assertFalse(any(i.campo in ('MARCXML', 'ISO2709', 'MARCXML/ISO2709') for i in errores))
        self.assertEqual(record['245']['a'], previo['245']['a'])
        self.assertEqual([c['p'] for c in record.get_fields('952')], ['A', 'B'])
        self.assertEqual(ficha, 7)
        self.writer.conn.commit.assert_called_once()

    def test_destino_con_ejemplares_ausentes_revierte_transaccion(self):
        self.cursor.fetchone.return_value = {'id': 1}
        self.cursor.fetchall.return_value = [dict(num_adqui='X', biblioteca='1', branch_koha='CEN',
            volumen=None, ejemplar=None, tomo=None, accesible=None, fecha_ingreso=None, signatura=None)]
        with self.assertRaises(ValueError), self.writer.transaccion_ficha():
            self.writer.insertar_ejemplares_faltantes(1, [], {}, verificar_origen=True)
        self.writer.conn.rollback.assert_called_once()
        self.writer.conn.commit.assert_not_called()

    def test_no_sobrescribe_correccion_aprobada(self):
        self.cursor.fetchone.return_value = {'id': 7, 'estado': 'VALIDADO'}
        with self.assertRaisesRegex(ValueError, 'aprobada'), self.writer.transaccion_ficha():
            self.writer.actualizar_registro_marc(7, '7', '<record/>', b'iso')
        self.cursor.execute.assert_called_once()
        self.writer.conn.rollback.assert_called_once()

    def test_relaciones_invalidas_detienen_lectura(self):
        lector = AccessReader('ficticio.mdb')
        lector._conn = MagicMock()
        cursor = lector.conn.cursor.return_value
        for respuestas in ([(7,)], [None, (19,)]):
            cursor.fetchone.side_effect = respuestas
            with self.assertRaises(ValueError):
                lector.validar_relaciones()
        self.assertEqual(cursor.close.call_count, 2)

    def test_huella_persiste_y_distingue_archivo_sustituido_del_mismo_tamano(self):
        fuente = self.ruta.with_suffix('.mdb')
        fuente.write_bytes(b'original')
        historial = HistorialLotes(self.ruta)
        lote = historial.recibir(fuente, 2, incremental=True)
        original = huella_respaldo(fuente)
        historial.actualizar(lote.id, estado='en_proceso', etapa='conexion', huella_respaldo=original)
        historial.actualizar(lote.id, estado='detenido')
        fuente.write_bytes(b'distinto')
        cargado = HistorialLotes(self.ruta).obtener(lote.id)
        self.assertEqual(cargado.huella_respaldo, original)
        self.assertNotEqual(cargado.huella_respaldo, huella_respaldo(fuente))
        with self.assertRaises(ValueError):
            historial.actualizar(lote.id, huella_respaldo=huella_respaldo(fuente))
