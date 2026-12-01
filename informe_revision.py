"""Presentación institucional de los datos del lote y la revisión confirmada."""
import base64
import html
import os
from collections import Counter
from datetime import datetime
from io import BytesIO
from pathlib import Path

from lotes import ESTADOS, ETAPAS

LOGOS = (
    ('logo_nayarit.png', 'Gobierno de Nayarit'),
    ('logo_biblioteca_solon.png', 'Biblioteca Pública Central Estatal Solón Argüello'),
    ('emblema_nayarit.png', 'Emblema institucional de Nayarit'),
)


def _imagen_incrustada(nombre):
    ruta = Path(__file__).parent / 'assets' / nombre
    with ruta.open('rb') as archivo:
        contenido = base64.b64encode(archivo.read()).decode('ascii')
    return f'data:image/png;base64,{contenido}'


def datos_informe(lote, filas, traza_completa):
    limite_aplicado = (
        'Todas las fichas disponibles'
        if lote.total_objetivo >= lote.total_recibidos
        else f'Hasta {lote.total_objetivo:,} de {lote.total_recibidos:,} fichas'
    )
    manejo_existentes = (
        'Se omiten'
        if lote.omitir_existentes
        else 'Se actualiza el MARC y se agregan ejemplares faltantes; los existentes se conservan'
    )
    actualizadas = (
        sum(
            1 for fila in filas or []
            if any(
                motivo.startswith('Ficha actualizada.')
                for motivo in fila.get('motivos', [])
            )
        )
        if traza_completa else 'Sin detalle'
    )
    tarjetas = (
        ('Folio del lote', lote.id),
        ('Número de colección', lote.numero_coleccion or 'Sin registrar en este lote'),
        ('Tipo de operación', 'Reprocesamiento' if lote.lote_origen else 'Migración'),
        ('Estado', ESTADOS[lote.estado]),
        ('Etapa', ETAPAS[lote.etapa]),
        ('Responsable de la migración', lote.usuario or 'Sin registrar'),
        ('Inicio de ejecución', lote.iniciado_en or 'Sin registrar'),
        ('Creación del lote', lote.creado_en),
        ('Última actualización', lote.actualizado_en),
        ('Archivo de origen', os.path.basename(lote.fuente)),
        ('Destino', f"{lote.destino.get('host', '—')}:{lote.destino.get('port', '—')} / {lote.destino.get('database', '—')}"),
        ('Alcance aplicado', limite_aplicado),
        ('Tratamiento de fichas existentes', manejo_existentes),
        ('Lote de origen', lote.lote_origen or 'No aplica'),
        ('Versión de reglas bibliográficas', lote.version_mapeo or 'Sin registrar'),
        ('Revisión confirmada por', lote.revision_confirmada_por or 'Pendiente'),
        ('Fecha de confirmación de revisión', lote.revision_confirmada_en or 'Pendiente'),
        ('Trazabilidad por ficha', 'Completa' if traza_completa else 'Parcial: historial anterior sin detalle por ficha'),
    )
    metricas = (
        ('Registros recibidos', lote.total_recibidos),
        ('Registros en alcance', lote.total_objetivo),
        ('Procesados', lote.procesados),
        ('Convertidos o actualizados', lote.correctos),
        ('Actualizados', actualizadas),
        ('Omitidos', lote.omitidos),
        ('Rechazados', lote.errores),
        ('Pendientes', lote.pendientes),
        ('Fuera del alcance', lote.total_recibidos - lote.total_objetivo),
        ('Ejemplares', lote.ejemplares),
        ('Fichas guardadas con errores por corregir', lote.bloqueos_marc if lote.bloqueos_marc is not None else 'Sin registro'),
        ('Avance', f'{lote.progreso:g}%'),
    )
    return tarjetas, metricas


