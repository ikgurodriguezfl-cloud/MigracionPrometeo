"""Ensayo aislado del backend. Solo conserva conteos y referencias de incidencias."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
import csv
from io import TextIOWrapper
import json
from pathlib import Path
import shutil
from threading import Event
import time
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pyodbc
from access_reader import AccessReader, huella_respaldo
from exportacion_marc import exportar_lote
from gui_app import MigracionApp
from lotes import HistorialLotes
from marc_converter import MarcConverter
from mysql_writer import MySQLWriter
from validacion_marc import NAMESPACE, cargar_framework
from verificar_integracion import mysql_temporal


def verificar(condicion, mensaje):
    """Detiene el ensayo si una comprobación del catálogo falla."""
    if not condicion:
        raise RuntimeError(mensaje)


def ejecutar_rango(datos):
    """Migra y verifica un rango independiente de fichas con el motor de la aplicación."""
    ruta, config, opciones, numero, inicio, fin, total, salida = datos
    pyodbc.pooling = False
    copia = ruta / 'catalogo.mdb'
    marca = time.monotonic()

    class LectorRango(AccessReader):
        def iterar_bloques(self, limite=None, tamano=250):
            """Lee fichas únicamente dentro del rango asignado al proceso."""
            campos = self.CAMPOS_REQUERIDOS['FICHAS']
            with closing(self.conn.cursor()) as cur:
                cur.execute('SELECT ' + ','.join(campos) + ' FROM FICHAS '
                            'WHERE Ficha_No BETWEEN ? AND ? ORDER BY Ficha_No', inicio, fin)
                while filas := cur.fetchmany(tamano):
                    yield [dict(zip(campos, fila)) for fila in filas]

    h = HistorialLotes(ruta / f'lote-{numero}.json')
    lote = h.recibir(str(copia), total, incremental=True)
    h.actualizar(lote.id, estado='en_proceso', etapa='conexion')
    app = MigracionApp.__new__(MigracionApp)
    app.historial_lotes = h
    app._detencion_solicitada = Event()
    app.marc_converter = MarcConverter(**opciones['marc'])
    app.framework_migracion = cargar_framework(opciones['framework'])
    app.log = lambda *args: None
    avance = 0

    def notificar(*args):
        """Recibe las actualizaciones del motor durante el ensayo sin interfaz."""
        nonlocal avance
        actual = h.obtener(lote.id, resumen=True)
        if actual.procesados >= avance + 10000:
            avance = actual.procesados
            print(numero, 'procesadas', avance, 'de', total, 'seg', int(time.monotonic()-marca), flush=True)

    app._publicar_ui = notificar
    with patch('gui_app.AccessReader', LectorRango):
        app._ejecutar_migracion(str(copia), config, total, True, opciones['sucursales'],
                                opciones['estados'], lote.id, firma=app._firma_access(copia))
    resumen, filas = h.preparar_exportacion(lote.id)
    if resumen.pendientes:
        raise RuntimeError(f'Rango {numero} interrumpido en {resumen.procesados}: {resumen.incidencias[:1]}')
    print(numero, 'guardadas', resumen.correctos, 'rechazadas', resumen.errores,
          'bloqueos', resumen.bloqueos_marc, flush=True)
    archivo = ruta / f'ensayo-{numero}.zip'
    with closing(MySQLWriter(config)) as writer:
        cantidad, avisos, excluidas = exportar_lote(archivo, resumen, writer, app.framework_migracion,
                                                   resultados=filas)
    ids = set()
    ejemplares = 0
    causas = Counter()
    with ZipFile(archivo) as zipfile:
        with zipfile.open('registros.xml') as xml:
            eventos = ElementTree.iterparse(xml, events=('start', 'end'))
            _, raiz = next(eventos)
            ns = '{' + NAMESPACE + '}'
            for evento, nodo in eventos:
                if evento == 'end' and nodo.tag == ns + 'record':
                    ficha = int(nodo.findtext(ns + "controlfield[@tag='001']"))
                    verificar(inicio <= ficha <= fin and ficha not in ids, '001 inesperado o repetido')
                    ids.add(ficha)
                    ejemplares += len(nodo.findall(ns + "datafield[@tag='952']"))
                    raiz.clear()
        with zipfile.open('exclusiones.csv') as csv_in, (salida / f'incidencias-{numero}.csv').open(
                'w', encoding='utf-8-sig', newline='') as csv_out:
            lector = csv.reader(TextIOWrapper(csv_in, encoding='utf-8-sig'))
            next(lector)
            reporte = csv.writer(csv_out)
            reporte.writerow(['Ficha', 'Resultado', 'Campo o causa'])
            for ref, estado, motivo in lector:
                campo = motivo.split(' · ')[1].split(' (')[0] if motivo.startswith('Error · ') else (
                    'Código repetido' if 'repetido en el archivo' in motivo else 'Revisar')
                if not campo.replace('$', '').isalnum() or len(campo) > 12:
                    campo = 'Código repetido' if campo == 'Código repetido' else 'Revisar'
                causas[campo] += 1
                reporte.writerow([int(ref), estado, campo])
                verificar(int(ref) not in ids, 'Exclusión duplicada o también exportada')
                ids.add(int(ref))
    verificar(len(ids) == total == cantidad + excluidas and sum(causas.values()) == excluidas,
              'Diferencia entre origen y exportación')
    with closing(AccessReader(str(copia))) as reader, closing(reader.conn.cursor()) as cur:
        cur.execute('SELECT Ficha_No FROM FICHAS WHERE Ficha_No BETWEEN ? AND ?', inicio, fin)
        verificar({row[0] for row in cur} == ids, 'Los identificadores no coinciden con Access')
    resultado = dict(fichas=total, guardadas=resumen.correctos, rechazadas=resumen.errores,
                     bloqueadas=resumen.bloqueos_marc, ejemplares=resumen.ejemplares,
                     exportadas=cantidad, con_avisos_marc=avisos, excluidas=excluidas, campos952=ejemplares)
    print(numero, resultado, causas.most_common(8), flush=True)
    return resultado


def main():
    """Ejecuta el ensayo de volumen con rangos independientes y un destino temporal."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archivo', type=Path)
    args = parser.parse_args()
    marca = time.monotonic()
    cfg = json.loads(Path(__file__).with_name('config.json').read_text(encoding='utf-8-sig'))
    opciones = dict(marc={k:cfg[k] for k in ('edicion_dewey','item_type_bib','item_type_item',
                                            'homebranch','holdingbranch')},
                    sucursales=cfg['koha_branch_mapping'], estados=cfg['item_status_mapping'],
                    framework=cfg.get('framework_koha_csv', ''))
    salida = Path(__file__).resolve().parent / 'ensayo_local' / time.strftime('%Y%m%d-%H%M%S')
    salida.mkdir(parents=True)
    print('Resultados', salida, flush=True)
    with mysql_temporal(buffer_mb=512) as (ruta, config):
        copia = ruta / 'catalogo.mdb'
        shutil.copyfile(args.archivo, copia)
        sha = huella_respaldo(copia)
        verificar(sha == huella_respaldo(args.archivo), 'El respaldo cambió')
        with closing(AccessReader(str(copia))) as reader:
            verificar(not reader.validar_archivo(), 'Estructura incorrecta')
            reader.validar_relaciones()
            ejemplares = reader.contar_ejemplares()
            with closing(reader.conn.cursor()) as cur:
                ids = [r[0] for r in cur.execute('SELECT Ficha_No FROM FICHAS ORDER BY Ficha_No')]
        with closing(MySQLWriter(config)) as writer:
            writer.ensure_database()
            writer.crear_tablas()
        tamano = (len(ids)+5)//6
        rangos = [(ruta, config, opciones, n, ids[i], ids[min(i+tamano,len(ids))-1],
                   min(tamano,len(ids)-i), salida) for n,i in enumerate(range(0,len(ids),tamano),1)]
        print('Origen', len(ids), ejemplares, sha, flush=True)
        totales = Counter()
        with ProcessPoolExecutor(max_workers=6) as pool:
            for resultado in pool.map(ejecutar_rango, rangos):
                totales.update(resultado)
        with closing(MySQLWriter(config)) as writer, writer.conn.cursor() as cur:
            cur.execute('SELECT COUNT(*) AS n FROM registros_marc')
            verificar(cur.fetchone()['n'] == totales['guardadas'], 'Diferencia de fichas en MySQL')
            cur.execute('SELECT id_ficha_acceso, num_adqui FROM ejemplares_marc')
            recibidos = Counter((r['id_ficha_acceso'], r['num_adqui']) for r in cur.fetchall())
            cur.execute('SELECT id_ficha FROM log_migracion WHERE nivel=%s', ('ERROR',))
            rechazadas = {r['id_ficha'] for r in cur.fetchall()}
        with closing(AccessReader(str(copia))) as reader:
            esperados = Counter((e['Ficha_No'], str(e['NumAdqui']).strip() or None)
                                for e in reader.leer_todos_ejemplares() if e['Ficha_No'] not in rechazadas)
        verificar(len(rechazadas) == totales['rechazadas'] and recibidos == esperados,
                  'Diferencias en ejemplares o rechazos')
        verificar(sha == huella_respaldo(args.archivo) == huella_respaldo(copia), 'Cambió el origen')
    informe = dict(sha256=sha, segundos=round(time.monotonic()-marca, 1),
                   ejemplares_origen=ejemplares, **totales)
    (salida / 'resultado.json').write_text(json.dumps(informe, indent=2), encoding='utf-8')
    print(informe, flush=True)


if __name__ == '__main__':
    main()
