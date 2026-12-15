"""Presentación institucional de los datos del lote y la revisión confirmada."""
import base64
import html
import os
from collections import Counter
from datetime import datetime
from itertools import count
from pathlib import Path

from lotes import ESTADOS, ETAPAS

LOGOS = (
    ('logo_nayarit.png', 'Gobierno de Nayarit'),
    ('logo_biblioteca_solon.png', 'Biblioteca Pública Central Estatal Solón Argüello'),
    ('emblema_nayarit.png', 'Emblema institucional de Nayarit'),
)


def _imagen_incrustada(nombre):
    """Prepara un recurso visual para usarlo dentro del informe HTML."""
    ruta = Path(__file__).parent / 'assets' / nombre
    with ruta.open('rb') as archivo:
        contenido = base64.b64encode(archivo.read()).decode('ascii')
    return f'data:image/png;base64,{contenido}'


VERSION_CONSTANCIA = 'NexoMARC-Revision-2'


def estado_final(lote, revision):
    """Usa la revisión completa sin modificar el resultado histórico de la carga."""
    original = ESTADOS[lote.estado]
    if (not revision or not lote.revision_confirmada_en
            or lote.estado not in ('concluido', 'con_incidencias')):
        return original
    fichas = revision['fichas']
    if (lote.errores or lote.pendientes or not lote.correctos
            or any(i['referencia'] == 'Ejecución' for i in lote.incidencias)
            or len(fichas) != lote.correctos
            or set(fichas) != {str(n) for n in lote.fichas_correctas}):
        return ESTADOS['con_incidencias']
    estados = {f['estado'] for f in fichas.values()}
    if estados == {'Válida'}:
        return ESTADOS['concluido']
    if estados <= {'Válida', 'Con advertencias'}:
        return 'Con advertencias'
    return ESTADOS['con_incidencias']


def datos_informe(lote, filas, traza_completa, revision=None):
    """Resume los resultados del lote para los informes de revisión."""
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
        ('Estado', estado_final(lote, revision)),
        ('Etapa', 'Revisión confirmada' if revision and lote.revision_confirmada_en else ETAPAS[lote.etapa]),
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
    """Organiza la información del lote y la evidencia aprobada para el informe."""
    identificacion, metricas = datos_informe(lote, filas, traza, revision)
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
    """Añade a una fila los datos de revisión de su ficha."""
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
    """Convierte un dato del informe a su representación textual."""
    return str(valor if valor not in (None, '') else '—')


def _esc(valor):
    """Escapa el contenido que se insertará en el HTML."""
    return html.escape(_texto(valor)).replace('\n', '<br/>')


def titulo_informe(lote):
    """Define el título del informe de acuerdo con el lote."""
    return 'Informe de revisión bibliográfica' if lote.revision_confirmada_en else 'Informe de migración bibliográfica'


