"""Exportación por bloques de las copias vigentes del destino del lote."""
import csv
from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED

from pymarc import record_to_xml

from validacion_marc import ERROR, inspeccionar_copias, NAMESPACE


def _bloques_exportacion(lote, resultados, reporte):
    """Mantiene en memoria solo los identificadores y el bloque de trabajo."""
    detalle = resultados if resultados is not None else getattr(lote, 'resultados', None)
    if detalle is None:
        if reporte is not None and getattr(lote, 'omitidos', 0):
            reporte.writerow(('', 'Omitidas históricas', f'{lote.omitidos} ya existentes. El historial no conservó sus identificadores.'))
        for inicio in range(0, lote.correctos, 100):
            yield lote.fichas_correctas[inicio:inicio+100]
        return
    vistos = set()
    bloque = []
    for fila in detalle:
        if fila['estado'] == 'Convertida':
            ficha = fila.get('id')
            if type(ficha) is not int or ficha < 0 or ficha in vistos:
                raise ValueError('El historial contiene identificadores repetidos o inválidos.')
            if resultados is None and (len(vistos) >= lote.correctos or lote.fichas_correctas[len(vistos)] != ficha):
                raise ValueError('Las fichas del historial no coinciden con el lote.')
            vistos.add(ficha)
            bloque.append(ficha)
            if len(bloque) == 100:
                yield bloque
                bloque = []
        elif reporte is not None:
            ref = fila['id'] if fila['id'] is not None else fila['referencia']
            motivo = ' · '.join(fila['motivos'])
            reporte.writerow((_texto_csv(ref), fila['estado'], _texto_csv(motivo)))
    if len(vistos) != lote.correctos:
        raise ValueError('El historial no contiene todas las fichas convertidas.')
    if bloque:
        yield bloque


def _texto_csv(valor):
    """Prepara el texto para que el CSV se pueda abrir sin interpretar fórmulas."""
    if isinstance(valor, str) and valor.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + valor
    return valor


def exportar_lote(ruta, lote, writer, perfil=None, *, resultados=None):
    """XML/MRC completo o ZIP parcial con el detalle de cada exclusión."""
    ruta = Path(ruta)
    formato = ruta.suffix.lower()
    if formato not in ('.xml', '.mrc', '.zip'):
        raise ValueError('Usa una extensión .xml, .mrc o .zip.')
    if lote.pendientes:
        raise ValueError('El lote tiene fichas pendientes. Termina el reprocesamiento antes de exportar.')
    if resultados is None and (len(lote.fichas_correctas) != lote.correctos
                               or len(set(lote.fichas_correctas)) != lote.correctos):
        raise ValueError('Los identificadores del historial no coinciden con las fichas convertidas.')
    if lote.errores and formato != '.zip':
        raise ValueError(f'Hay {lote.errores} fichas rechazadas en la migración. Revisa sus motivos en el lote o elige el ZIP parcial.')
    if lote.errores and getattr(lote, 'resultados', None) is None and resultados is None:
        raise ValueError('El historial antiguo carece del detalle necesario para identificar las fichas rechazadas.')

    exportadas = advertidas = excluidas = 0
    ejemplos = []
    with ExitStack() as recursos:
        tmp = NamedTemporaryFile(dir=ruta.parent, delete=False)
        tmp.close()
        temporal = Path(tmp.name)
        recursos.callback(temporal.unlink, missing_ok=True)
        with ExitStack() as salida:
            reporte = None
            if resultados is not None:
                salida.callback(resultados.close)
            if formato == '.zip':
                zipfile = salida.enter_context(ZipFile(temporal, 'w', compression=ZIP_DEFLATED))
                stream = salida.enter_context(zipfile.open('registros.xml', 'w', force_zip64=True))
                informe = recursos.enter_context(TemporaryFile(mode='w+', encoding='utf-8-sig', newline=''))
                reporte = csv.writer(informe)
                reporte.writerow(('ficha_access', 'resultado', 'motivo'))
            else:
                stream = salida.enter_context(temporal.open('wb'))
            if formato != '.mrc':
                stream.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<collection xmlns="{NAMESPACE}">\n'.encode())
            for ids in _bloques_exportacion(lote, resultados, reporte):
                filas = writer.obtener_copias(ids)
                if {f['id_ficha_acceso'] for f in filas} != set(ids) or len(filas) != len(ids):
                    raise ValueError('El destino ya no contiene todas las fichas solicitadas. Verifica la conexión del lote.')
                for fila in filas:
                    record, issues = inspeccionar_copias(fila['marca_marcxml'], fila['marca_iso2709'], perfil, fila.get('duplicado'))
                    errores = [i.texto() for i in issues if i.gravedad == ERROR]
                    if errores:
                        excluidas += 1
                        if len(ejemplos) < 3:
                            ejemplos.append(f"Ficha {fila['id_ficha_acceso']} · {errores[0]}")
                        if formato == '.zip':
                            reporte.writerow((fila['id_ficha_acceso'], 'Con errores', ' · '.join(errores)))
                        continue
                    stream.write(fila['marca_iso2709'] if formato == '.mrc' else record_to_xml(record) + b'\n')
                    advertidas += bool(issues)
                    exportadas += 1
            if formato != '.mrc':
                stream.write(b'</collection>\n')
            if (excluidas and formato != '.zip') or not exportadas:
                if excluidas:
                    raise ValueError(f'Fichas guardadas con bloqueo MARC: {excluidas:,}. '
                                     'En «Revisar fichas», usa «Ir a ficha…» para corregirlas.\n' + '\n'.join(ejemplos))
                raise ValueError('El lote no contiene fichas convertidas para exportar.')
            if formato == '.zip':
                stream.close()
                informe.seek(0)
                with zipfile.open('exclusiones.csv', 'w', force_zip64=True) as destino:
                    while bloque := informe.read(65536):
                        destino.write(bloque.encode('utf-8'))
        with temporal.open('r+b') as archivo:
            os.fsync(archivo.fileno())
        # Publica el archivo solo después de completar la validación y la escritura.
        os.replace(temporal, ruta)
    return exportadas, advertidas, excluidas + lote.errores
