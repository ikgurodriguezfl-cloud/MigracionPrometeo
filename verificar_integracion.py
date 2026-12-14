"""Prueba local de Windows con Access y un servidor MySQL temporal independiente."""
import ctypes
from contextlib import closing, contextmanager
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest import TestCase

import pyodbc
import pymysql
from pymarc import MARCReader, parse_xml_to_array

from access_reader import AccessReader
from exportacion_marc import exportar_lote
from marc_converter import MarcConverter
from mysql_writer import MySQLWriter


def crear_access(ruta):
    """Crea un respaldo ficticio con una ficha y dos ejemplares."""
    driver = 'Microsoft Access Driver (*.mdb, *.accdb)'
    atributos = ctypes.create_unicode_buffer(f'CREATE_DB={ruta} General\0')
    if not ctypes.windll.ODBCCP32.SQLConfigDataSourceW(None, 1, driver, atributos):
        raise RuntimeError('El controlador ODBC no pudo crear la copia de prueba.')
    conexion = pyodbc.connect(f'DRIVER={{{driver}}};DBQ={ruta};', autocommit=True)
    try:
        cur = conexion.cursor()
        cur.execute('CREATE TABLE FICHAS (Ficha_No LONG PRIMARY KEY, Fecha DATETIME, '
                    'FechaMod DATETIME, DatosFijos TEXT(50), EtiquetasMARC MEMO, '
                    'TipoMaterial TEXT(20), ISBN TEXT(30), Titulo TEXT(100), '
                    'Autor TEXT(80), Clasificacion TEXT(30))')
        cur.execute('CREATE TABLE EJEMPLARES (Ficha_No LONG, NumAdqui TEXT(50), '
                    'FechaIngreso DATETIME, Biblioteca TEXT(30), Volumen LONG, '
                    'Ejemplar LONG, Tomo LONG, Accesible LONG)')
        cur.execute('INSERT INTO FICHAS (Ficha_No,Titulo,Autor,ISBN,DatosFijos,EtiquetasMARC,Clasificacion) '
                    'VALUES (?,?,?,?,?,?,?)', 7, 'Catálogo de prueba', 'Pérez, Ana', '9780306406157',
                    '261118s2020    mx ' + ' ' * 11 + '000 0 spa d',
                    '¦260Tepic :Editorial,2020.¦30010 páginas¦650Bibliotecas', 'QA76')
        for codigo in ('A001', 'A002'):
            cur.execute('INSERT INTO EJEMPLARES (Ficha_No,NumAdqui,Biblioteca,Accesible) '
                        'VALUES (7,?,?,1)', codigo, '165')
    finally:
        conexion.close()