def secciones_para_imprimir(lote, filas, traza, revision):
    """Agrupa la validación, las correcciones y las observaciones confirmadas."""
    yield 'Datos del lote', (), [
        ('Archivo de origen', os.path.basename(lote.fuente)),
        ('Estado', estado_final(lote, revision)),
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
    """Renderiza una sección del informe como tabla HTML."""
    if not datos:
        return f'<h2>{titulo}</h2><p>Sin registros.</p>'
    cabecera = ('<thead><tr>' + ''.join(f'<th>{c}</th>' for c in columnas) + '</tr></thead>') if columnas else ''
    cuerpo = ''.join('<tr>' + ''.join(f'<td>{_esc(v)}</td>' for v in fila) + '</tr>' for fila in datos)
    clase = ' class="motivos"' if columnas == ('Motivo', 'Ocurrencias') else ''
    return f'<h2>{titulo}</h2><table{clase}>{cabecera}<tbody>{cuerpo}</tbody></table>'


def generar_html(lote, demostracion, filas, traza, revision, *, generado_en=None):
    """Construye el informe de revisión en HTML para su consulta o impresión."""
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


def carpeta_descargas():
    """Localiza la carpeta que recibirá la constancia descargada."""
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as clave:
                ruta, _ = winreg.QueryValueEx(clave, '{374DE290-123F-4565-9164-39C4925E467B}')
                return Path(os.path.expandvars(ruta))
        except FileNotFoundError:
            pass
    return Path.home() / 'Downloads'


def descargar_pdf(lote, pdf):
    """Escribe la constancia en un archivo disponible para el usuario."""
    carpeta = carpeta_descargas()
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f'Constancia_Migracion_Coleccion_{lote.numero_coleccion or "Sin_registrar"}_{lote.id}'
    for indice in count():
        sufijo = f' ({indice})' if indice else ''
        ruta = carpeta / f'{nombre}{sufijo}.pdf'
        try:
            archivo = ruta.open('xb')
        except FileExistsError:
            continue
        try:
            with archivo:
                archivo.write(pdf)
        except OSError:
            ruta.unlink(missing_ok=True)
            raise
        return ruta


def fecha_institucional(valor):
    """Presenta la fecha en el formato de la constancia."""
    if not valor:
        return 'Sin registrar'
    fecha = datetime.fromisoformat(valor)
    hora = fecha.hour % 12 or 12
    periodo = 'a. m.' if fecha.hour < 12 else 'p. m.'
    return f'{fecha:%d/%m/%Y}, {hora}:{fecha:%M} {periodo}'


def generar_pdf(destino, lote, revision):
    """Emite la constancia desde la evidencia de la revisión confirmada."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table
    from avisos import AvisoUsuario, comprobar_propuestas_resueltas

    if not lote.revision_confirmada_en or not lote.revision_confirmada_por or revision is None:
        raise AvisoUsuario('Confirma la revisión antes de generar la constancia.')
    decisiones = Counter(c['estado'] for c in revision['correcciones'])
    comprobar_propuestas_resueltas(decisiones['PENDIENTE'])
    estados = Counter(f['estado'] for f in revision['fichas'].values())
    emitida = fecha_institucional(datetime.now().astimezone().isoformat())
    titulo = 'CONSTANCIA DE MIGRACIÓN DE REGISTROS BIBLIOGRÁFICOS'
    doc = SimpleDocTemplate(destino, pagesize=letter, leftMargin=19*mm, rightMargin=19*mm,
                            topMargin=16*mm, bottomMargin=19*mm, title=titulo, author='NexoMARC',
                            subject=VERSION_CONSTANCIA)
    ancho = doc.width - 12
    guinda = colors.HexColor('#701b38')
    borde = colors.HexColor('#cfc7c9')
    cuerpo = ParagraphStyle('Cuerpo', fontName='Times-Roman', fontSize=10.5, leading=13)
    centro = ParagraphStyle('Institución', parent=cuerpo, alignment=TA_CENTER, leading=12)
    titulo_estilo = ParagraphStyle('Título', parent=centro, fontName='Times-Bold', fontSize=13.5,
                                   leading=16, spaceBefore=6, spaceAfter=3)
    seccion = ParagraphStyle('Sección', parent=cuerpo, fontName='Times-Bold', fontSize=11.5,
                             textColor=guinda, spaceBefore=7, spaceAfter=3, keepWithNext=True)
    recursos = Path(__file__).parent / 'assets'
    logos = [Image(str(recursos / nombre), width=44*mm, height=15*mm, kind='proportional')
             for nombre, _ in LOGOS]
    marca = Table([logos], colWidths=[ancho/3]*3, style=[
        ('ALIGN', (0,0), (-1,-1), 'CENTER'), ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5), ('LINEBELOW', (0,0), (-1,0), 0.8, guinda)])
    historia = [marca, Spacer(1, 4), Paragraph('<b>Gobierno del Estado de Nayarit</b>', centro),
                Paragraph('Biblioteca Pública Central Estatal Solón Argüello', centro),
                Paragraph(titulo, titulo_estilo), Paragraph(f'NexoMARC &nbsp; · &nbsp; Emisión {emitida}', centro),
                Spacer(1, 7), Paragraph('Se hace constar la migración de registros bibliográficos de Prometeo '
                                        'al formato MARC21 y la revisión del lote identificado a continuación.', cuerpo),
                Paragraph('I. Identificación de la migración', seccion)]

    campos = [
        ('Número de colección', lote.numero_coleccion, 'Folio del lote', lote.id),
        ('Archivo de origen', os.path.basename(lote.fuente), 'Estado final', estado_final(lote, revision)),
        ('Responsable de la migración', lote.usuario, 'Responsable de la revisión', lote.revision_confirmada_por),
        ('Ejecución de la migración', fecha_institucional(lote.iniciado_en),
         'Confirmación de la revisión', fecha_institucional(lote.revision_confirmada_en)),
    ]
    dato = ParagraphStyle('Dato', parent=cuerpo, fontSize=10, leading=11.5)
    pares = [[Paragraph(f'<b>{etiqueta}</b><br/>{_esc(valor or "Sin registrar")}', dato)
              for etiqueta, valor in ((a,b),(c,d))] for a,b,c,d in campos]
    historia.append(Table(pares, colWidths=[ancho*.50]*2, style=[
        ('VALIGN',(0,0),(-1,-1),'TOP'), ('LEFTPADDING',(0,0),(-1,-1),0),
        ('TOPPADDING',(0,0),(-1,-1),1), ('BOTTOMPADDING',(0,0),(-1,-1),2)]))
    historia.append(Paragraph('II. Resultados de la migración', seccion))
    nuevas = actualizadas = 'Sin desglose'
    if lote.resultados is not None:
        actualizadas = sum(f['estado'] == 'Convertida' and any(m.startswith('Ficha actualizada.')
                           for m in f['motivos']) for f in lote.resultados)
        nuevas = lote.correctos - actualizadas
    conceptos = [
        ('Registros disponibles en el archivo de origen', lote.total_recibidos),
        ('Registros seleccionados para la migración', lote.total_objetivo),
        ('Registros procesados', lote.procesados), ('Registros convertidos por primera vez', nuevas),
        ('Registros existentes actualizados', actualizadas), ('Registros existentes omitidos', lote.omitidos),
        ('Registros rechazados', lote.errores), ('Registros pendientes', lote.pendientes),
        ('Ejemplares registrados', lote.ejemplares)]
    resultados = [['Concepto', 'Cantidad']] + [[nombre, f'{n:,}' if isinstance(n, int) else n]
                                               for nombre,n in conceptos]
    historia.append(Table(resultados, colWidths=[ancho*.77, ancho*.23], repeatRows=1, style=[
        ('FONT',(0,0),(-1,-1),'Times-Roman',10,11), ('FONTNAME',(0,0),(-1,0),'Times-Bold'),
        ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#f2eded')), ('ALIGN',(1,0),(1,-1),'RIGHT'),
        ('LINEBELOW',(0,0),(-1,0),0.7,guinda), ('LINEBELOW',(0,1),(-1,-1),0.25,borde),
        ('TOPPADDING',(0,0),(-1,-1),1.2), ('BOTTOMPADDING',(0,0),(-1,-1),1.2)]))
    if lote.resultados is None:
        historia.append(Paragraph(f'El historial registra {lote.correctos:,} conversiones y actualizaciones en conjunto.', cuerpo))
    resumen = (f'Fichas revisadas según MARC21: {sum(estados.values()):,}. '
               f'Válidas: {estados["Válida"]:,}. Con advertencias bibliográficas: {estados["Con advertencias"]:,}. '
               f'Con errores de validación que requieren atención: {estados["Con errores"]:,}. '
               f'Propuestas aprobadas y aplicadas: {decisiones["APROBADA"]:,}. Rechazadas: {decisiones["RECHAZADA"]:,}.')
    if lote.errores:
        resumen += f' Durante la migración se rechazaron {lote.errores:,} registros.'
    historia.extend([Paragraph('III. Resultado de la revisión bibliográfica', seccion), Paragraph(resumen, cuerpo),
                     Paragraph('IV. Constancia del proceso', seccion),
                     Paragraph('Se expide la presente constancia como respaldo de la operación realizada mediante '
                               'NexoMARC, para fines de control, seguimiento y archivo administrativo de la biblioteca.', cuerpo)])
    firmas = Table([['Responsable de la migración', '', 'Responsable de la biblioteca']],
                   colWidths=[ancho*.46, ancho*.08, ancho*.46], style=[
                       ('FONT',(0,0),(-1,-1),'Times-Roman',10), ('ALIGN',(0,0),(-1,-1),'CENTER'),
                       ('LINEABOVE',(0,0),(0,0),0.65, colors.black), ('LINEABOVE',(2,0),(2,0),0.65, colors.black)])
    historia.append(KeepTogether([Paragraph('V. Firmas', seccion), Spacer(1, 14*mm), firmas]))

    def pie(canvas, documento):
        """Dibuja la numeración de las páginas de la constancia."""
        canvas.saveState()
        canvas.setStrokeColor(borde)
        canvas.line(doc.leftMargin, 15*mm, letter[0]-doc.rightMargin, 15*mm)
        canvas.setFont('Times-Roman', 8)
        canvas.drawString(doc.leftMargin, 11*mm, f'NexoMARC   ·   {lote.id}')
        canvas.drawRightString(letter[0]-doc.rightMargin, 11*mm, f'Emisión {emitida}   ·   Página {documento.page}')
        canvas.restoreState()
    doc.build(historia, onFirstPage=pie, onLaterPages=pie)