def secciones(lote, filas, traza, revision):
    identificacion, metricas = datos_informe(lote, filas, traza)
    yield '1. Identificación del proceso', ('Dato', 'Valor'), identificacion
    yield '2. Resumen de resultados', ('Indicador', 'Cantidad'), metricas
    yield '3. Registro cronológico de actividad', ('Fecha y hora', 'Evento'), [
        (e['fecha'], e['mensaje']) for e in lote.actividad]
    yield '4. Incidencias y observaciones', ('Referencia', 'Detalle'), [
        (e['referencia'], e['mensaje']) for e in lote.incidencias]
    if revision is not None:
        yield 'Correcciones propuestas y decisiones', ('Ficha y propuesta', 'Estado', 'Autor y fecha', 'Decisión'), [
            (f"{c['id_ficha_acceso']} · #{c['id']}", c['estado'], f"{c['propuesto_por']}\n{c['fecha_creacion']}",
             f"{c['decidido_por']}\n{c['fecha_decision']}" if c['decidido_por'] else 'Pendiente')
            for c in revision['correcciones']]
        yield 'Observaciones de revisión', ('Ficha', 'Autor y fecha', 'Observación'), [
            (n['id_ficha_acceso'], f"{n['usuario']}\n{n['fecha']}", n['observacion']) for n in revision['observaciones']]


def detalle_ficha(fila, revision):
    actual = revision['fichas'].get(str(fila['id'])) if revision is not None else None
    cabecera = f"{fila['referencia']} · {fila['estado']}"
    if actual:
        cabecera += ' · ' + actual['estado']
    lineas = [('Número de ficha', fila['id']), ('Título', fila['titulo'])]
    lineas.extend(('Al migrar', motivo) for motivo in fila['motivos'])
    if actual:
        lineas.extend(('Al confirmar', motivo) for motivo in actual['incidencias'])
    return cabecera, lineas


def _texto(valor):
    return str(valor if valor not in (None, '') else '—')


def _esc(valor):
    return html.escape(_texto(valor)).replace('\n', '<br/>')


def titulo_informe(lote):
    return 'Informe de revisión bibliográfica' if lote.revision_confirmada_en else 'Informe de migración bibliográfica'


def secciones_para_imprimir(lote, filas, traza, revision):
    yield 'Datos del lote', (), [
        ('Archivo de origen', os.path.basename(lote.fuente)),
        ('Estado', ESTADOS[lote.estado]),
        ('Responsable de la migración', lote.usuario or 'Sin registrar'),
        ('Revisión confirmada por', lote.revision_confirmada_por or 'Pendiente'),
        ('Fecha de confirmación', lote.revision_confirmada_en or 'Pendiente'),
    ]
    yield 'Resultado de la migración', ('Procesadas', 'Convertidas', 'Omitidas', 'Rechazadas', 'Ejemplares'), [
        (lote.procesados, lote.correctos, lote.omitidos, lote.errores, lote.ejemplares)]
    motivos = Counter()
    if revision is not None:
        estados = Counter(f['estado'] for f in revision['fichas'].values())
        yield 'Validación MARC21 al confirmar', ('Válidas', 'Con errores', 'Con advertencias'), [
            (estados['Válida'], estados['Con errores'], estados['Con advertencias'])]
        for ficha in revision['fichas'].values():
            motivos.update(ficha['incidencias'])
        titulo = 'Incidencias al confirmar'
    elif traza:
        for fila in filas:
            if fila['estado'] != 'Omitida':
                motivos.update(fila['motivos'])
        titulo = 'Motivos registrados al migrar'
    else:
        motivos.update(i['mensaje'] for i in lote.incidencias)
        titulo = 'Muestra de incidencias del historial'

    frecuentes = motivos.most_common(5)
    resumen = []
    for motivo, cantidad in frecuentes:
        texto = ' '.join(motivo.split())
        resumen.append((texto if len(texto) <= 150 else texto[:149] + '…', cantidad))
    if len(motivos) > len(frecuentes):
        restantes = sum(motivos.values()) - sum(n for _, n in frecuentes)
        resumen.append((f'Otros motivos ({len(motivos) - len(frecuentes)})', restantes))
    yield titulo, ('Motivo', 'Ocurrencias'), resumen
    if revision is not None:
        decisiones = Counter(c['estado'] for c in revision['correcciones'])
        yield 'Correcciones y observaciones', ('Aprobadas', 'Rechazadas', 'Pendientes', 'Observaciones'), [
            (decisiones['APROBADA'], decisiones['RECHAZADA'], decisiones['PENDIENTE'], len(revision['observaciones']))]