def probar(ruta, config):
    """Verifica conversión, reversión, reproceso, exportación y conciliación de prueba."""
    verificar = TestCase()
    lector = AccessReader(str(ruta / 'demo.mdb'))
    escritor = MySQLWriter(config)
    try:
        verificar.assertEqual(lector.validar_archivo(), [])
        lector.validar_relaciones()
        verificar.assertEqual(lector.codigos_adquisicion_repetidos(), set())
        verificar.assertEqual((lector.contar_fichas(), lector.contar_ejemplares()), (1, 2))
        ficha, = list(lector.iterar_bloques())[0]
        items = lector.leer_ejemplares_por_ficha([7])[7]
        verificar.assertEqual(len(items), 2)
        escritor.ensure_database()
        escritor.crear_tablas()
        escritor.crear_tablas()
        with escritor.conn.cursor() as cursor:
            cursor.execute('SELECT @@SESSION.sql_mode AS modo')
            verificar.assertIn('STRICT_TRANS_TABLES', cursor.fetchone()['modo'].split(','))
        conversor = MarcConverter(edicion_dewey='0')  # Solo para el catálogo ficticio.
        sucursales = {'165': 'CEN'}
        anterior = conversor.ficha_a_record(ficha, items[:1], sucursales)
        anterior['245']['a'] = 'Título revisado'
        origen = conversor.ficha_a_record(ficha, items, sucursales)
        with escritor.transaccion_ficha():
            registro = escritor.insertar_registro_marc(
                7, '7', conversor.record_a_marcxml(anterior), anterior.as_marc())
            escritor.insertar_ejemplar(registro, 7, items[0], 'CEN', 'QA76')
        # La misma ficha y el mismo código pueden existir en otra colección.
        with closing(MySQLWriter(dict(config, coleccion_id='a' * 32))) as otro:
            verificar.assertFalse(otro.registrar_existe(7))
            with otro.transaccion_ficha():
                registro_otro = otro.insertar_registro_marc(
                    7, '7', conversor.record_a_marcxml(anterior), anterior.as_marc())
                otro.insertar_ejemplar(registro_otro, 7, items[0], 'CEN', 'QA76')
        with verificar.assertRaises(pymysql.IntegrityError), escritor.transaccion_ficha():
            escritor.completar_campos_952(7, origen, conversor, {})
            escritor.insertar_ejemplar(registro, 7, items[0], 'CEN', 'QA76')
        copia, = escritor.obtener_copias([7])
        verificar.assertEqual(copia['marca_iso2709'], anterior.as_marc())
        with escritor.transaccion_ficha(), escritor.conn.cursor() as cursor:
            cursor.execute("UPDATE registros_marc SET estado='VALIDADO' WHERE id_ficha_acceso=7 AND coleccion_id=''")
        for esperado in (1, 0):
            with escritor.transaccion_ficha():
                cambio, _ = escritor.completar_campos_952(7, origen, conversor, {})
                cantidad, _ = escritor.insertar_ejemplares_faltantes(
                    7, items, sucursales, 'QA76', verificar_origen=True)
                verificar.assertEqual((cambio, cantidad), (bool(esperado), esperado))
        fila, = escritor.obtener_registros_revision([7])
        verificar.assertEqual(len(fila['ejemplares']), 2)
        verificar.assertEqual(fila['estado'], 'VALIDADO')
        with closing(MySQLWriter(dict(config, coleccion_id='a' * 32))) as otro:
            intacta, = otro.obtener_registros_revision([7])
            verificar.assertEqual(intacta['estado'], 'NUEVO')
            verificar.assertEqual(intacta['marca_iso2709'], anterior.as_marc())
            verificar.assertEqual(len(intacta['ejemplares']), 1)
        with verificar.assertRaisesRegex(ValueError, 'aprobada'), escritor.transaccion_ficha():
            escritor.actualizar_registro_marc(7, '7', conversor.record_a_marcxml(origen), origen.as_marc())
        lote = SimpleNamespace(pendientes=0, fichas_correctas=[7], correctos=1, errores=0)
        for extension in ('xml', 'mrc'):
            archivo = ruta / ('salida.' + extension)
            exportar_lote(archivo, lote, escritor)
            with archivo.open('rb') as fuente:
                record, = parse_xml_to_array(fuente) if extension == 'xml' else MARCReader(fuente)
            verificar.assertEqual(record['245']['a'], 'Título revisado')
            verificar.assertCountEqual([c['p'] for c in record.get_fields('952')], ['A001', 'A002'])
        resultado = escritor.registrar_resultado_importacion_koha(
            'LOTE-PRUEBA', 'prueba', [dict(id_ficha_acceso=7, resultado='ACEPTADO')], 1, 0, [7])
        verificar.assertEqual(resultado['estado_conciliacion'], 'CONCILIADO')
    finally:
        lector.close()
        escritor.close()


@contextmanager
def mysql_temporal(*, buffer_mb=32):
    """Inicia un servidor MySQL aislado y lo detiene al terminar."""
    pyodbc.pooling = False
    servidor = Path('C:/Program Files/MySQL/MySQL Server 8.0/bin/mysqld.exe')
    with tempfile.TemporaryDirectory(prefix='nexomarc-') as temporal:
        ruta = Path(temporal)
        base = [str(servidor), '--no-defaults', f'--datadir={ruta / "mysql"}',
                f'--innodb-buffer-pool-size={int(buffer_mb)}M', '--mysqlx=OFF', '--skip-log-bin',
                f'--log-error={ruta / "servidor.log"}']
        subprocess.run(base + ['--initialize'], check=True, cwd=ruta, timeout=90)
        with socket.socket() as reserva:
            reserva.bind(('127.0.0.1', 0))
            puerto = reserva.getsockname()[1]
        clave = secrets.token_hex(24)
        inicio = ruta / 'inicio.sql'
        inicio.write_text(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{clave}';\n", encoding='ascii')
        config = dict(host='127.0.0.1', port=puerto, user='root', password=clave, database='nexo_prueba')
        proceso = subprocess.Popen(base + ['--bind-address=127.0.0.1', f'--port={puerto}',
                                           f'--init-file={inicio.as_posix()}'], cwd=ruta)
        control = None
        try:
            for _ in range(60):
                if proceso.poll() is not None:
                    raise RuntimeError('No arrancó el MySQL temporal.')
                try:
                    control = pymysql.connect(host='127.0.0.1', port=puerto, user='root',
                                              password=clave, connect_timeout=2)
                    break
                except pymysql.OperationalError:
                    time.sleep(0.5)
            if control is None:
                raise TimeoutError('Sin conexión con el servidor temporal.')
            yield ruta, config
        finally:
            try:
                if control:
                    control.cursor().execute('SHUTDOWN')
                    control.close()
                    proceso.wait(timeout=30)
            finally:
                if proceso.poll() is None:
                    proceso.terminate()
                    proceso.wait(timeout=15)


def main():
    """Ejecuta la prueba integrada con Access y MySQL temporales."""
    with mysql_temporal() as (ruta, config):
        crear_access(ruta / 'demo.mdb')
        probar(ruta, config)
        print('Access, MySQL, reversión, reproceso, XML, MRC y respuesta simulada de Koha correctos.')


if __name__ == '__main__':
    main()