def _tabla_html(titulo, columnas, datos):
    if not datos:
        return f'<h2>{titulo}</h2><p>Sin registros.</p>'
    cabecera = ('<thead><tr>' + ''.join(f'<th>{c}</th>' for c in columnas) + '</tr></thead>') if columnas else ''
    cuerpo = ''.join('<tr>' + ''.join(f'<td>{_esc(v)}</td>' for v in fila) + '</tr>' for fila in datos)
    clase = ' class="motivos"' if columnas == ('Motivo', 'Ocurrencias') else ''
    return f'<h2>{titulo}</h2><table{clase}>{cabecera}<tbody>{cuerpo}</tbody></table>'


def generar_html(lote, demostracion, filas, traza, revision, *, generado_en=None):
    logos = ''.join(f'<img src="{_imagen_incrustada(n)}" alt="{_esc(t)}">' for n, t in LOGOS)
    titulo = titulo_informe(lote)
    partes = [f'''<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{titulo} · {_esc(lote.id)}</title>
<style>
@page {{ size:A4; margin:17mm; }}
* {{ box-sizing:border-box; }}
body {{ max-width:940px; margin:auto; padding:32px; color: #000000; font: 10.5pt Calibri, Arial, sans-serif; line-height:1.45; }}
header {{ display:flex; justify-content:space-between; align-items:center; border-bottom:3px solid #711232; padding-bottom:14px; }}
header img {{ object-fit:contain; max-height:58px; max-width:29%; }}
h1,h2,h3 {{ color:#61122e; break-after:avoid; }} h1 {{ margin:22px 0 0; }}
h2 {{ font-size:14pt; margin:22px 0 6px; }} h3 {{ font-size:11pt; margin:0 0 4px; }}
table {{ width:100%; border-collapse:collapse; table-layout:fixed; }} td,th {{ text-align:left; padding:5px 8px; vertical-align:top; overflow-wrap:anywhere; }}
th {{ background:#f2e6eb; }} td {{ border-bottom:1px solid #e1dbdd; }} tbody tr:nth-child(even) {{ background:#f7f6f5; }}
article {{ padding:9px 0; border-top:1px solid #ccbfc4; overflow-wrap:anywhere; }} article p {{ margin:2px 0; }}
table.motivos th:first-child {{ width:80%; }} details {{ margin-top:22px; }} summary {{ cursor:pointer; color:#61122e; font-weight:bold; }}
footer {{ margin-top:24px; color:#544b50; }} @media print {{ body {{ padding:0; }} thead {{ display:table-header-group; }}
details {{ display:none; }} h2 {{ margin-top:12px; }} th,td {{ padding:3px 6px; }} }}
</style></head><body><header>{logos}</header><main><h1>{titulo}</h1>
<p><b>{_esc(lote.id)}</b> · Colección {_esc(lote.numero_coleccion or 'sin registrar')}<br>
Generado el {_esc(generado_en or datetime.now().astimezone().isoformat(timespec='seconds'))}</p>''']
    if demostracion:
        partes.append('<p><b>Informe de demostración</b></p>')
    partes.extend(_tabla_html(*seccion) for seccion in secciones_para_imprimir(lote, filas, traza, revision))
    partes.append('<details><summary>Consultar el detalle completo del lote y sus fichas</summary>')
    partes.extend(_tabla_html(*seccion) for seccion in secciones(lote, filas, traza, revision))
    partes.append('<h2>5. Detalle de fichas procesadas</h2>')
    for fila in filas:
        nombre, datos = detalle_ficha(fila, revision)
        partes.append(f'<article><h3>{_esc(nombre)}</h3>')
        partes.extend(f'<p><b>{etiqueta}</b> · {_esc(valor)}</p>' for etiqueta, valor in datos)
        partes.append('</article>')
    if not filas:
        partes.append('<p>Sin detalle disponible.</p>')
    return ''.join(partes) + '</details></main><footer>NexoMARC · Historial de migración y revisión</footer></body></html>'


def generar_pdf(ruta, lote, demostracion, filas, traza, revision):
    from pypdf import PdfWriter
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Table, TableStyle
    from reportlab import rl_config

    fuentes = Path(os.environ.get('WINDIR', '')) / 'Fonts'
    for nombre, archivo, respaldo in [('Nexo', 'arial.ttf', 'Vera.ttf'), ('NexoBold', 'arialbd.ttf', 'VeraBd.ttf')]:
        if nombre not in pdfmetrics.getRegisteredFontNames():
            fuente = fuentes / archivo
            if not fuente.is_file():
                fuente = next(Path(d) / respaldo for d in rl_config.TTFSearchPath if (Path(d) / respaldo).is_file())
            pdfmetrics.registerFont(TTFont(nombre, str(fuente)))
    tinta, guinda = '#252334', '#711232'
    paginas = BytesIO()
    generado_en = datetime.now().astimezone().isoformat(timespec='seconds')
    doc = SimpleDocTemplate(paginas, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
                            topMargin=17*mm, bottomMargin=19*mm, title=titulo_informe(lote), author='NexoMARC')
    ancho = doc.width - 12  # Padding interno del marco de Platypus.
    normal = ParagraphStyle('Cuerpo', fontName='Nexo', fontSize=9, leading=13, textColor=tinta, splitLongWords=1)
    negrita = ParagraphStyle('Etiqueta', parent=normal, fontName='NexoBold')
    seccion = ParagraphStyle('Sección', parent=negrita, textColor=guinda, fontSize=14, leading=17,
                             spaceBefore=10, spaceAfter=4, keepWithNext=True)
    cabecera = ParagraphStyle('Título', parent=seccion, fontSize=22, leading=26, spaceAfter=8)
    recursos = Path(__file__).parent / 'assets'
    logos = [Image(str(recursos / n), width=43*mm, height=16*mm, kind='proportional') for n, _ in LOGOS]
    marca = Table([logos], colWidths=[ancho/3]*3, style=[
        ('ALIGN',(0,0),(-1,0),'CENTER'), ('VALIGN',(0,0),(-1,0),'MIDDLE'),
        ('LINEBELOW',(0,0),(-1,0),1.4,colors.HexColor(guinda)), ('BOTTOMPADDING',(0,0),(-1,0),8)])
    historia = [marca, Paragraph(titulo_informe(lote), cabecera),
                Paragraph(f'{_esc(lote.id)} · Colección {_esc(lote.numero_coleccion or "sin registrar")}', negrita),
                Paragraph('Generado el ' + _esc(generado_en), normal)]
    if demostracion:
        historia.append(Paragraph('Informe de demostración', negrita))
    for nombre, columnas, datos in secciones_para_imprimir(lote, filas, traza, revision):
        historia.append(Paragraph(nombre, seccion))
        if not datos:
            historia.append(Paragraph('Sin registros.', normal))
            continue
        tabla = [[Paragraph(c, negrita) for c in columnas]] if columnas else []
        tabla.extend([Paragraph(_esc(v), normal) for v in fila] for fila in datos)
        if not columnas:
            anchos = [ancho*.38, ancho*.62]
        elif len(columnas) == 2:
            anchos = [ancho*.81, ancho*.19]
        else:
            anchos = [ancho/len(columnas)] * len(columnas)
        estilo = [('VALIGN',(0,0),(-1,-1),'TOP'),
                  ('ROWBACKGROUNDS',(0,0),(-1,-1),(colors.white, colors.HexColor('#f7f6f5'))),
                  ('TOPPADDING',(0,0),(-1,-1),2), ('BOTTOMPADDING',(0,0),(-1,-1),2)]
        if columnas:
            estilo.append(('BACKGROUND',(0,0),(-1,0),colors.HexColor('#eee2e7')))
        historia.append(Table(tabla, colWidths=anchos, repeatRows=int(bool(columnas)),
                              splitInRow=1, style=TableStyle(estilo)))
    historia.append(Paragraph('El anexo HTML adjunto contiene la actividad, las decisiones y el detalle por ficha.',
                              ParagraphStyle('Anexo', parent=normal, spaceBefore=9)))

    def pie(canvas, documento):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#baabb1'))
        canvas.line(doc.leftMargin, 15*mm, A4[0]-doc.rightMargin, 15*mm)
        canvas.setFont('Nexo', 8)
        canvas.drawString(doc.leftMargin, 10*mm, f'NexoMARC  ·  {lote.id}')
        canvas.drawRightString(A4[0]-doc.rightMargin, 10*mm, f'Página {documento.page}')
        canvas.restoreState()
    doc.build(historia, onFirstPage=pie, onLaterPages=pie)
    with PdfWriter(clone_from=paginas) as pdf:
        anexo = generar_html(lote, demostracion, filas, traza, revision, generado_en=generado_en)
        pdf.add_attachment('detalle-del-lote.html', anexo.encode('utf-8'))
        pdf.write(ruta)
