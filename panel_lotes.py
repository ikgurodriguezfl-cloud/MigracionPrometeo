"""Panel Tkinter del sprint 2, integrado en el Notebook de MigracionApp."""
from collections import defaultdict, deque

from dataclasses import asdict
from datetime import date, datetime, timedelta
import csv
import html
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import webbrowser
from xml.sax import SAXException
from xml.etree import ElementTree
from pymarc import Field, JSONReader, MARCReader, Record, Subfield, parse_xml_to_array
from marc_converter import MarcConverter
from mysql_writer import MySQLWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.platypus.doctemplate import LayoutError
from avisos import AvisoUsuario, comprobar_propuestas_resueltas, mensaje_error
from validacion_marc import (ERROR as ERROR_MARC, estado_ficha, es_repetible, fuente_catalogacion_008, inspeccionar_copias,
                             validar_ficha)

from informe_revision import generar_html, generar_pdf
from mensajes_revision import mensaje_actual, observacion_guardada, texto_revision
from lotes import ESTADOS, ETAPAS, lotes_de_ejemplo
from ui_kit import (
    area_desplazable, mostrar_seccion,
    FONDO, SUPERFICIE, SUPERFICIE_ALT, TEXTO, TEXTO_SECUNDARIO, TEXTO_MUTADO, TEXTO_INVERSO,
    PRIMARIO, PRIMARIO_HOVER, PRIMARIO_SUAVE, TEXTO_PRIMARIO,
    TEXTO_PRIMARIO_HOVER, FONDO_SELECCION, TEXTO_SELECCION,
    BORDE, BORDE_ENFOQUE,
    FONDO_CAMPO_TEXTO, TEXTO_ESTADO_PENDIENTE, TEXTO_ESTADO_ESPERA,
    EXITO, EXITO_SUAVE, ADVERTENCIA, ADVERTENCIA_SUAVE, ERROR, ERROR_SUAVE, INFO, INFO_SUAVE,
    FUENTE, FUENTE_MONO,
    TAM_TITULO_PAGINA, TAM_TARJETA_TITULO,
    TAM_CAMPO_ETIQUETA, TAM_CAMPO_ENTRADA, TAM_CUERPO, TAM_BOTON,
    TAM_TABLA_ENCABEZADO, TAM_TABLA_CUERPO, TAM_METRICA_VALOR, TAM_METRICA_ETIQUETA,
    ESPACIO_XS, ESPACIO_S, ESPACIO_M, ESPACIO_L, ESPACIO_XL,
    instalar_estilos, tarjeta, seccion_tarjeta, encabezado_pagina, badge_estado,
    separador, animar_valor, crear_icono, colorear_icono,
    COLORES_ESTADO_LOTE,
)


def _celda_csv(valor):
    if isinstance(valor, str) and valor.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + valor
    return valor


def texto_incidencias_lote(lote, anteriores=None, mostrar_advertencias=False):
    """Presenta una muestra de incidencias agrupadas por su causa."""
    bloqueos = lote.bloqueos_marc
    ejemplos = []
    if bloqueos is None and anteriores is not None:
        bloqueos, ejemplos = anteriores
    conteo = f'{bloqueos:,}' if bloqueos is not None else 'sin conteo registrado'
    lineas = [f'No guardadas: {lote.errores:,} · Guardadas con errores por corregir: {conteo}.',
              'Revisa las fichas y confirma la revisión antes de descargarlas. Las advertencias no detienen el proceso.']
    if ejemplos:
        lineas.extend(['', *ejemplos])
    grupos = defaultdict(list)
    ocultas = 0
    total = 0
    for item in lote.incidencias:
        ficha, _, campo = item['referencia'].partition(' · ')
        mensaje = item['mensaje']
        original = f'{campo}: {mensaje}'
        explicacion = observacion_guardada(original)
        if explicacion is None:
            continue
        total += 1
        if campo and not mensaje.startswith(('Error · ', 'Error de estructura.')) and not mostrar_advertencias:
            ocultas += 1
        else:
            if campo and explicacion != original:
                grupos['', explicacion].append(ficha)
            else:
                grupos[campo, mensaje].append(ficha)
    if ocultas:
        lineas.append(f'Activa «Mostrar advertencias» para ver {ocultas} avisos de la muestra agrupados por motivo.')
    if grupos:
        lineas.extend(['', f'Incidencias visibles en la muestra: {total - ocultas} de {total}.'])
    for (campo, motivo), referencias in grupos.items():
        ejemplos_fichas = ', '.join(dict.fromkeys(referencias[:3]))
        if len(referencias) > 3:
            ejemplos_fichas += ', …'
        lineas.append(f'{len(referencias)} × {campo + " · " if campo else ""}{motivo}\n   {ejemplos_fichas}')
    return '\n'.join(lineas)


def escribir_reporte_lote(ruta, lote, demostracion=False, revision=None):
    """Escribe PDF, HTML, CSV o JSON mediante reemplazo atómico."""
    ruta = Path(ruta)
    filas = lote.resultados
    traza_completa = filas is not None
    if filas is None:
        filas = [
            {'id': ficha, 'referencia': f'Ficha {ficha}', 'estado': 'Convertida',
             'titulo': '', 'motivos': []}
            for ficha in lote.fichas_correctas
        ]
    temporal = None
    try:
        if ruta.suffix.lower() == '.pdf':
            with NamedTemporaryFile(dir=ruta.parent, delete=False) as archivo:
                temporal = archivo.name
            if demostracion:
                raise AvisoUsuario('La constancia requiere una revisión confirmada de un lote real.')
            generar_pdf(temporal, lote, revision)
            os.replace(temporal, ruta)
            return
        es_csv = ruta.suffix.lower() == '.csv'
        es_html = ruta.suffix.lower() in ('.html', '.htm')
        with NamedTemporaryFile('w', encoding='utf-8-sig' if es_csv else 'utf-8',
                                newline='', dir=ruta.parent, delete=False) as archivo:
            temporal = archivo.name
            if es_csv:
                metadatos = {
                    'lote': lote.id, 'numero_coleccion': lote.numero_coleccion, 'origen': os.path.basename(lote.fuente),
                    'lote_anterior': lote.lote_origen, 'usuario': lote.usuario or 'Sin registrar',
                    'fecha_ejecucion': lote.iniciado_en, 'creado_en': lote.creado_en,
                    'actualizado_en': lote.actualizado_en, 'estado_lote': ESTADOS[lote.estado],
                    'version_mapeo': lote.version_mapeo,
                    'recibidos': lote.total_recibidos, 'objetivo': lote.total_objetivo,
                    'convertidas': lote.correctos, 'omitidas': lote.omitidos,
                    'rechazadas': lote.errores, 'pendientes': lote.pendientes,
                    'bloqueos_marc_al_migrar': lote.bloqueos_marc,
                    'fuera_del_alcance': lote.total_recibidos - lote.total_objetivo,
                    'ejemplares': lote.ejemplares, 'trazabilidad_completa': 'Sí' if traza_completa else 'No',
                    'demostracion': 'Sí' if demostracion else 'No',
                }
                columnas = ('ficha_access', 'referencia', 'estado_ficha', 'titulo', 'motivos')
                escritor = csv.writer(archivo)
                escritor.writerow((*metadatos, *columnas))
                datos_lote = [_celda_csv(valor) for valor in metadatos.values()]
                for fila in filas or [None]:
                    valores = (fila['id'], fila['referencia'], fila['estado'],
                               fila['titulo'], ' | '.join(fila['motivos'])) if fila else ('',) * len(columnas)
                    escritor.writerow((*datos_lote, *map(_celda_csv, valores)))
            elif es_html:
                archivo.write(generar_html(
                    lote, demostracion, filas, traza_completa, revision,
                ))
            else:
                json.dump({
                    'demostracion': demostracion, 'lote': asdict(lote),
                    'procesados': lote.procesados, 'pendientes': lote.pendientes,
                    'fuera_del_alcance': lote.total_recibidos - lote.total_objetivo,
                    'progreso': lote.progreso, 'trazabilidad_completa': traza_completa,
                }, archivo, ensure_ascii=False, indent=2)
        os.replace(temporal, ruta)
    finally:
        if temporal and os.path.exists(temporal):
            os.unlink(temporal)


def resumir_lotes(lotes):
    """Agrega conteos del historial para los indicadores del panel."""
    por_estado = {estado: 0 for estado in ESTADOS}
    for lote in lotes:
        por_estado[lote.estado] += 1
    return {
        'total_lotes': len(lotes),
        'fichas_correctas': sum(lote.correctos for lote in lotes),
        'ejemplares': sum(lote.ejemplares for lote in lotes),
        'requieren_revision': por_estado['con_incidencias'] + por_estado['detenido'],
        'por_estado': por_estado,
    }


def _clave_fecha_actividad(fecha):
    return (
        fecha.year, fecha.month, fecha.day, fecha.hour,
        fecha.minute, fecha.second, fecha.microsecond,
    )


def datos_reporte_actividad_mensual(lotes, anio, mes):
    """Selecciona la actividad del mes y reúne sus totales."""
    if type(anio) is not int or not 1 <= anio <= 9999:
        raise ValueError('El año del reporte no es válido.')
    if type(mes) is not int or not 1 <= mes <= 12:
        raise ValueError('El mes del reporte no es válido.')

    eventos = []
    lotes_por_id = {}
    eventos_por_lote = {}
    ultima_actividad_por_lote = {}
    for lote in lotes:
        for evento in lote.actividad:
            try:
                fecha = datetime.fromisoformat(evento['fecha'])
                mensaje = evento['mensaje']
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    f'El historial de actividad del lote {lote.id} contiene un evento inválido.',
                ) from exc
            if not isinstance(mensaje, str):
                raise ValueError(
                    f'El historial de actividad del lote {lote.id} contiene un mensaje inválido.',
                )
            if fecha.year == anio and fecha.month == mes:
                eventos.append((fecha, lote, mensaje))
                lotes_por_id[lote.id] = lote
                eventos_por_lote[lote.id] = eventos_por_lote.get(lote.id, 0) + 1
                clave_fecha = _clave_fecha_actividad(fecha)
                ultima_actividad_por_lote[lote.id] = max(
                    clave_fecha,
                    ultima_actividad_por_lote.get(lote.id, clave_fecha),
                )

    eventos.sort(
        key=lambda elemento: (
            _clave_fecha_actividad(elemento[0]), elemento[1].id,
        ),
    )
    lotes_incluidos = sorted(
        lotes_por_id.values(),
        key=lambda lote: ultima_actividad_por_lote[lote.id],
        reverse=True,
    )
    return {
        'lotes': lotes_incluidos,
        'eventos': eventos,
        'eventos_por_lote': eventos_por_lote,
        'resumen': {
            'lotes': len(lotes_incluidos),
            'eventos': len(eventos),
            'convertidas': sum(lote.correctos for lote in lotes_incluidos),
            'incidencias': sum(len(lote.incidencias) for lote in lotes_incluidos),
            'ejemplares': sum(lote.ejemplares for lote in lotes_incluidos),
        },
    }


def _texto_para_pdf(valor):
    texto = str(valor).replace('\r\n', '\n').replace('\r', '\n')
    texto = texto.encode('cp1252', 'replace').decode('cp1252')
    texto = ''.join(
        caracter for caracter in texto
        if caracter in '\n\t' or ord(caracter) >= 32
    )
    return html.escape(texto).replace('\n', '<br/>')


def crear_reporte_actividad_mensual_pdf(ruta, lotes, anio, mes):
    """Genera el PDF de actividad para el período solicitado."""
    datos = datos_reporte_actividad_mensual(lotes, anio, mes)
    if not datos['eventos']:
        raise ValueError('No hay actividad registrada en el mes seleccionado.')

    meses = (
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
        'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
    )
    periodo = f'{meses[mes - 1].capitalize()} {anio}'
    resumen = datos['resumen']
    estilos_base = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle(
        'TituloReporteActividad', parent=estilos_base['Title'],
        fontName='Helvetica-Bold', fontSize=20, leading=24,
        textColor=colors.HexColor(TEXTO_PRIMARIO), alignment=0,
        spaceAfter=5,
    )
    estilo_periodo = ParagraphStyle(
        'PeriodoReporteActividad', parent=estilos_base['Normal'],
        fontName='Helvetica', fontSize=10, leading=14,
        textColor=colors.HexColor(TEXTO_SECUNDARIO), spaceAfter=12,
    )
    estilo_seccion = ParagraphStyle(
        'SeccionReporteActividad', parent=estilos_base['Heading2'],
        fontName='Helvetica-Bold', fontSize=12, leading=15,
        textColor=colors.HexColor(TEXTO_PRIMARIO),
        spaceBefore=12, spaceAfter=7,
    )
    estilo_celda = ParagraphStyle(
        'CeldaReporteActividad', parent=estilos_base['BodyText'],
        fontName='Helvetica', fontSize=7.5, leading=9.5,
        textColor=colors.HexColor(TEXTO),
        splitLongWords=1,
    )
    estilo_celda_centrada = ParagraphStyle(
        'CeldaCentradaReporteActividad', parent=estilo_celda,
        alignment=1,
    )
    estilo_nota = ParagraphStyle(
        'NotaReporteActividad', parent=estilos_base['Normal'],
        fontName='Helvetica-Oblique', fontSize=8, leading=10,
        textColor=colors.HexColor(TEXTO_MUTADO), spaceAfter=6,
    )
    ancho_util = A4[0] - 32 * mm
    tarjetas = (
        ('Lotes con actividad', resumen['lotes']),
        ('Eventos del mes', resumen['eventos']),
        ('Fichas convertidas*', resumen['convertidas']),
        ('Incidencias actuales*', resumen['incidencias']),
    )
    contenido_tarjetas = [[
        Paragraph(
            f'<font color="{PRIMARIO}" size="17"><b>{valor:,}</b></font>'
            f'<br/><font color="{TEXTO_SECUNDARIO}" size="7.5">{_texto_para_pdf(titulo)}</font>',
            estilo_celda_centrada,
        )
        for titulo, valor in tarjetas
    ]]
    tabla_tarjetas = Table(
        contenido_tarjetas,
        colWidths=[ancho_util / 4] * 4,
        hAlign='LEFT',
    )
    tabla_tarjetas.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(SUPERFICIE)),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor(BORDE)),
        ('INNERGRID', (0, 0), (-1, -1), 0.6, colors.HexColor(BORDE)),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 9),
        ('RIGHTPADDING', (0, 0), (-1, -1), 9),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ]))

    filas_lotes = [[
        'Lote y origen', 'Estado actual', 'Avance', 'Convertidas',
        'Omitidas', 'Rechazadas', 'Ejemplares', 'Eventos',
    ]]
    for lote in datos['lotes']:
        filas_lotes.append([
            Paragraph(
                f'<b>{_texto_para_pdf(lote.id)}</b><br/>'
                f'{_texto_para_pdf(os.path.basename(lote.fuente))}',
                estilo_celda,
            ),
            Paragraph(_texto_para_pdf(ESTADOS[lote.estado]), estilo_celda),
            Paragraph(f'{lote.progreso:g}%', estilo_celda_centrada),
            Paragraph(f'{lote.correctos:,}', estilo_celda_centrada),
            Paragraph(f'{lote.omitidos:,}', estilo_celda_centrada),
            Paragraph(f'{lote.errores:,}', estilo_celda_centrada),
            Paragraph(f'{lote.ejemplares:,}', estilo_celda_centrada),
            Paragraph(
                f"{datos['eventos_por_lote'][lote.id]:,}",
                estilo_celda_centrada,
            ),
        ])
    tabla_lotes = Table(
        filas_lotes,
        colWidths=[ancho * mm for ancho in (56, 24, 14, 18, 15, 15, 18, 18)],
        repeatRows=1,
        hAlign='LEFT',
    )
    tabla_lotes.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(SUPERFICIE_ALT)),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor(TEXTO_SECUNDARIO)),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 7),
        ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor(BORDE)),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))

    filas_eventos = [['Fecha y hora', 'Lote y origen', 'Actividad']]
    for fecha, lote, mensaje in datos['eventos']:
        filas_eventos.append([
            Paragraph(_texto_para_pdf(fecha.strftime('%d/%m/%Y %H:%M')), estilo_celda),
            Paragraph(
                f'<b>{_texto_para_pdf(lote.id)}</b><br/>'
                f'{_texto_para_pdf(os.path.basename(lote.fuente))}',
                estilo_celda,
            ),
            Paragraph(_texto_para_pdf(mensaje), estilo_celda),
        ])
    tabla_eventos = Table(
        filas_eventos,
        colWidths=[28 * mm, 55 * mm, ancho_util - 83 * mm],
        repeatRows=1,
        hAlign='LEFT',
    )
    tabla_eventos.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(SUPERFICIE_ALT)),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor(TEXTO_SECUNDARIO)),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 8),
        ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor(BORDE)),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))

    salida = Path(ruta)
    temporal = None
    try:
        with NamedTemporaryFile(
            prefix=f'.{salida.stem}_', suffix='.tmp',
            dir=salida.parent, delete=False,
        ) as archivo:
            temporal = Path(archivo.name)
        documento = SimpleDocTemplate(
            str(temporal), pagesize=A4,
            rightMargin=16 * mm, leftMargin=16 * mm,
            topMargin=17 * mm, bottomMargin=18 * mm,
            title=f'Reporte de actividad · {periodo}',
            author='NexoMARC',
        )

        def pie_pagina(lienzo, pagina):
            lienzo.saveState()
            lienzo.setStrokeColor(colors.HexColor(BORDE))
            lienzo.line(16 * mm, 13 * mm, A4[0] - 16 * mm, 13 * mm)
            lienzo.setFont('Helvetica', 7.5)
            lienzo.setFillColor(colors.HexColor(TEXTO_MUTADO))
            lienzo.drawString(
                16 * mm, 8 * mm,
                f'NexoMARC · Actividad de lotes · {periodo}',
            )
            lienzo.drawRightString(
                A4[0] - 16 * mm, 8 * mm, f'Página {pagina.page}',
            )
            lienzo.restoreState()

        historia = [
            Paragraph('Reporte mensual de actividad', estilo_titulo),
            Paragraph(
                f'Periodo: {periodo} · Generado: {datetime.now().strftime("%d/%m/%Y %H:%M")}',
                estilo_periodo,
            ),
            tabla_tarjetas,
            Spacer(1, 5 * mm),
            Paragraph(
                '* Las fichas convertidas e incidencias representan el estado actual de los lotes al generar este reporte.',
                estilo_nota,
            ),
            Paragraph('Lotes incluidos', estilo_seccion),
            tabla_lotes,
            Spacer(1, 3 * mm),
            Paragraph('Registro de actividad del mes', estilo_seccion),
            Paragraph(
                'Se muestran los eventos registrados durante el periodo, en orden cronológico.',
                estilo_nota,
            ),
            tabla_eventos,
        ]
        documento.build(
            historia, onFirstPage=pie_pagina, onLaterPages=pie_pagina,
        )
        os.replace(temporal, salida)
        temporal = None
    finally:
        if temporal and temporal.exists():
            temporal.unlink()


def filtrar_lotes(lotes, estado='Todos', periodo='Todo el historial',
                  orden='Más recientes', hoy=None):
    """Aplica los criterios de estado, período y orden al historial."""
    estados_validos = ('Todos', *ESTADOS.values())
    if estado not in estados_validos:
        raise ValueError(f'Estado de historial no reconocido: {estado}')
    resultado = [
        lote for lote in lotes
        if estado == 'Todos' or ESTADOS[lote.estado] == estado
    ]
    fecha_hoy = hoy or date.today()
    if periodo != 'Todo el historial':
        if periodo == 'Últimos 7 días':
            desde = fecha_hoy - timedelta(days=6)
        elif periodo == 'Últimos 30 días':
            desde = fecha_hoy - timedelta(days=29)
        elif periodo == 'Este año':
            desde = date(fecha_hoy.year, 1, 1)
        else:
            raise ValueError(f'Periodo de historial no reconocido: {periodo}')
        resultado = [
            lote for lote in resultado
            if datetime.fromisoformat(lote.creado_en).date() >= desde
        ]
    ordenes = {
        'Más recientes': lambda lote: datetime.fromisoformat(lote.creado_en),
        'Más antiguos': lambda lote: datetime.fromisoformat(lote.creado_en),
        'Más errores': lambda lote: (
            lote.errores, datetime.fromisoformat(lote.creado_en),
        ),
        'Mayor avance': lambda lote: (
            lote.progreso, datetime.fromisoformat(lote.creado_en),
        ),
    }
    if orden not in ordenes:
        raise ValueError(f'Orden de historial no reconocido: {orden}')
    return sorted(
        resultado,
        key=ordenes[orden],
        reverse=orden != 'Más antiguos',
    )


def datos_grafico(lotes, resumen, tipo):
    """Prepara las series de datos para el gráfico seleccionado."""
    if tipo == 'Estado de los lotes':
        return (
            'Cantidad de migraciones por estado',
            [ESTADOS[estado] for estado in ESTADOS],
            [resumen['por_estado'][estado] for estado in ESTADOS],
            [TEXTO_ESTADO_PENDIENTE, PRIMARIO, EXITO, ADVERTENCIA, ERROR],
        )
    if tipo == 'Resultado de fichas':
        return (
            'Fichas agrupadas por resultado',
            ['Convertidas', 'Omitidas', 'Rechazadas', 'Pendientes'],
            [
                sum(lote.correctos for lote in lotes),
                sum(lote.omitidos for lote in lotes),
                sum(lote.errores for lote in lotes),
                sum(lote.pendientes for lote in lotes),
            ],
            [EXITO, INFO, ERROR, TEXTO_ESTADO_PENDIENTE],
        )
    if tipo == 'Fichas correctas por lote':
        tipo = 'Fichas convertidas por lote'
    if tipo not in ('Fichas convertidas por lote', 'Ejemplares por lote'):
        raise ValueError(f'Tipo de gráfico no reconocido: {tipo}')
    clave = 'correctos' if tipo == 'Fichas convertidas por lote' else 'ejemplares'
    titulo = 'Fichas convertidas por lote' if clave == 'correctos' else 'Ejemplares por lote'
    lotes_destacados = sorted(
        lotes,
        key=lambda lote: (
            getattr(lote, clave), datetime.fromisoformat(lote.actualizado_en),
        ),
        reverse=True,
    )[:10]
    return (
        titulo,
        [f'{lote.id} · {os.path.basename(lote.fuente)}' for lote in lotes_destacados],
        [getattr(lote, clave) for lote in lotes_destacados],
        [PRIMARIO] * len(lotes_destacados),
    )


def campos_desde_marcxml(contenido):
    """Extrae los campos MARCXML y los prepara para la vista."""
    if not contenido:
        raise ValueError('El registro no contiene MARCXML.')
    try:
        raiz = ElementTree.fromstring(contenido)
    except (ElementTree.ParseError, TypeError) as exc:
        raise ValueError(f'El registro contiene MARCXML inválido: {exc}') from exc

    registros = [raiz] if raiz.tag.rsplit('}', 1)[-1] == 'record' else [
        elemento for elemento in raiz.iter()
        if elemento.tag.rsplit('}', 1)[-1] == 'record'
    ]
    if not registros:
        raise ValueError('El MARCXML no contiene un elemento record.')

    campos = []
    for elemento in registros[0]:
        nombre = elemento.tag.rsplit('}', 1)[-1]
        if nombre == 'leader':
            campos.append({
                'etiqueta': 'LDR', 'indicadores': '',
                'contenido': (elemento.text or '').strip(),
                'valor': elemento.text or '',
            })
        elif nombre == 'controlfield':
            campos.append({
                'etiqueta': elemento.attrib.get('tag', ''),
                'indicadores': '',
                'contenido': (elemento.text or '').strip(),
                'valor': elemento.text or '',
            })
        elif nombre == 'datafield':
            subcampos = tuple(
                (subcampo.get('code', ''), subcampo.text or '')
                for subcampo in elemento
                if subcampo.tag.rsplit('}', 1)[-1] == 'subfield'
            )
            campos.append({
                'etiqueta': elemento.attrib.get('tag', ''),
                'indicadores': ''.join(
                    elemento.attrib.get(clave, ' ').strip() or '#'
                    for clave in ('ind1', 'ind2')
                ),
                'contenido': '  |  '.join(f'${codigo} {valor}'.strip() for codigo, valor in subcampos),
                'valor': subcampos,
            })
    if not campos:
        raise ValueError('El registro MARCXML no contiene campos para mostrar.')
    return campos


def campos_desde_iso2709(contenido):
    """Extrae los campos de la copia binaria para consulta."""
    if not contenido:
        raise ValueError('El registro no contiene MARC ISO2709 para recuperación.')
    try:
        registros = iter(MARCReader(BytesIO(contenido), to_unicode=True))
        registro = next(registros, None)
    except Exception as exc:
        raise ValueError(f'No se pudo leer el registro MARC ISO2709: {exc}') from exc
    if registro is None:
        raise ValueError('El registro MARC ISO2709 está vacío o no es válido.')

    campos = [{
        'etiqueta': 'LDR', 'indicadores': '',
        'contenido': str(registro.leader).strip(),
        'valor': str(registro.leader),
    }]
    for campo in registro.fields:
        if campo.is_control_field():
            campos.append({
                'etiqueta': campo.tag, 'indicadores': '',
                'contenido': campo.data or '',
                'valor': campo.data or '',
            })
        else:
            subcampos = tuple(
                (subcampo.code, subcampo.value or '') for subcampo in campo.subfields
            )
            campos.append({
                'etiqueta': campo.tag,
                'indicadores': ''.join(
                    indicador.strip() or '#' for indicador in campo.indicators
                ),
                'contenido': '  |  '.join(f'${codigo} {valor}'.strip() for codigo, valor in subcampos),
                'valor': subcampos,
            })
    return campos


def campos_para_revision(registro):
    """Obtiene los campos a mostrar y recurre a la copia disponible si hace falta."""
    try:
        return campos_desde_marcxml(registro.get('marca_marcxml')), ''
    except ValueError as error_xml:
        # ISO2709 permite revisar el registro aunque la copia MARCXML esté dañada.
        try:
            campos = campos_desde_iso2709(registro.get('marca_iso2709'))
        except ValueError as error_iso:
            raise ValueError(
                f'{error_xml} Tampoco se pudo recuperar el registro desde '
                f'ISO2709: {error_iso}'
            ) from error_iso
        return campos, (
            'Aviso: no se pudo leer la copia principal de la ficha. '
            'Se muestran los datos recuperados desde la copia de respaldo.'
        )


def cambios_propuesta(actuales, propuestos):
    """Marca las diferencias y empareja primero las ocurrencias idénticas."""
    def clave(campo):
        etiqueta = campo['etiqueta']
        valor = campo['valor']
        if etiqueta == 'LDR' and len(valor) == 24:
            # Longitud y dirección base se recalculan al guardar ISO2709.
            valor = valor[5:12] + valor[17:]
        return etiqueta, campo['indicadores'], valor

    por_valor = defaultdict(deque)
    for indice, campo in enumerate(actuales):
        por_valor[clave(campo)].append(indice)

    cambios_actuales = ['Eliminado'] * len(actuales)
    cambios_propuestos = ['Agregado'] * len(propuestos)
    for indice, campo in enumerate(propuestos):
        coincidencias = por_valor.get(clave(campo))
        if coincidencias:
            cambios_actuales[coincidencias.popleft()] = ''
            cambios_propuestos[indice] = ''

    por_etiqueta = defaultdict(deque)
    for indice, (campo, cambio) in enumerate(zip(actuales, cambios_actuales)):
        if cambio == 'Eliminado':
            por_etiqueta[campo['etiqueta']].append(indice)
    for indice, (campo, cambio) in enumerate(zip(propuestos, cambios_propuestos)):
        pendientes = por_etiqueta.get(campo['etiqueta'])
        if cambio == 'Agregado' and pendientes:
            cambios_actuales[pendientes.popleft()] = 'Modificado'
            cambios_propuestos[indice] = 'Modificado'

    return cambios_actuales, cambios_propuestos


def ejemplares_desde_registro_marc(registro):
    """Recupera información de ejemplares a partir de sus campos MARC."""
    try:
        record = record_desde_iso2709(registro.get('marca_iso2709'))
    except ValueError as error_iso:
        try:
            registros = parse_xml_to_array(
                StringIO(registro.get('marca_marcxml') or ''), strict=True,
            )
        except (ValueError, TypeError, UnicodeError, SAXException) as error_xml:
            raise ValueError(
                f'No se pudieron leer ejemplares desde MARCXML ni ISO2709: '
                f'{error_xml}; {error_iso}'
            ) from error_xml
        if len(registros) != 1:
            raise ValueError(
                'El MARCXML no contiene exactamente un registro para recuperar ejemplares.'
            )
        record = registros[0]

    def primer_subcampo(campo, codigo):
        valores = campo.get_subfields(codigo)
        return valores[0] if valores else None

    resultado = []
    for campo in record.get_fields('952'):
        homebranch = primer_subcampo(campo, 'a')
        holdingbranch = primer_subcampo(campo, 'b')
        sucursal = ' / '.join(
            valor for valor in (homebranch, holdingbranch) if valor
        )
        resultado.append({
            'num_adqui': primer_subcampo(campo, 'p') or '—',
            'biblioteca': '—',
            'branch_koha': sucursal or '—',
            'volumen': primer_subcampo(campo, 'h') or primer_subcampo(campo, 'c') or '—',
            'ejemplar': primer_subcampo(campo, 't') or '—',
            'tomo': '—',
            'accesible': primer_subcampo(campo, 'x') or primer_subcampo(campo, 'z') or '—',
            'fecha_ingreso': primer_subcampo(campo, 'd') or '—',
            'signatura': primer_subcampo(campo, 'o') or '—',
        })
    return resultado


def record_desde_iso2709(contenido):
    """Carga el registro binario para la edición."""
    if not contenido:
        raise ValueError('El registro no contiene MARC ISO2709 para editar.')
    try:
        record = next(iter(MARCReader(BytesIO(contenido), to_unicode=True)), None)
    except Exception as exc:
        raise ValueError(f'No se pudo leer el registro MARC: {exc}') from exc
    if record is None:
        raise ValueError('El registro ISO2709 está vacío o no es válido.')
    return record


def record_para_edicion(registro):
    """Recupera la representación MARC que puede abrirse en el editor."""
    if registro.get('borrador_marc'):
        return next(iter(JSONReader(StringIO(registro['borrador_marc'])))), 'Borrador recuperado de la migración. Corrige los campos indicados.'
    errores = []
    try:
        iso = record_desde_iso2709(registro.get('marca_iso2709'))
        if registro.get('marca_marcxml'):
            try:
                copias = parse_xml_to_array(StringIO(registro['marca_marcxml']), strict=True)
                if len(copias) == 1 and copias[0].as_dict() != iso.as_dict():
                    return copias[0], 'Las versiones guardadas de la ficha son distintas. Compara los datos que estás editando con el respaldo original.'
            except (SAXException, ValueError, TypeError, UnicodeError):
                pass
        return iso, ''
    except ValueError as exc:
        errores.append(f'ISO2709: {exc}')

    try:
        registros = parse_xml_to_array(
            StringIO(registro.get('marca_marcxml') or ''), strict=True,
        )
        if len(registros) != 1:
            raise ValueError('El MARCXML no contiene exactamente un registro.')
        return registros[0], (
            'Una versión guardada de la ficha no se pudo leer. Los campos se recuperaron de otra copia; revísalos antes de guardar.'
        )
    except (ValueError, TypeError, UnicodeError, SAXException) as exc:
        errores.append(f'MARCXML: {exc}')

    record = Record(force_utf8=True)
    record.leader = '00000nam a2200000 i 4500'
    return record, (
        'Aviso: no se pudo recuperar ninguna copia del registro. Se abrió '
        'una ficha vacía. Completa los campos obligatorios con los datos del respaldo original.'
    )


def incidencias_revision(registro, perfil):
    """Vuelve a validar las copias actuales para mostrar el estado vigente."""
    _, issues = inspeccionar_copias(registro.get('marca_marcxml'), registro.get('marca_iso2709'),
                                    perfil, registro.get('duplicado'))
    if registro.get('borrador_marc'):
        borrador, _ = record_para_edicion(registro)
        issues.extend(validar_ficha(borrador, perfil))
    return issues


def texto_subcampos(campo):
    """Serializa los subcampos para el formulario de edición."""
    def escapar(valor):
        return valor.replace('\\', '\\\\').replace('|', '\\|')
    return ' | '.join(f'${sf.code} {escapar(sf.value)}' for sf in campo.subfields)


def parsear_subcampos(texto):
    """Interpreta la entrada del editor y respeta los separadores escapados."""
    partes = []
    actual = []
    chars = iter(texto)
    for char in chars:
        if char == '\\':
            siguiente = next(chars, '')
            if siguiente not in ('|', '\\'):
                actual.append('\\')
            actual.append(siguiente)
        elif char == '|':
            partes.append(''.join(actual))
            actual = []
        else:
            actual.append(char)
    partes.append(''.join(actual))
    resultado = []
    for parte in partes:
        coincidencia = re.fullmatch(r'\$([a-z0-9])\s+(.+)', parte.strip(), re.DOTALL)
        if not coincidencia:
            raise AvisoUsuario('Escribe el código y el contenido de cada parte, por ejemplo: «$a Título | $b Subtítulo».')
        resultado.append(Subfield(coincidencia[1], coincidencia[2]))
    return resultado


def campo_desde_editor(tag, indicadores, contenido):
    """Construye un campo PyMARC a partir del formulario."""
    tag = tag.strip()
    if not re.fullmatch(r'[0-9]{3}', tag):
        raise AvisoUsuario('Escribe un número de campo de tres dígitos, por ejemplo: 245.')
    if tag < '010':
        if not contenido.strip():
            raise AvisoUsuario(f'Completa el contenido del campo {tag}.')
        if indicadores.strip():
            raise AvisoUsuario('Deja vacía la casilla de indicadores para los campos del 001 al 009.')
        return Field(tag=tag, data=contenido)
    indicadores = indicadores.replace('#', ' ')
    if len(indicadores) != 2 or any(ord(char) < 32 for char in indicadores):
        raise AvisoUsuario('Escribe los dos indicadores del campo. Usa un espacio o # cuando no tenga valor.')
    return Field(
        tag=tag, indicators=list(indicadores),
        subfields=parsear_subcampos(contenido),
    )


def serializar_registro(record, perfil=None):
    """Comprueba la propuesta y devuelve sus dos representaciones MARC."""
    errores = [i.texto() for i in validar_ficha(record, perfil) if i.gravedad == ERROR_MARC]
    if errores:
        raise ValueError('\n'.join(errores))
    xml = MarcConverter().record_a_marcxml(record)
    iso2709 = record.as_marc()
    MySQLWriter._validar_registro_propuesto(xml, iso2709, perfil)
    return xml, iso2709


class PanelLotes(ttk.Frame):
    """Presenta el historial, los resultados y las herramientas de revisión."""

    def __init__(self, parent, listar, politica, iniciar, exportar, revisar,
                 proponer, listar_propuestas, resolver_propuesta,
                 listar_observaciones, registrar_observacion,
                 conexiones, detener, reprocesar, obtener, publicar, framework=None,
                 posicion_convertida=None, bloqueos_anteriores=None,
                 confirmar_revision=None, descargar_informe=None, contar_pendientes=None):
        """Conecta el panel con las operaciones de migración y revisión."""
        super().__init__(parent, padding=24, style='Panel.TFrame')
        self.framework = framework or dict
        self.listar = listar
        self.obtener = obtener
        self.posicion_convertida = posicion_convertida
        self.bloqueos_anteriores = bloqueos_anteriores
        self._conteos_anteriores = {}
        self.mostrar_advertencias = tk.BooleanVar(value=False)
        self.publicar = publicar
        self.politica = politica
        self.iniciar = iniciar
        self.exportar = exportar
        self.revisar = revisar
        self.proponer = proponer
        self.listar_propuestas = listar_propuestas
        self.resolver_propuesta = resolver_propuesta
        self.listar_observaciones = listar_observaciones
        self.registrar_observacion = registrar_observacion
        self.conexiones = conexiones
        self.detener = detener
        self.reprocesar = reprocesar
        self.descargar_informe = descargar_informe
        self.contar_pendientes = contar_pendientes
        self.confirmar_revision = confirmar_revision
        self.seleccionado = None
        self.lotes = []
        self.demo = tk.BooleanVar(value=False)
        self.filtro = tk.StringVar(value='Todos')
        self.filtro_periodo = tk.StringVar(value='Todo el historial')
        self.orden = tk.StringVar(value='Más recientes')
        self.tipo_grafico = tk.StringVar(value='Estado de los lotes')
        self.consulta = tk.StringVar()
        self._estilos()
        self._crear()
        self.actualizar()

    def _estilos(self):
        estilo = ttk.Style(self)
        estilo.configure('Panel.TFrame', background=FONDO)
        estilo.configure('Tarjeta.TFrame', background=SUPERFICIE)
        estilo.configure('Panel.TLabel', background=FONDO, foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure(
            'DemoNotice.TLabel', background=ADVERTENCIA_SUAVE,
            foreground=ADVERTENCIA, padding=(ESPACIO_M, ESPACIO_S),
            font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
        )
        estilo.configure('Titulo.Panel.TLabel', background=FONDO, foreground=TEXTO,
                         font=(FUENTE, TAM_TITULO_PAGINA, 'bold'))
        estilo.configure('PanelHeading.TLabel', background=SUPERFICIE,
                         foreground=TEXTO,
                         font=(FUENTE, TAM_TITULO_PAGINA + 6, 'bold'))
        estilo.configure('SummaryMetricLabel.TLabel', background=SUPERFICIE,
                         foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('SummaryMetricDetail.TLabel', background=SUPERFICIE,
                         foreground=TEXTO_MUTADO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('FlowStep.TFrame', background=SUPERFICIE_ALT)
        estilo.configure('FlowStepNumber.TLabel', background=PRIMARIO,
                         foreground=TEXTO_INVERSO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                         padding=(ESPACIO_S, ESPACIO_XS))
        estilo.configure('FlowStepTitle.TLabel', background=SUPERFICIE_ALT,
                         foreground=TEXTO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('FlowStepHint.TLabel', background=SUPERFICIE_ALT,
                         foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('FilterLabel.TLabel', background=SUPERFICIE, foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('Tarjeta.TLabel', background=SUPERFICIE, foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA))
        estilo.configure('CardBody.TLabel', background=SUPERFICIE, foreground=TEXTO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('CardHint.TLabel', background=SUPERFICIE, foreground=TEXTO_MUTADO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('CardTitle.TLabel', background=SUPERFICIE, foreground=TEXTO,
                         font=(FUENTE, TAM_TARJETA_TITULO, 'bold'))
        estilo.configure('CardMetric.TLabel', background=SUPERFICIE, foreground=TEXTO_PRIMARIO,
                         font=(FUENTE, 11, 'bold'))
        estilo.configure('Recent.TFrame', background=SUPERFICIE_ALT)
        estilo.configure('RecentTitle.TLabel', background=SUPERFICIE_ALT,
                         foreground=TEXTO, font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('RecentMeta.TLabel', background=SUPERFICIE_ALT,
                         foreground=TEXTO_SECUNDARIO, font=(FUENTE, TAM_CUERPO))
        estilo.configure('Nombre.TLabel', background=SUPERFICIE, foreground=TEXTO,
                         font=(FUENTE, 15, 'bold'))
        estilo.configure('Numero.TLabel', background=SUPERFICIE, foreground=TEXTO_PRIMARIO,
                         font=(FUENTE, TAM_METRICA_VALOR, 'bold'))
        estilo.configure('Lotes.Treeview', rowheight=32, font=(FUENTE, TAM_CUERPO),
                         background=SUPERFICIE, fieldbackground=SUPERFICIE, foreground=TEXTO,
                         bordercolor=BORDE, lightcolor=BORDE, darkcolor=BORDE)
        estilo.configure('Lotes.Treeview.Heading', background=SUPERFICIE_ALT,
                         foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_TABLA_ENCABEZADO, 'bold'), padding=(10, 7))
        estilo.map('Lotes.Treeview', background=[('selected', FONDO_SELECCION)],
                   foreground=[('selected', TEXTO_SELECCION)])
        estilo.configure('Revision.TNotebook', background=SUPERFICIE, borderwidth=0)
        estilo.configure(
            'Revision.TNotebook.Tab', background=SUPERFICIE_ALT,
            foreground=TEXTO_SECUNDARIO, padding=(16, 10), borderwidth=0,
            font=(FUENTE, TAM_BOTON, 'bold'),
        )
        estilo.map(
            'Revision.TNotebook.Tab',
            background=[('selected', SUPERFICIE), ('active', PRIMARIO_SUAVE)],
            foreground=[('selected', TEXTO_PRIMARIO), ('active', TEXTO)],
        )
        estilo.configure(
            'RevisionAction.TButton', background=SUPERFICIE,
            foreground=TEXTO, borderwidth=0, padding=(6, 5),
            font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
        )
        estilo.map(
            'RevisionAction.TButton',
            background=[('active', PRIMARIO_SUAVE), ('disabled', SUPERFICIE)],
            foreground=[('active', TEXTO_PRIMARIO_HOVER), ('disabled', TEXTO_MUTADO)],
        )
        estilo.configure('Lotes.Horizontal.TProgressbar', background=PRIMARIO,
                         troughcolor=BORDE, thickness=8)
        for estado, colores_estado in COLORES_ESTADO_LOTE.items():
            estilo.configure(
                f'{estado}.Horizontal.TProgressbar',
                background=colores_estado['texto'],
                troughcolor=colores_estado['fondo'],
                thickness=8,
            )
        estilo.configure('Estado.TLabel', background=SUPERFICIE, foreground=TEXTO_PRIMARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('Hero.TFrame', background=SUPERFICIE)
        estilo.configure('HeroTitle.TLabel', background=SUPERFICIE, foreground=TEXTO,
                         font=(FUENTE, TAM_TARJETA_TITULO, 'bold'))
        estilo.configure('HeroHint.TLabel', background=SUPERFICIE, foreground=TEXTO_MUTADO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('HeroQuiet.TButton', background=SUPERFICIE_ALT,
                         foreground=TEXTO_SECUNDARIO, borderwidth=0, padding=(8, 6))
        estilo.map('HeroQuiet.TButton',
                   background=[('active', SUPERFICIE_ALT), ('pressed', PRIMARIO_SUAVE)])

    def _crear(self):
        """Construye el panel de lotes y sus vistas."""
        pagina = area_desplazable(self)
        pagina.columnconfigure(0, weight=1)
        pagina.rowconfigure(4, weight=1)

        # ---------- Cabecera ----------
        cabecera = tarjeta(pagina, padding=(ESPACIO_M, ESPACIO_M))
        cabecera.grid(row=0, column=0, sticky='ew', pady=(0, ESPACIO_S))
        self._cabecera_panel = cabecera
        cabecera.columnconfigure(1, weight=1)
        crear_icono(
            cabecera, 'chart', color=TEXTO_PRIMARIO, size=30, fondo=SUPERFICIE,
        ).grid(row=0, column=0, sticky='w', padx=(0, ESPACIO_S))
        ttk.Label(
            cabecera, text='Panel de migraciones', style='PanelHeading.TLabel',
        ).grid(row=0, column=1, sticky='w')
        acciones_cabecera = ttk.Frame(cabecera, style='Tarjeta.TFrame')
        acciones_cabecera.grid(row=0, column=2, sticky='e')
        ttk.Button(
            acciones_cabecera, text='Actualizar', style='Quiet.TButton',
            command=self.actualizar,
        ).pack(side='left', padx=(0, ESPACIO_S))
        self.btn_exportar_historial = ttk.Button(
            acciones_cabecera, text='Descargar historial',
            style='Secondary.TButton', command=self._exportar_historial,
        )
        self.btn_exportar_historial.pack(side='left', padx=(0, ESPACIO_S))
        self.btn_nueva_migracion = ttk.Button(
            acciones_cabecera, text='Nueva migración', style='Primary.TButton',
            command=self.conexiones,
        )
        self.btn_nueva_migracion.pack(side='left')

        self._flow_panel = tarjeta(
            pagina, padding=(ESPACIO_M, ESPACIO_M),
        )
        self._flow_panel.grid(
            row=1, column=0, sticky='ew', pady=(0, ESPACIO_S),
        )
        pasos_flujo = ttk.Frame(self._flow_panel, style='Tarjeta.TFrame')
        pasos_flujo.pack(fill='x')
        pasos_flujo.columnconfigure((0, 1, 2, 3), weight=1, uniform='pasos_flujo')
        for indice, (titulo, detalle_paso) in enumerate((
            ('Conecta el catálogo', 'Selecciona y revisa el archivo de origen.'),
            ('Prepara equivalencias', 'Relaciona campos y valores del destino.'),
            ('Ejecuta la migración', 'Guarda los registros por lotes.'),
            ('Revisa los resultados', 'Atiende las fichas con incidencias.'),
        ), start=1):
            paso = ttk.Frame(
                pasos_flujo, style='FlowStep.TFrame',
                padding=(ESPACIO_M, ESPACIO_S),
            )
            paso.grid(
                row=0, column=indice - 1, sticky='ew',
                padx=(0 if indice == 1 else ESPACIO_S, 0),
            )
            paso.columnconfigure(1, weight=1)
            ttk.Label(
                paso, text=str(indice), style='FlowStepNumber.TLabel',
            ).grid(row=0, column=0, rowspan=2, sticky='w', padx=(0, ESPACIO_S))
            ttk.Label(
                paso, text=titulo, style='FlowStepTitle.TLabel',
                wraplength=230,
            ).grid(row=0, column=1, sticky='w')
            ttk.Label(
                paso, text=detalle_paso, style='FlowStepHint.TLabel',
                wraplength=230,
            ).grid(row=1, column=1, sticky='w', pady=(ESPACIO_XS, 0))

        self.aviso = ttk.Label(
            pagina, text='Selecciona un lote para ver su estado y las acciones disponibles.',
            style='DemoNotice.TLabel',
        )
        self.aviso.grid(row=2, column=0, sticky='ew', pady=(0, ESPACIO_M))
        self.aviso.grid_remove()

        # ---------- Navegación de contenido ----------
        self._vistas_contenido = {}
        self._vistas_botones = {}
        navegacion = tk.Frame(pagina, bg=FONDO)
        navegacion.grid(row=3, column=0, sticky='ew', pady=(0, ESPACIO_M))
        self._navegacion_panel = navegacion
        for clave, etiqueta, icono in (
            ('resumen', 'Resumen', 'chart'),
            ('historial', 'Historial', 'file'),
            ('analisis', 'Análisis', 'activity'),
        ):
            elemento = tk.Frame(navegacion, bg=SUPERFICIE)
            elemento.pack(side='left', padx=(0, ESPACIO_S))
            indicador = tk.Frame(elemento, height=3, bg=BORDE)
            indicador.pack(side='bottom', fill='x')
            simbolo = crear_icono(
                elemento, icono, color=TEXTO_SECUNDARIO,
                size=19, fondo=SUPERFICIE,
            )
            simbolo.pack(side='left', padx=(ESPACIO_M, ESPACIO_S), pady=ESPACIO_S)
            boton = tk.Button(
                elemento, text=etiqueta,
                command=lambda nombre=clave: self._mostrar_vista(nombre),
                anchor='w', padx=ESPACIO_S, pady=ESPACIO_M, bd=0, relief='flat',
                cursor='hand2', font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                bg=SUPERFICIE, fg=TEXTO_SECUNDARIO,
                activebackground=SUPERFICIE_ALT,
                activeforeground=TEXTO_PRIMARIO, highlightthickness=0,
            )
            boton.pack(side='left', padx=(0, ESPACIO_M))
            simbolo.bind('<Button-1>', lambda _evento, control=boton: control.invoke())
            self._vistas_contenido[clave] = None
            self._vistas_botones[clave] = (boton, indicador, simbolo)

        area_vistas = ttk.Frame(pagina, style='Panel.TFrame')
        area_vistas.grid(row=4, column=0, sticky='nsew')
        area_vistas.columnconfigure(0, weight=1)
        area_vistas.rowconfigure(0, weight=1)
        self.resumen = ttk.Frame(area_vistas, style='Panel.TFrame')
        self.historial_tab = ttk.Frame(area_vistas, style='Panel.TFrame')
        self.analisis_tab = ttk.Frame(area_vistas, style='Panel.TFrame')
        self._vistas_contenido.update({
            'resumen': self.resumen,
            'historial': self.historial_tab,
            'analisis': self.analisis_tab,
        })
        for vista in self._vistas_contenido.values():
            vista.grid(row=0, column=0, sticky='nsew')
        self._mostrar_vista('resumen')

        # -------- Pestaña: Resumen --------
        self.resumen.columnconfigure(1, weight=2, uniform='resumen')
        self.resumen.columnconfigure(0, weight=1, uniform='resumen')
        self.resumen.rowconfigure(1, weight=1)
        self.metricas = {}
        self.detalles_metricas = {}
        estilo = ttk.Style(self)
        metricas_frame = ttk.Frame(self.resumen, style='Panel.TFrame')
        metricas_frame.grid(
            row=0, column=0, columnspan=2, sticky='ew',
            pady=(0, ESPACIO_M),
        )
        for indice in range(4):
            metricas_frame.columnconfigure(indice, weight=1, uniform='metricas')
        for indice, (clave, titulo, icono, color) in enumerate((
            ('total_lotes', 'Lotes registrados', 'file', PRIMARIO),
            ('fichas_correctas', 'Fichas guardadas', 'check', EXITO),
            ('ejemplares', 'Ejemplares', 'database', PRIMARIO_HOVER),
            ('requieren_revision', 'Requieren revisión', 'activity', ADVERTENCIA),
        )):
            contenido = ttk.Frame(
                metricas_frame, style='Tarjeta.TFrame',
                padding=(ESPACIO_M, ESPACIO_M),
            )
            contenido.grid(
                row=0, column=indice, sticky='nsew',
                padx=(0 if indice == 0 else ESPACIO_XS,
                      0 if indice == 3 else ESPACIO_XS),
            )
            contenido.columnconfigure(1, weight=1)
            crear_icono(
                contenido, icono, color=color, size=25, fondo=SUPERFICIE,
            ).grid(row=0, column=0, rowspan=3, sticky='w', padx=(0, ESPACIO_S))
            ttk.Label(
                contenido, text=titulo, style='SummaryMetricLabel.TLabel',
            ).grid(row=0, column=1, sticky='w')
            estilo.configure(
                f'{clave}.KpiValue.TLabel', background=SUPERFICIE,
                foreground=color, font=(FUENTE, TAM_METRICA_VALOR + 4, 'bold'),
            )
            valor = ttk.Label(
                contenido, text='0', style=f'{clave}.KpiValue.TLabel',
            )
            valor.grid(row=1, column=1, sticky='w', pady=(ESPACIO_XS, 0))
            self.metricas[clave] = valor
            detalle = ttk.Label(
                contenido, text='', style='SummaryMetricDetail.TLabel',
            )
            detalle.grid(row=2, column=1, sticky='w', pady=(ESPACIO_XS, 0))
            self.detalles_metricas[clave] = detalle

        resumen_estado = seccion_tarjeta(self.resumen, 'Estado de los lotes')
        resumen_estado.grid(
            row=1, column=0, sticky='nsew', padx=(0, ESPACIO_S),
        )
        resumen_estado.columnconfigure(1, weight=1)
        self.barras_estado = {}
        for indice, estado in enumerate((
            'en_proceso', 'en_espera', 'con_incidencias', 'detenido', 'concluido',
        )):
            colores_estado = COLORES_ESTADO_LOTE[estado]
            chip = tk.Label(
                resumen_estado, text=ESTADOS[estado],
                background=colores_estado['fondo'],
                foreground=colores_estado['texto'],
                font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                padx=ESPACIO_S, pady=ESPACIO_XS,
            )
            chip.grid(row=indice, column=0, sticky='w', padx=(0, ESPACIO_S),
                      pady=ESPACIO_XS)
            barra = ttk.Progressbar(
                resumen_estado, maximum=1,
                style=f'{estado}.Horizontal.TProgressbar',
            )
            barra.grid(row=indice, column=1, sticky='ew', pady=ESPACIO_XS)
            cantidad = ttk.Label(
                resumen_estado, text='0', style='CardMetric.TLabel',
                anchor='e', width=7,
            )
            cantidad.grid(row=indice, column=2, sticky='e', padx=(ESPACIO_S, 0))
            self.barras_estado[estado] = (barra, cantidad)

        recientes = seccion_tarjeta(self.resumen, 'Actividad reciente')
        recientes.grid(row=1, column=1, sticky='nsew', padx=(ESPACIO_S, 0))
        recientes.columnconfigure(0, weight=1)
        recientes.rowconfigure(0, weight=1)
        self.lista_recientes = ttk.Frame(recientes, style='Tarjeta.TFrame')
        self.lista_recientes.grid(row=0, column=0, sticky='nsew')
        self.lista_recientes.columnconfigure(0, weight=1)

        # -------- Pestaña: Análisis --------
        self.analisis_tab.columnconfigure(0, weight=1)
        self.analisis_tab.rowconfigure(1, weight=1)
        barra_analisis = ttk.Frame(self.analisis_tab, style='Panel.TFrame')
        barra_analisis.grid(row=0, column=0, sticky='ew', pady=(0, ESPACIO_M))
        ttk.Label(barra_analisis, text='Visualizar', style='Panel.TLabel').pack(side='left', padx=(ESPACIO_XS, ESPACIO_S))
        selector_grafico = ttk.Combobox(
            barra_analisis, textvariable=self.tipo_grafico,
            values=('Estado de los lotes', 'Resultado de fichas',
                    'Fichas convertidas por lote', 'Ejemplares por lote'),
            state='readonly', width=28,
        )
        selector_grafico.pack(side='left')
        selector_grafico.bind('<<ComboboxSelected>>', lambda _evento: self._pintar_grafico())
        self.btn_reporte_mensual = ttk.Button(
            barra_analisis, text='Imprimir reporte',
            style='Secondary.TButton',
            command=self._imprimir_reporte_mensual,
        )
        self.btn_reporte_mensual.pack(side='right')
        tarjeta_grafico = tarjeta(
            self.analisis_tab, padding=(ESPACIO_M, ESPACIO_M),
        )
        tarjeta_grafico.grid(row=1, column=0, sticky='nsew')
        tarjeta_grafico.columnconfigure(0, weight=1)
        tarjeta_grafico.rowconfigure(1, weight=1)
        self.lbl_titulo_grafico = ttk.Label(
            tarjeta_grafico, text='', style='Nombre.TLabel',
        )
        self.lbl_titulo_grafico.grid(row=0, column=0, sticky='w', pady=(0, ESPACIO_S))
        self.grafico = tk.Canvas(
            tarjeta_grafico, background=SUPERFICIE,
            highlightthickness=0, borderwidth=0,
        )
        self.grafico.grid(row=1, column=0, sticky='nsew')
        self.grafico.bind('<Configure>', lambda _evento: self._pintar_grafico())

        # -------- Pestaña: Historial --------
        cuerpo = ttk.Frame(self.historial_tab, style='Panel.TFrame')
        cuerpo.pack(fill='both', expand=True, pady=(0, ESPACIO_S))
        self._historial_contenedor = cuerpo
        cuerpo.columnconfigure(0, weight=1)
        cuerpo.rowconfigure(0, weight=1)
        listado = tarjeta(cuerpo, padding=ESPACIO_M)
        detalle = tarjeta(cuerpo, padding=ESPACIO_M)
        listado.grid(row=0, column=0, sticky='nsew')
        detalle.grid(row=0, column=0, sticky='nsew')
        self._historial_paginas = {
            'lista': listado,
            'detalle': detalle,
        }
        listado.columnconfigure(0, weight=1)
        listado.rowconfigure(3, weight=1)
        encabezado_historial = ttk.Frame(listado, style='Tarjeta.TFrame')
        encabezado_historial.grid(row=0, column=0, columnspan=2, sticky='ew',
                                  pady=(0, ESPACIO_M))
        encabezado_historial.columnconfigure(1, weight=1)
        crear_icono(
            encabezado_historial, 'file', color=TEXTO_PRIMARIO,
            size=20, fondo=SUPERFICIE,
        ).grid(row=0, column=0, rowspan=2, sticky='n', padx=(0, ESPACIO_S))
        ttk.Label(
            encabezado_historial, text='Historial de migraciones',
            style='CardTitle.TLabel',
        ).grid(row=0, column=1, sticky='w')
        ttk.Label(
            encabezado_historial,
            text='Selecciona un lote y pulsa «Ver detalle» o haz doble clic para abrirlo.',
            style='CardHint.TLabel',
        ).grid(row=1, column=1, sticky='w', pady=(ESPACIO_XS, 0))
        self.lbl_conteo_historial = ttk.Label(
            encabezado_historial, text='0 lotes',
            style='CardMetric.TLabel', anchor='e',
        )
        self.lbl_conteo_historial.grid(row=0, column=2, rowspan=2, sticky='e',
                                       padx=(ESPACIO_M, 0))
        filtros = ttk.Frame(listado, style='Tarjeta.TFrame')
        filtros.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(0, ESPACIO_M))
        ttk.Label(filtros, text='Estado', style='FilterLabel.TLabel').grid(
            row=0, column=0, sticky='w', padx=(0, ESPACIO_XS),
        )
        combo = ttk.Combobox(
            filtros, textvariable=self.filtro,
            values=['Todos'] + list(ESTADOS.values()), state='readonly', width=12,
        )
        combo.grid(row=1, column=0, sticky='w', padx=(0, ESPACIO_S))
        combo.bind('<<ComboboxSelected>>', lambda _: self._pintar_tabla())
        ttk.Label(filtros, text='Periodo', style='FilterLabel.TLabel').grid(
            row=0, column=1, sticky='w', padx=(0, ESPACIO_XS),
        )
        combo_periodo = ttk.Combobox(
            filtros, textvariable=self.filtro_periodo,
            values=('Todo el historial', 'Últimos 7 días',
                    'Últimos 30 días', 'Este año'),
            state='readonly', width=16,
        )
        combo_periodo.grid(row=1, column=1, sticky='w', padx=(0, ESPACIO_S))
        combo_periodo.bind('<<ComboboxSelected>>', lambda _: self._pintar_tabla())
        control_detalle = ttk.Frame(filtros, style='Tarjeta.TFrame')
        control_detalle.grid(row=1, column=6, sticky='e')
        crear_icono(
            control_detalle, 'file', color=TEXTO_PRIMARIO, size=16, fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        self.btn_abrir_detalle = ttk.Button(
            control_detalle, text='Ver detalle',
            style='Primary.TButton', command=self._abrir_detalle,
        )
        self.btn_abrir_detalle.pack(side='left')
        control_revision = ttk.Frame(filtros, style='Tarjeta.TFrame')
        control_revision.grid(row=1, column=7, sticky='e', padx=(ESPACIO_S, 0))
        crear_icono(
            control_revision, 'search', color=TEXTO_PRIMARIO, size=16, fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        self.btn_revisar = ttk.Button(
            control_revision, text='Revisar fichas',
            style='Secondary.TButton', command=self._revisar,
        )
        self.btn_revisar.pack(side='left')
        ttk.Label(filtros, text='Buscar lote u origen', style='FilterLabel.TLabel').grid(
            row=0, column=2, sticky='w', padx=(0, ESPACIO_XS),
        )
        entrada = ttk.Entry(filtros, textvariable=self.consulta)
        entrada.grid(row=1, column=2, sticky='ew', padx=(0, ESPACIO_S))
        ttk.Label(filtros, text='Ordenar por', style='FilterLabel.TLabel').grid(
            row=0, column=3, sticky='w', padx=(0, ESPACIO_XS),
        )
        combo_orden = ttk.Combobox(
            filtros, textvariable=self.orden,
            values=('Más recientes', 'Más antiguos', 'Más errores',
                    'Mayor avance'),
            state='readonly', width=14,
        )
        combo_orden.grid(row=1, column=3, sticky='w', padx=(0, ESPACIO_S))
        combo_orden.bind('<<ComboboxSelected>>', lambda _: self._pintar_tabla())
        filtros.columnconfigure(2, weight=1)
        self.consulta.trace_add('write', lambda *_: self._pintar_tabla())
        leyenda_estados = ttk.Frame(listado, style='Tarjeta.TFrame')
        leyenda_estados.grid(
            row=2, column=0, columnspan=2, sticky='ew',
            pady=(0, ESPACIO_S),
        )
        ttk.Label(
            leyenda_estados, text='Estados de los lotes',
            style='FilterLabel.TLabel',
        ).pack(side='left', padx=(0, ESPACIO_S))
        for estado in (
            'en_espera', 'en_proceso', 'con_incidencias', 'detenido', 'concluido',
        ):
            colores = COLORES_ESTADO_LOTE[estado]
            tk.Label(
                leyenda_estados, text=ESTADOS[estado],
                background=colores['fondo'], foreground=colores['texto'],
                font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                padx=ESPACIO_S, pady=ESPACIO_XS,
            ).pack(side='left', padx=(0, ESPACIO_XS))
        self.tabla = ttk.Treeview(
            listado, columns=(
                'lote', 'estado', 'avance', 'total', 'objetivo', 'migrados',
            ),
            show='headings', selectmode='browse', style='Lotes.Treeview',
            height=14,
        )
        for columna, titulo, ancho, minimo in (
            ('lote', 'Lote / origen', 410, 230),
            ('estado', 'Estado', 120, 100),
            ('avance', 'Avance', 90, 75),
            ('total', 'Recibidos', 105, 85),
            ('objetivo', 'Seleccionados', 110, 90),
            ('migrados', 'Migrados', 100, 80),
        ):
            self.tabla.heading(columna, text=titulo)
            self.tabla.column(
                columna, width=ancho, minwidth=minimo, stretch=columna == 'lote',
                anchor='w' if columna == 'lote' else 'center',
            )
        self.tabla.grid(row=3, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(listado, orient='vertical', command=self.tabla.yview)
        scroll.grid(row=3, column=1, sticky='ns')
        self.tabla.configure(yscrollcommand=scroll.set)
        for estado, config in COLORES_ESTADO_LOTE.items():
            self.tabla.tag_configure(
                estado, foreground=config['texto'],
                font=(FUENTE, TAM_CUERPO, 'bold'),
            )
        self.tabla.bind('<<TreeviewSelect>>', self._seleccionar)
        self.tabla.bind('<Double-1>', lambda _evento: self._abrir_detalle())
        self.tabla.bind('<Return>', lambda _evento: self._abrir_detalle())
        self.sin_lotes = ttk.Label(listado, style='Tarjeta.TLabel', wraplength=900)
        self.sin_lotes.grid(row=4, column=0, columnspan=2, sticky='ew', pady=(ESPACIO_M, 0))

        # -------- Detalle del lote: vistas internas sin ventanas emergentes --------
        detalle.columnconfigure(0, weight=1)
        detalle.rowconfigure(0, weight=1)
        marco_detalle = ttk.Frame(detalle, style='Tarjeta.TFrame')
        marco_detalle.grid(row=0, column=0, sticky='nsew')
        marco_detalle.columnconfigure(0, weight=1)
        marco_detalle.rowconfigure(1, weight=1)
        self._detalle_vistas = {}
        self._detalle_botones = {}
        navegacion_detalle = tk.Frame(marco_detalle, bg=SUPERFICIE)
        navegacion_detalle.grid(row=0, column=0, sticky='ew', pady=(0, ESPACIO_S))
        self.btn_volver_historial = ttk.Button(
            navegacion_detalle, text='← Volver a todos los lotes',
            command=self._volver_a_historial, style='Primary.TButton',
        )
        self.btn_volver_historial.pack(side='left', padx=(0, ESPACIO_M))
        self.lbl_ruta_detalle = ttk.Label(
            navegacion_detalle, style='Estado.TLabel', anchor='w',
        )
        self.lbl_ruta_detalle.pack(side='left', fill='x', expand=True)
        self._marco_botones_detalle = tk.Frame(navegacion_detalle, bg=SUPERFICIE)
        self._marco_botones_detalle.pack(side='right')
        area_detalle = ttk.Frame(marco_detalle, style='Tarjeta.TFrame')
        area_detalle.grid(row=1, column=0, sticky='nsew')
        area_detalle.columnconfigure(0, weight=1)
        area_detalle.rowconfigure(0, weight=1)
        self.detalle_resumen = ttk.Frame(
            area_detalle, style='Tarjeta.TFrame', padding=ESPACIO_M,
        )
        self.detalle_incidencias = ttk.Frame(
            area_detalle, style='Tarjeta.TFrame', padding=ESPACIO_M,
        )
        self.detalle_actividad = ttk.Frame(
            area_detalle, style='Tarjeta.TFrame', padding=ESPACIO_M,
        )
        self._detalle_vistas.update({
            'resumen': self.detalle_resumen,
            'incidencias': self.detalle_incidencias,
            'actividad': self.detalle_actividad,
        })
        for clave, etiqueta in (
            ('resumen', 'Resumen'),
            ('incidencias', 'Incidencias'),
            ('actividad', 'Actividad'),
        ):
            boton = tk.Button(
                self._marco_botones_detalle, text=etiqueta,
                command=lambda nombre=clave: self._mostrar_detalle(nombre),
                anchor='w', padx=8, pady=6, bd=0, relief='flat',
                cursor='hand2', font=(FUENTE, 9, 'bold'),
                bg=SUPERFICIE, fg=TEXTO_SECUNDARIO,
                activebackground=SUPERFICIE_ALT,
                activeforeground=TEXTO_PRIMARIO, highlightthickness=0,
            )
            boton.pack(side='left', padx=(0, ESPACIO_XS))
            self._detalle_botones[clave] = boton
        for vista in self._detalle_vistas.values():
            vista.grid(row=0, column=0, sticky='nsew')
        self._mostrar_detalle('resumen')
        self.detalle_resumen.columnconfigure(0, weight=2, uniform='detalle_lote')
        self.detalle_resumen.columnconfigure(1, weight=1, uniform='detalle_lote')
        self.detalle_resumen.rowconfigure(0, weight=1)
        resumen_lote = seccion_tarjeta(self.detalle_resumen, 'Estado y avance')
        resumen_lote.grid(row=0, column=0, sticky='nsew', padx=(0, ESPACIO_S))
        resumen_lote.columnconfigure(0, weight=1)
        panel_acciones = seccion_tarjeta(self.detalle_resumen, 'Siguiente paso')
        panel_acciones.grid(row=0, column=1, sticky='nsew', padx=(ESPACIO_S, 0))
        panel_acciones.columnconfigure(0, weight=1)
        for marco, titulo, clave, vacio in (
            (self.detalle_incidencias, 'Incidencias del lote', 'incidencias',
             'No hay incidencias registradas para este lote.'),
            (self.detalle_actividad, 'Actividad del lote', 'actividad',
             'Aún no hay actividad registrada.'),
        ):
            marco.columnconfigure(0, weight=1)
            marco.rowconfigure(1, weight=1)
            cabecera = ttk.Frame(marco, style='Tarjeta.TFrame')
            cabecera.grid(row=0, column=0, sticky='ew', pady=(0, ESPACIO_M))
            ttk.Label(cabecera, text=titulo, style='Nombre.TLabel').pack(side='left')
            if clave == 'incidencias':
                ttk.Checkbutton(cabecera, text='Mostrar advertencias', variable=self.mostrar_advertencias,
                                command=self._pintar_detalle).pack(side='right')
            texto = tk.Text(
                marco, wrap='word', font=(FUENTE, TAM_CUERPO),
                background=SUPERFICIE_ALT, foreground=TEXTO,
                relief='flat', padx=ESPACIO_M, pady=ESPACIO_M,
                highlightthickness=1, highlightbackground=BORDE,
                state='disabled',
            )
            texto.grid(row=1, column=0, sticky='nsew')
            scroll_texto = ttk.Scrollbar(marco, command=texto.yview)
            scroll_texto.grid(row=1, column=1, sticky='ns')
            texto.configure(yscrollcommand=scroll_texto.set)
            texto.mensaje_vacio = vacio
            setattr(self, f'txt_{clave}_lote', texto)

        self.identificador = ttk.Label(resumen_lote, style='Tarjeta.TLabel')
        self.identificador.grid(row=0, column=0, sticky='w', pady=(0, ESPACIO_XS))
        self.nombre = ttk.Label(resumen_lote, style='Nombre.TLabel')
        self.nombre.grid(row=1, column=0, sticky='ew', pady=(0, ESPACIO_M))
        self.estado = ttk.Label(resumen_lote, style='Estado.TLabel')
        self.estado.grid(row=2, column=0, sticky='w', pady=(0, ESPACIO_S))
        self.etapa = ttk.Label(resumen_lote, style='Tarjeta.TLabel')
        self.etapa.grid(row=3, column=0, sticky='ew', pady=(0, ESPACIO_M))
        self.barra = ttk.Progressbar(resumen_lote, maximum=100, style='Lotes.Horizontal.TProgressbar')
        self.barra.grid(row=4, column=0, sticky='ew', pady=(0, ESPACIO_S))
        self.conteos = ttk.Label(resumen_lote, style='Tarjeta.TLabel')
        self.conteos.grid(row=5, column=0, sticky='ew', pady=(0, ESPACIO_M))
        metricas = ttk.Frame(resumen_lote, style='Tarjeta.TFrame')
        metricas.grid(row=6, column=0, sticky='ew', pady=(0, ESPACIO_S))
        metricas.columnconfigure((0, 1), weight=1, uniform='metricas')
        self.metricas_lote = {}
        for indice, (campo, etiqueta) in enumerate((
            ('correctos', 'Convertidas'), ('omitidos', 'Ya existentes'),
            ('errores', 'Rechazadas'), ('pendientes', 'Pendientes'),
        )):
            tarjeta_m = tarjeta(metricas, padding=(ESPACIO_S, ESPACIO_S))
            tarjeta_m.grid(
                row=indice // 2, column=indice % 2, sticky='ew',
                padx=(0, ESPACIO_S), pady=(0, ESPACIO_XS),
            )
            ttk.Label(tarjeta_m, text=etiqueta, style='Tarjeta.TLabel').pack(
                side='left', anchor='w',
            )
            valor = ttk.Label(tarjeta_m, text='—', style='Numero.TLabel')
            valor.pack(side='right')
            self.metricas_lote[campo] = valor

        self.actualizado = ttk.Label(resumen_lote, style='Tarjeta.TLabel')
        self.actualizado.grid(row=7, column=0, sticky='ew', pady=(ESPACIO_S, 0))
        self.siguiente = ttk.Label(panel_acciones, style='Tarjeta.TLabel', wraplength=380)
        self.siguiente.grid(row=0, column=0, sticky='ew', pady=(0, ESPACIO_M))
        ttk.Label(
            panel_acciones, text='Acciones disponibles', style='Nombre.TLabel',
        ).grid(row=1, column=0, sticky='w', pady=(0, ESPACIO_S))
        acciones = ttk.Frame(panel_acciones, style='Tarjeta.TFrame')
        acciones.grid(row=2, column=0, sticky='ew')
        acciones.columnconfigure((0, 1), weight=1, uniform='acciones')
        self.btn_iniciar = ttk.Button(acciones, text='Iniciar migración', command=self._iniciar)
        self.btn_detener = ttk.Button(acciones, text='Detener migración', command=self._detener)
        self.btn_reprocesar = ttk.Button(acciones, text='Completar fichas pendientes', command=self._reprocesar)
        self.btn_exportar = ttk.Button(acciones, text='Descargar fichas', command=self._exportar)
        self.btn_revisar_detalle = ttk.Button(acciones, text='Revisar fichas', command=self._revisar)
        self.btn_revisar_incidencias = ttk.Button(
            self.detalle_incidencias, text='Revisar fichas del lote', command=self._revisar,
        )
        self.btn_revisar_incidencias.grid(row=2, column=0, sticky='w', pady=ESPACIO_XS)
        self.aviso_destino_revision = ttk.Label(
            self.detalle_incidencias, style='Tarjeta.TLabel', wraplength=600,
        )
        self.aviso_destino_revision.grid(row=3, column=0, sticky='w')
        self.aviso_destino_revision.grid_remove()
        self.btn_incidencias = ttk.Button(acciones, text='Ver problemas', command=self._incidencias)
        self.btn_resumen = ttk.Button(acciones, text='Descargar informe', command=self._resumen)
        for indice, boton in enumerate((
            self.btn_iniciar, self.btn_detener, self.btn_reprocesar, self.btn_exportar,
            self.btn_incidencias, self.btn_revisar_detalle,
        )):
            boton.grid(
                row=indice // 2, column=indice % 2, sticky='ew',
                padx=(0, ESPACIO_S), pady=ESPACIO_XS,
            )
        self.btn_resumen.grid(row=3, column=0, columnspan=2, sticky='ew', padx=(0, ESPACIO_S), pady=ESPACIO_XS)
        def ajustar_wrap_resumen(evento):
            self.nombre.configure(wraplength=max(320, evento.width - 2 * ESPACIO_M))
            self.etapa.configure(wraplength=max(320, evento.width - 2 * ESPACIO_M))
            self.conteos.configure(wraplength=max(320, evento.width - 2 * ESPACIO_M))

        resumen_lote.bind('<Configure>', ajustar_wrap_resumen)
        panel_acciones.bind(
            '<Configure>',
            lambda evento: self.siguiente.configure(
                wraplength=max(240, evento.width - 2 * ESPACIO_M),
            ),
        )
        self._mostrar_pagina_historial('lista')

    def _mostrar_pagina_historial(self, pagina):
        """Activa la página solicitada dentro del historial."""
        if pagina not in self._historial_paginas:
            raise ValueError(f'Vista de historial no reconocida: {pagina}')
        self._historial_pagina_actual = pagina
        mostrar_seccion(self._historial_paginas.values(), self._historial_paginas[pagina])
        self._notificar_ruta()

    def _volver_a_historial(self):
        self._mostrar_pagina_historial('lista')

    def _mostrar_detalle(self, clave):
        """Abre la vista de detalle correspondiente al lote seleccionado."""
        if clave not in self._detalle_vistas:
            raise ValueError(f'Vista de detalle no reconocida: {clave}')
        self._detalle_actual = clave
        mostrar_seccion(self._detalle_vistas.values(), self._detalle_vistas[clave])
        if clave == 'incidencias':
            self._consultar_bloqueos_anteriores()
        for nombre, boton in self._detalle_botones.items():
            seleccionada = nombre == clave
            boton.configure(
                bg=PRIMARIO_SUAVE if seleccionada else SUPERFICIE_ALT,
                fg=TEXTO_PRIMARIO if seleccionada else TEXTO_SECUNDARIO,
                font=(FUENTE, 9, 'bold' if seleccionada else 'normal'),
            )
        self._notificar_ruta()

    def _consultar_bloqueos_anteriores(self):
        """Recupera el conteo de bloqueos de lotes antiguos en segundo plano."""
        lote = self.lote_actual()
        if (not lote or lote.bloqueos_marc is not None or lote.version_mapeo != '2.2'
                or lote.id in self._conteos_anteriores or not self.bloqueos_anteriores):
            return
        self._conteos_anteriores[lote.id] = None

        def mostrar(resultado):
            self._conteos_anteriores[lote.id] = resultado
            if self.seleccionado == lote.id:
                self._pintar_detalle()

        def consultar():
            try:
                resultado = self.bloqueos_anteriores(lote.id)
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.publicar(self._conteos_anteriores.pop, lote.id, None)
                self.publicar(messagebox.showerror, 'Consulta del historial', mensaje_error(exc, 'No se pudo consultar el historial. Vuelve a intentarlo; si continúa el problema, pide ayuda al administrador.'))
            else:
                self.publicar(mostrar, resultado)
        Thread(target=consultar, daemon=True).start()

    def _mostrar_vista(self, clave):
        """Activa una vista del panel y actualiza sus indicadores."""
        if clave not in self._vistas_contenido:
            raise ValueError(f'Vista de panel no reconocida: {clave}')
        self._vista_actual = clave
        mostrar_seccion(self._vistas_contenido.values(), self._vistas_contenido[clave])
        for nombre, (boton, indicador, simbolo) in self._vistas_botones.items():
            seleccionada = nombre == clave
            fondo = PRIMARIO if seleccionada else SUPERFICIE
            color = TEXTO_INVERSO if seleccionada else TEXTO_SECUNDARIO
            boton.configure(
                bg=fondo, fg=color,
                font=(FUENTE, TAM_CAMPO_ETIQUETA,
                      'bold'),
                activebackground=PRIMARIO_HOVER if seleccionada else SUPERFICIE_ALT,
                activeforeground=TEXTO_INVERSO if seleccionada else TEXTO_PRIMARIO,
                highlightthickness=1,
                highlightbackground=PRIMARIO if seleccionada else BORDE,
                highlightcolor=PRIMARIO_HOVER if seleccionada else BORDE,
            )
            boton.master.configure(bg=fondo)
            indicador.configure(bg=PRIMARIO_HOVER if seleccionada else BORDE)
            colorear_icono(simbolo, color, fondo)
        if clave == 'resumen':
            self._flow_panel.grid()
        else:
            self._flow_panel.grid_remove()
        self._notificar_ruta()

    def ruta_actual(self):
        """Describe la ubicación actual para la navegación de la aplicación."""
        vista = getattr(self, '_vista_actual', 'resumen')
        nombres_vista = {
            'resumen': 'Resumen',
            'historial': 'Historial',
            'analisis': 'Análisis',
        }
        if vista != 'historial':
            return f'Inicio / {nombres_vista.get(vista, "Panel")}'
        pagina = getattr(self, '_historial_pagina_actual', 'lista')
        if pagina == 'lista':
            return 'Inicio / Historial / Todos los lotes'
        lote = self.lote_actual()
        if pagina == 'revision':
            return (
                f'Inicio / Historial / {lote.id} / Revisión de fichas'
                if lote else 'Inicio / Historial / Revisión de fichas'
            )
        if lote:
            secciones = {
                'resumen': 'Resumen',
                'incidencias': 'Incidencias',
                'actividad': 'Actividad',
            }
            return (
                f'Inicio / Historial / {lote.id} / '
                f'{secciones.get(getattr(self, "_detalle_actual", "resumen"), "Resumen")}'
            )
        return 'Inicio / Historial / Detalle del lote'

    def _notificar_ruta(self):
        """Publica la ubicación activa al contenedor de navegación."""
        if (hasattr(self, 'lbl_ruta_detalle')
                and getattr(self, '_historial_pagina_actual', None) == 'detalle'):
            lote = self.lote_actual()
            seccion = {
                'resumen': 'Resumen',
                'incidencias': 'Incidencias',
                'actividad': 'Actividad',
            }.get(getattr(self, '_detalle_actual', 'resumen'), 'Resumen')
            self.lbl_ruta_detalle.configure(
                text=(f'Lote {lote.id}  ›  {seccion}' if lote else 'Selecciona un lote'),
            )

    def _cambiar_modo(self):
        """Actualiza el panel al alternar entre datos reales y de demostración."""
        self.seleccionado = None
        self._mostrar_pagina_historial('lista')
        self.actualizar()

    def actualizar(self, seleccionar=None):
        """Recarga los resúmenes y conserva la selección cuando es posible."""
        self.lotes = lotes_de_ejemplo() if self.demo.get() else self.listar()
        if self.demo.get():
            self.aviso.config(
                text='Modo de demostración · Datos de ejemplo; no se ejecutan ni exportan migraciones reales.',
            )
            self.aviso.grid()
        else:
            self.aviso.grid_remove()
        resumen = resumir_lotes(self.lotes)
        for clave, etiqueta in self.metricas.items():
            etiqueta.config(text=f'{resumen[clave]:,}')
        lotes_con_avance = sum(lote.procesados > 0 for lote in self.lotes)
        lotes_con_fichas = sum(lote.correctos > 0 for lote in self.lotes)
        lotes_con_ejemplares = sum(lote.ejemplares > 0 for lote in self.lotes)
        detalles = {
            'total_lotes': (
                f'{lotes_con_avance:,} con avance · '
                f'{len(self.lotes) - lotes_con_avance:,} sin iniciar'
            ),
            'fichas_correctas': f'Registros en {lotes_con_fichas:,} lotes',
            'ejemplares': f'Presentes en {lotes_con_ejemplares:,} lotes',
            'requieren_revision': (
                f"{resumen['por_estado']['con_incidencias']:,} con incidencias · "
                f"{resumen['por_estado']['detenido']:,} detenidos"
            ),
        }
        for clave, texto in detalles.items():
            self.detalles_metricas[clave].configure(text=texto)
        total_lotes = max(len(self.lotes), 1)
        for estado, (barra, cantidad) in self.barras_estado.items():
            total_estado = resumen['por_estado'][estado]
            barra.configure(maximum=total_lotes, value=total_estado)
            cantidad.configure(text=f'{total_estado:,}')
        self.resumen_estadistico = resumen
        self._pintar_recientes()
        self.btn_exportar_historial.configure(
            state='normal' if (
                not self.demo.get() and self.lotes
                and self.politica(None, False).get('exportar_historial')
            ) else 'disabled',
        )
        exportacion_disponible = bool(
            not self.demo.get() and self.lotes
            and self.politica(None, False).get('exportar_historial')
        )
        self.btn_reporte_mensual.configure(
            state='normal' if exportacion_disponible else 'disabled',
        )
        if exportacion_disponible:
            self.btn_exportar_historial.pack(side='left', padx=(0, ESPACIO_S))
        else:
            self.btn_exportar_historial.pack_forget()
        nueva_disponible = bool(
            not self.demo.get()
            and self.politica(None, False).get('nueva_migracion', False)
        )
        self.btn_nueva_migracion.configure(
            state='normal' if nueva_disponible else 'disabled',
        )
        if nueva_disponible:
            self.btn_nueva_migracion.pack(side='left')
        else:
            self.btn_nueva_migracion.pack_forget()
        self._pintar_grafico()
        if seleccionar and not self.demo.get():
            self.seleccionado = seleccionar
        if not any(lote.id == self.seleccionado for lote in self.lotes):
            preferido = next((lote for lote in self.lotes if lote.estado == 'en_proceso'), self.lotes[0] if self.lotes else None)
            self.seleccionado = preferido.id if preferido else None
        self._pintar_tabla()
        self._pintar_detalle()

    def _pintar_recientes(self):
        """Presenta los lotes recientes en la página de inicio."""
        for widget in self.lista_recientes.winfo_children():
            widget.destroy()
        recientes = sorted(
            self.lotes,
            key=lambda lote: datetime.fromisoformat(lote.actualizado_en),
            reverse=True,
        )[:4]
        if not recientes:
            ttk.Label(
                self.lista_recientes,
                text='Todavía no hay lotes. Inicia una migración para ver aquí su avance.',
                style='CardHint.TLabel', wraplength=560,
            ).grid(row=0, column=0, sticky='w', padx=ESPACIO_S, pady=ESPACIO_S)
            return
        for indice, lote in enumerate(recientes):
            fila = ttk.Frame(
                self.lista_recientes, style='Recent.TFrame',
                padding=(ESPACIO_S, ESPACIO_XS // 2),
            )
            fila.grid(row=indice, column=0, sticky='ew', pady=(0, ESPACIO_XS // 2))
            fila.columnconfigure(0, weight=1)
            ttk.Label(
                fila, text=f'{lote.id} · {os.path.basename(lote.fuente)}',
                style='RecentTitle.TLabel', wraplength=580,
            ).grid(row=0, column=0, sticky='w', padx=(0, ESPACIO_S))
            ttk.Label(
                fila,
                text=(
                    f'{lote.progreso:g}% · '
                    f'{datetime.fromisoformat(lote.actualizado_en).strftime("%d/%m %H:%M")}'
                ),
                style='RecentMeta.TLabel',
            ).grid(row=0, column=1, sticky='w', padx=(ESPACIO_S, 0))
            colores = COLORES_ESTADO_LOTE[lote.estado]
            tk.Label(
                fila, text=ESTADOS[lote.estado],
                background=colores['fondo'], foreground=colores['texto'],
                font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                padx=ESPACIO_S, pady=ESPACIO_XS,
            ).grid(row=0, column=2, sticky='e', padx=(ESPACIO_S, 0))
            ttk.Button(
                fila, text='Abrir', style='Quiet.TButton',
                command=lambda identificador=lote.id: self._seleccionar_reciente(identificador),
            ).grid(row=0, column=3, sticky='e', padx=(ESPACIO_S, 0))

    def _seleccionar_reciente(self, identificador):
        if not identificador:
            return
        self.seleccionado = identificador
        self.filtro.set('Todos')
        self.filtro_periodo.set('Todo el historial')
        self.orden.set('Más recientes')
        self.consulta.set('')
        self._mostrar_vista('historial')
        self._pintar_tabla()
        self._pintar_detalle()
        self._mostrar_pagina_historial('detalle')

    def _pintar_grafico(self):
        """Dibuja el resumen visual de los lotes filtrados."""
        if not hasattr(self, 'grafico'):
            return
        self.grafico.delete('all')
        tipo = self.tipo_grafico.get()
        titulo, etiquetas, valores, colores = datos_grafico(
            self.lotes, self.resumen_estadistico, tipo,
        )
        self.lbl_titulo_grafico.config(text=titulo)
        ancho = max(self.grafico.winfo_width(), 1)
        alto = max(self.grafico.winfo_height(), 1)
        if not etiquetas:
            self.grafico.create_text(
                ancho / 2, alto / 2, text='No hay datos para mostrar.',
                fill=TEXTO_SECUNDARIO, font=(FUENTE, 11), anchor='center',
            )
            return
        maximo = max(valores, default=0) or 1
        margen_izquierdo = min(340, max(150, ancho * 0.36))
        ancho_barra = max(20, ancho - margen_izquierdo - 100)
        espacio = max(24, min(58, (alto - 32) / max(len(etiquetas), 1)))
        for indice, (etiqueta, valor, color) in enumerate(zip(etiquetas, valores, colores)):
            y = 16 + indice * espacio
            self.grafico.create_text(
                margen_izquierdo - 12, y + 9, text=etiqueta,
                fill=TEXTO_SECUNDARIO, font=(FUENTE, TAM_CUERPO), anchor='e',
                width=margen_izquierdo - 20,
            )
            self.grafico.create_rectangle(
                margen_izquierdo, y, margen_izquierdo + ancho_barra, y + 18,
                fill=SUPERFICIE_ALT, outline='',
            )
            if valor:
                self.grafico.create_rectangle(
                    margen_izquierdo, y,
                    margen_izquierdo + ancho_barra * valor / maximo, y + 18,
                    fill=color, outline='',
                )
            self.grafico.create_text(
                margen_izquierdo + ancho_barra + 10, y + 9,
                text=f'{valor:,}', fill=color, font=(FUENTE, TAM_CUERPO, 'bold'),
                anchor='w',
            )

    def _exportar_historial(self):
        """Guarda una copia tabular del historial visible."""
        if (self.demo.get() or not self.lotes
                or not self.politica(None, False).get('exportar_historial')):
            return
        ruta = filedialog.asksaveasfilename(
            parent=self, title='Exportar historial de migraciones',
            initialfile='historial_migraciones.csv', defaultextension='.csv',
            filetypes=[('Archivo CSV', '*.csv')],
        )
        if not ruta:
            return
        columnas = (
            'lote', 'fuente', 'usuario', 'fecha_ejecucion', 'lote_anterior',
            'estado', 'etapa', 'progreso_porcentaje',
            'recibidos', 'objetivo', 'procesados', 'pendientes', 'correctos',
            'omitidos', 'errores', 'bloqueos_marc_al_migrar', 'ejemplares', 'servidor_destino',
            'base_datos', 'creado_en', 'actualizado_en', 'version_mapeo',
        )
        try:
            with open(ruta, 'w', encoding='utf-8-sig', newline='') as archivo:
                escritor = csv.DictWriter(archivo, fieldnames=columnas)
                escritor.writeheader()
                for lote in self.lotes:
                    escritor.writerow({
                        'lote': lote.id,
                        'fuente': os.path.basename(lote.fuente),
                        'usuario': _celda_csv(lote.usuario or 'Sin registrar'),
                        'fecha_ejecucion': lote.iniciado_en or '',
                        'lote_anterior': lote.lote_origen or '',
                        'estado': ESTADOS[lote.estado],
                        'etapa': ETAPAS[lote.etapa],
                        'progreso_porcentaje': lote.progreso,
                        'recibidos': lote.total_recibidos,
                        'objetivo': lote.total_objetivo,
                        'procesados': lote.procesados,
                        'pendientes': lote.pendientes,
                        'correctos': lote.correctos,
                        'omitidos': lote.omitidos,
                        'errores': lote.errores,
                        'bloqueos_marc_al_migrar': lote.bloqueos_marc,
                        'ejemplares': lote.ejemplares,
                        'servidor_destino': lote.destino.get('host', ''),
                        'base_datos': lote.destino.get('database', ''),
                        'creado_en': lote.creado_en,
                        'actualizado_en': lote.actualizado_en,
                        'version_mapeo': lote.version_mapeo or '',
                    })
            messagebox.showinfo(
                'Historial exportado', 'Se guardó el historial de migraciones.',
                parent=self,
            )
        except OSError as exc:
            messagebox.showerror('No se pudo exportar el historial', mensaje_error(exc, 'No se pudo guardar el historial. Elige una carpeta donde puedas guardar archivos y comprueba el espacio disponible.'), parent=self)

    def _imprimir_reporte_mensual(self):
        """Abre la preparación del informe de actividad mensual."""
        if (self.demo.get() or not self.lotes
                or not self.politica(None, False).get('exportar_historial')):
            return

        meses = (
            'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
            'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
        )
        ahora = datetime.now()
        ventana = tk.Toplevel(self.winfo_toplevel())
        ventana.title('Descargar reporte mensual')
        ventana.transient(self.winfo_toplevel())
        contenido = ttk.Frame(
            area_desplazable(ventana, dialogo=True), style='Tarjeta.TFrame',
            padding=(ESPACIO_L, ESPACIO_M),
        )
        contenido.pack(fill='both', expand=True)
        ttk.Label(
            contenido, text='Reporte de actividad',
            style='CardTitle.TLabel',
        ).grid(row=0, column=0, sticky='w')
        ttk.Label(
            contenido,
            text='Elige un periodo para revisar los movimientos de todos los lotes antes de descargar el PDF.',
            style='CardHint.TLabel', wraplength=570,
        ).grid(row=1, column=0, sticky='w', pady=(ESPACIO_XS, ESPACIO_M))

        periodo = ttk.Frame(contenido, style='Tarjeta.TFrame')
        periodo.grid(row=2, column=0, sticky='ew', pady=(0, ESPACIO_M))
        ttk.Label(periodo, text='Mes', style='Field.TLabel').pack(
            side='left', padx=(0, ESPACIO_XS),
        )
        mes_var = tk.StringVar(value=meses[ahora.month - 1])
        selector_mes = ttk.Combobox(
            periodo, textvariable=mes_var, values=meses,
            state='readonly', width=15,
        )
        selector_mes.pack(side='left', padx=(0, ESPACIO_M))
        ttk.Label(periodo, text='Año', style='Field.TLabel').pack(
            side='left', padx=(0, ESPACIO_XS),
        )
        anio_var = tk.StringVar(value=str(ahora.year))
        ttk.Entry(
            periodo, textvariable=anio_var, width=8,
        ).pack(side='left')

        tarjetas = ttk.Frame(contenido, style='Tarjeta.TFrame')
        tarjetas.grid(row=3, column=0, sticky='ew', pady=(0, ESPACIO_M))
        metricas_vista = {}
        for indice, (clave, titulo) in enumerate((
            ('lotes', 'Lotes con actividad'),
            ('eventos', 'Movimientos del mes'),
            ('convertidas', 'Convertidas actuales*'),
            ('incidencias', 'Incidencias actuales*'),
        )):
            tarjetas.columnconfigure(indice, weight=1, uniform='reporte')
            tarjeta_metrica = ttk.Frame(
                tarjetas, style='Tarjeta.TFrame',
                padding=(ESPACIO_S, ESPACIO_S),
                relief='solid', borderwidth=1,
            )
            tarjeta_metrica.grid(
                row=0, column=indice, sticky='nsew',
                padx=(0 if indice == 0 else ESPACIO_XS,
                      0 if indice == 3 else ESPACIO_XS),
            )
            ttk.Label(
                tarjeta_metrica, text=titulo, style='CardHint.TLabel',
                wraplength=120,
            ).pack(anchor='w')
            valor = ttk.Label(
                tarjeta_metrica, text='—', style='Numero.TLabel',
            )
            valor.pack(anchor='w', pady=(ESPACIO_XS, 0))
            metricas_vista[clave] = valor

        resumen_lotes = ttk.Label(
            contenido, text='Lotes incluidos', style='Field.TLabel',
        )
        resumen_lotes.grid(row=4, column=0, sticky='w')
        vista_lotes = ttk.Label(
            contenido, text='Selecciona un mes para ver los lotes.',
            style='CardHint.TLabel', wraplength=570, justify='left',
        )
        vista_lotes.grid(row=5, column=0, sticky='ew', pady=(ESPACIO_XS, ESPACIO_M))
        estado_vista = tk.Label(
            contenido, text='', anchor='w', justify='left',
            wraplength=570, padx=ESPACIO_S, pady=ESPACIO_S,
            background=SUPERFICIE_ALT, foreground=TEXTO_SECUNDARIO,
            font=(FUENTE, TAM_CUERPO),
        )
        estado_vista.grid(row=6, column=0, sticky='ew')
        ttk.Label(
            contenido,
            text='* Los datos de conversión e incidencias son el estado actual. El PDF se guardará en Descargas.',
            style='CardHint.TLabel',
        ).grid(row=7, column=0, sticky='w', pady=(ESPACIO_S, 0))

        acciones = ttk.Frame(contenido, style='Tarjeta.TFrame')
        acciones.grid(row=8, column=0, sticky='e', pady=(ESPACIO_M, 0))
        ttk.Button(
            acciones, text='Cancelar', style='Quiet.TButton',
            command=ventana.destroy,
        ).pack(side='left', padx=(0, ESPACIO_S))

        def actualizar_vista(*_):
            try:
                anio = int(anio_var.get().strip())
                if not 1 <= anio <= 9999:
                    raise ValueError
            except ValueError:
                for etiqueta in metricas_vista.values():
                    etiqueta.configure(text='—')
                vista_lotes.configure(text='Escribe un año válido para consultar el periodo.')
                estado_vista.configure(
                    text='El año debe estar entre 1 y 9999.',
                    background=ADVERTENCIA_SUAVE, foreground=ADVERTENCIA,
                )
                btn_descargar.configure(state='disabled')
                return

            mes = meses.index(mes_var.get()) + 1
            try:
                datos = datos_reporte_actividad_mensual(
                    self.lotes, anio, mes,
                )
            except ValueError as exc:
                for etiqueta in metricas_vista.values():
                    etiqueta.configure(text='—')
                vista_lotes.configure(text='No se pudo leer la actividad de los lotes.')
                estado_vista.configure(
                    text=str(exc),
                    background=ERROR_SUAVE, foreground=ERROR,
                )
                btn_descargar.configure(state='disabled')
                return

            for clave, etiqueta in metricas_vista.items():
                etiqueta.configure(text=f"{datos['resumen'][clave]:,}")
            if not datos['eventos']:
                vista_lotes.configure(text='No hay lotes con actividad registrada en este periodo.')
                estado_vista.configure(
                    text=f'No se puede generar el reporte: no hubo lotes con actividad en {mes_var.get()} {anio}. Prueba otro mes.',
                    background=ADVERTENCIA_SUAVE, foreground=ADVERTENCIA,
                )
                btn_descargar.configure(state='disabled')
                return

            muestras = [
                f'{lote.id} · {os.path.basename(lote.fuente)} · {ESTADOS[lote.estado]}'
                for lote in datos['lotes'][:3]
            ]
            restantes = len(datos['lotes']) - len(muestras)
            if restantes:
                muestras.append(f'+ {restantes:,} lotes más')
            vista_lotes.configure(text='\n'.join(muestras))
            estado_vista.configure(
                text=f'Listo: {datos["resumen"]["eventos"]:,} movimientos de {datos["resumen"]["lotes"]:,} lotes. El PDF incluirá el resumen actual y el detalle cronológico del mes.',
                background=EXITO_SUAVE, foreground=EXITO,
            )
            btn_descargar.configure(state='normal')

        def descargar_pdf():
            try:
                anio = int(anio_var.get().strip())
            except ValueError:
                actualizar_vista()
                return
            mes = meses.index(mes_var.get()) + 1
            try:
                datos = datos_reporte_actividad_mensual(
                    self.lotes, anio, mes,
                )
            except ValueError as exc:
                messagebox.showerror(
                    'No se pudo leer la actividad', str(exc),
                    parent=ventana,
                )
                return
            if not datos['eventos']:
                actualizar_vista()
                return

            carpeta_descargas = next(
                (
                    carpeta for carpeta in (
                        Path.home() / 'Downloads',
                        Path.home() / 'Descargas',
                    )
                    if carpeta.is_dir()
                ),
                None,
            )
            ruta_elegida_manualmente = False
            if carpeta_descargas is None:
                carpeta_descargas = Path.home() / 'Downloads'
                try:
                    carpeta_descargas.mkdir(parents=True, exist_ok=True)
                except OSError:
                    ruta_elegida = filedialog.asksaveasfilename(
                        parent=ventana, title='Guardar reporte PDF',
                        initialfile=f'Reporte_actividad_{anio}_{mes:02d}.pdf',
                        defaultextension='.pdf',
                        filetypes=[('Documento PDF', '*.pdf')],
                    )
                    if not ruta_elegida:
                        return
                    ruta_pdf = Path(ruta_elegida)
                    if ruta_pdf.suffix.lower() != '.pdf':
                        ruta_pdf = ruta_pdf.with_suffix('.pdf')
                    ruta_elegida_manualmente = True
                else:
                    ruta_pdf = carpeta_descargas / (
                        f'Reporte_actividad_{anio}_{mes:02d}.pdf'
                    )
            else:
                ruta_pdf = carpeta_descargas / (
                    f'Reporte_actividad_{anio}_{mes:02d}.pdf'
                )
            if not ruta_elegida_manualmente and ruta_pdf.exists():
                copia = 2
                while ruta_pdf.exists():
                    ruta_pdf = carpeta_descargas / (
                        f'Reporte_actividad_{anio}_{mes:02d}_{copia}.pdf'
                    )
                    copia += 1

            estado_vista.configure(
                text=f'Generando PDF en {ruta_pdf.parent}...',
                background=INFO_SUAVE, foreground=INFO,
            )
            ventana.update_idletasks()
            try:
                crear_reporte_actividad_mensual_pdf(
                    ruta_pdf, self.lotes, anio, mes,
                )
            except (OSError, ValueError, LayoutError) as exc:
                messagebox.showerror(
                    'No se pudo crear el PDF',
                    f'No se pudo crear o guardar el reporte: {exc}',
                    parent=ventana,
                )
                return

            ventana.destroy()
            try:
                abierto = webbrowser.open(ruta_pdf.resolve().as_uri())
            except (webbrowser.Error, OSError) as exc:
                messagebox.showwarning(
                    'PDF guardado',
                    f'El PDF se guardó, pero no se pudo abrir automáticamente: {exc}\n\n{ruta_pdf}',
                    parent=self,
                )
                return
            if abierto:
                messagebox.showinfo(
                    'PDF listo',
                    f'El reporte mensual se guardó y se abrió:\n{ruta_pdf}',
                    parent=self,
                )
            else:
                messagebox.showwarning(
                    'PDF guardado',
                    f'El PDF se guardó, pero no se pudo abrir automáticamente:\n{ruta_pdf}',
                    parent=self,
                )

        btn_descargar = ttk.Button(
            acciones, text='Descargar PDF', style='Primary.TButton',
            command=descargar_pdf, state='disabled',
        )
        btn_descargar.pack(side='left')
        selector_mes.bind('<<ComboboxSelected>>', actualizar_vista)
        anio_var.trace_add('write', actualizar_vista)
        actualizar_vista()
        ventana.update_idletasks()
        x = max(
            0, (ventana.winfo_screenwidth() - ventana.winfo_reqwidth()) // 2,
        )
        y = max(
            0, (ventana.winfo_screenheight() - ventana.winfo_reqheight()) // 2,
        )
        ventana.geometry(f'+{x}+{y}')
        ventana.grab_set()

    def seleccionar_real(self, identificador):
        """Ubica y selecciona un lote del historial real."""
        self.demo.set(False)
        self.filtro.set('Todos')
        self.filtro_periodo.set('Todo el historial')
        self.orden.set('Más recientes')
        self.consulta.set('')
        self.actualizar(identificador)
        self._mostrar_vista('historial')
        self._mostrar_pagina_historial('detalle')

    def _pintar_tabla(self):
        """Rellena la tabla con los lotes de la página actual."""
        seleccion_anterior = self.seleccionado
        self.tabla.delete(*self.tabla.get_children())
        for estado, colores in COLORES_ESTADO_LOTE.items():
            self.tabla.tag_configure(
                estado, foreground=colores['texto'],
                font=(FUENTE, TAM_CUERPO, 'bold'),
            )
        consulta = self.consulta.get().strip().casefold()
        visibles = []
        lotes_visibles = filtrar_lotes(
            self.lotes, estado=self.filtro.get(),
            periodo=self.filtro_periodo.get(), orden=self.orden.get(),
        )
        for lote in lotes_visibles:
            if consulta and consulta not in (lote.id + ' ' + lote.fuente).casefold():
                continue
            self.tabla.insert(
                '', 'end', iid=lote.id,
                values=(
                    f'{lote.id} · {os.path.basename(lote.fuente)}',
                    ESTADOS[lote.estado], f'{lote.progreso:g} %',
                    f'{lote.total_recibidos:,}', f'{lote.total_objetivo:,}',
                    f'{lote.correctos:,}',
                ),
                tags=(lote.estado,),
            )
            visibles.append(lote.id)
        if self.seleccionado in visibles:
            self.tabla.selection_set(self.seleccionado)
        else:
            self.seleccionado = visibles[0] if visibles else None
            if self.seleccionado:
                self.tabla.selection_set(self.seleccionado)
        if self.seleccionado != seleccion_anterior:
            self._pintar_detalle()
        self.lbl_conteo_historial.configure(
            text=f'{len(visibles)} de {len(self.lotes)} lotes',
        )
        if not self.lotes:
            mensaje_historial = (
                'Todavía no hay migraciones registradas. Selecciona «Nueva migración» '
                'para conectar el catálogo y comenzar.'
            )
        elif not visibles:
            mensaje_historial = (
                'No hay lotes que coincidan con estos filtros. Prueba otro estado, periodo o búsqueda.'
            )
        else:
            mensaje_historial = (
                'Selecciona un lote y pulsa «Ver detalle» para consultar sus resultados. '
                'También puedes abrirlo con doble clic.'
            )
        self.sin_lotes.config(text=mensaje_historial)
        if visibles:
            self.sin_lotes.grid_remove()
        else:
            self.sin_lotes.grid()

    def _seleccionar(self, _evento=None):
        seleccion = self.tabla.selection()
        if seleccion:
            self.seleccionado = seleccion[0]
            self._pintar_detalle()

    def _abrir_detalle(self):
        if self.lote_actual():
            self._mostrar_pagina_historial('detalle')

    def lote_actual(self):
        return next((lote for lote in self.lotes if lote.id == self.seleccionado), None)

    def _pintar_detalle(self):
        """Actualiza la información y las acciones del lote seleccionado."""
        lote = self.lote_actual()
        if lote is None:
            self.identificador.config(text='Ningún lote seleccionado')
            self.nombre.config(text='Todo listo para comenzar')
            for etiqueta in (self.estado, self.etapa, self.conteos, self.siguiente, self.actualizado):
                etiqueta.config(text='')
            for valor in self.metricas_lote.values():
                valor.config(text='—')
            animar_valor(self.barra, 0)
            self._actualizar_texto_lote('incidencias', '')
            self._actualizar_texto_lote('actividad', '')
            self.btn_abrir_detalle.master.grid_remove()
        else:
            self.btn_abrir_detalle.master.grid()
            self.identificador.config(text=lote.id)
            self.nombre.config(text=os.path.basename(lote.fuente))
            self.btn_reprocesar.configure(
                text=('Completar fichas pendientes'
                      if lote.pendientes else 'Reintentar fichas con error'),
            )
            colores_estado = {
                'en_espera': TEXTO_ESTADO_ESPERA,
                'en_proceso': TEXTO_PRIMARIO,
                'concluido': EXITO,
                'con_incidencias': ADVERTENCIA,
                'detenido': ERROR,
            }
            self.estado.config(
                text=ESTADOS[lote.estado],
                foreground=colores_estado[lote.estado],
            )
            inicio = (datetime.fromisoformat(lote.iniciado_en).strftime('%d/%m/%Y %H:%M')
                      if lote.iniciado_en else '')
            usuario = f'Ejecutada por {lote.usuario}' if lote.usuario else 'Usuario sin registrar'
            self.etapa.config(text=(
                usuario
                + (f' · Colección {lote.numero_coleccion}' if lote.numero_coleccion else '')
                + (f' · {inicio}' if inicio else '')
                + f'\n{ETAPAS[lote.etapa]}'
            ))
            animar_valor(self.barra, lote.progreso)
            bloqueos = lote.bloqueos_marc
            anteriores = self._conteos_anteriores.get(lote.id)
            if bloqueos is None and anteriores is not None:
                bloqueos = anteriores[0]
            self.conteos.config(text=(
                f'Procesadas  {lote.procesados:,} / {lote.total_objetivo:,}  ·  {lote.progreso:g} %\n'
                f'Ejemplares guardados  {lote.ejemplares:,}'
                + (f'\nGuardadas con errores por corregir  {bloqueos:,}' if bloqueos is not None else '')
            ))
            for campo, valor in self.metricas_lote.items():
                valor.config(text=f'{getattr(lote, campo):,}')
            pasos = {
                'en_espera': 'Valida las conexiones y ejecuta este lote.',
                'en_proceso': 'Migración en curso. El avance se actualiza automáticamente.',
                'concluido': 'Migración terminada. Revisa las fichas y confirma la revisión para descargarlas.',
                'con_incidencias': 'Revisa las fichas y confirma la revisión antes de descargarlas. Consulta los problemas si los hay.',
                'detenido': 'Avance conservado. Este lote no se reanuda automáticamente.',
            }
            siguiente = pasos[lote.estado]
            if lote.procesados and not lote.correctos:
                if lote.errores:
                    siguiente = 'Revisa las fichas que no se pudieron guardar y vuelve a intentar cuando se resuelva el problema.'
                elif lote.omitidos:
                    siguiente = 'Las fichas ya estaban guardadas. Abre el lote anterior para revisarlas.'
            elif lote.correctos and not self.politica(lote, self.demo.get())['revision']:
                siguiente += ' Para editar, usa el destino del lote y un perfil de Revisión, Aprobación o Administración.'
            if lote.lote_origen:
                siguiente = f'Reprocesamiento de {lote.lote_origen}. {siguiente}'
            self.siguiente.config(text=siguiente)
            self.actualizado.config(text='Última actualización: ' + datetime.fromisoformat(lote.actualizado_en).strftime('%d/%m/%Y %H:%M:%S'))
            self._actualizar_texto_lote('incidencias', texto_incidencias_lote(lote, anteriores, self.mostrar_advertencias.get()))
            if self._detalle_actual == 'incidencias' and self._historial_pagina_actual == 'detalle':
                self._consultar_bloqueos_anteriores()
            tecnico = (
                f'Lote {lote.id}\n'
                f'Versión del mapeo: {lote.version_mapeo or "Sin registrar"}\n'
                f'Huella del mapeo: {lote.huella_mapeo or "Sin registrar"}\n\n'
            )
            eventos = '\n\n'.join(
                f'{item["fecha"]}\n{item["mensaje"]}'
                for item in reversed(lote.actividad)
            )
            self._actualizar_texto_lote('actividad', tecnico + eventos)
        politica = self.politica(lote, self.demo.get())
        if lote and lote.revision_confirmada_en and not self.demo.get():
            self.siguiente.configure(text=(
                'Revisión confirmada. Ya puedes descargar las fichas.'
                if politica['exportar']
                else 'La revisión quedó registrada, pero aún no se pueden descargar las fichas. Atiende los problemas del lote.'
            ))
        principal = next(
            (accion for accion in ('detener', 'iniciar') if politica[accion]),
            None,
        )
        if principal is None and politica['exportar']:
            principal = 'exportar'
        elif principal is None and politica['revision'] and not (
                lote and lote.revision_confirmada_en):
            principal = 'revision'
        elif principal is None:
            principal = next(
                (accion for accion in ('incidencias', 'reprocesar', 'resumen')
                 if politica[accion]),
                None,
            )
        botones_accion = (
            ('iniciar', self.btn_iniciar), ('detener', self.btn_detener),
            ('reprocesar', self.btn_reprocesar),
            ('exportar', self.btn_exportar),
            ('incidencias', self.btn_incidencias), ('resumen', self.btn_resumen),
            ('revision', self.btn_revisar_detalle),
        )
        visibles = []
        for accion, boton in botones_accion:
            if politica[accion]:
                visibles.append((accion, boton))
            else:
                boton.configure(state='disabled')
                boton.grid_remove()
        for indice, (accion, boton) in enumerate(visibles):
            boton.configure(
                state='normal',
                style='Primary.TButton' if accion == principal else 'TButton',
            )
            boton.grid(
                row=indice // 2, column=indice % 2, sticky='ew',
                columnspan=1, padx=(0, ESPACIO_S), pady=ESPACIO_XS,
            )
        if politica['revision']:
            self.btn_revisar.master.grid()
            self.btn_revisar.configure(state='normal')
            self.btn_revisar_incidencias.grid()
        else:
            self.btn_revisar.master.grid_remove()
            self.btn_revisar_incidencias.grid_remove()
            self.btn_revisar.configure(state='disabled')
        self.btn_revisar_incidencias.configure(
            state='normal' if politica['revision'] else 'disabled',
        )
        self.btn_nueva_migracion.configure(
            state='normal' if politica.get('nueva_migracion', False) else 'disabled',
        )
        self.btn_abrir_detalle.configure(
            state='normal' if lote else 'disabled',
        )
        aviso_destino = politica.get('aviso_destino_revision')
        if aviso_destino:
            self.aviso_destino_revision.configure(text=aviso_destino)
            self.aviso_destino_revision.grid()
        else:
            self.aviso_destino_revision.grid_remove()
        solicitada = politica['detencion_solicitada']
        self.btn_detener.configure(text='Deteniendo…' if solicitada else 'Detener migración')
        if solicitada:
            self.siguiente.configure(text='Detención solicitada. Se terminará la ficha u operación en curso antes de guardar el último avance.')
        self._notificar_ruta()

    def _actualizar_texto_lote(self, clave, contenido):
        texto = getattr(self, f'txt_{clave}_lote')
        texto.configure(state='normal')
        texto.delete('1.0', tk.END)
        texto.insert('1.0', contenido or texto.mensaje_vacio)
        texto.configure(state='disabled')

    def _iniciar(self):
        lote = self.lote_actual()
        if self.politica(lote, self.demo.get())['iniciar']:
            self.iniciar(lote.id)

    def _exportar(self):
        lote = self.lote_actual()
        if self.politica(lote, self.demo.get())['exportar']:
            self.exportar(lote.id)

    def _revisar(self):
        """Abre la revisión individual y prepara la carga paginada de fichas."""
        lote = self.lote_actual()
        if not lote or not self.politica(lote, self.demo.get())['revision']:
            return
        # La paginación evita consultar todo el lote de una vez.
        tamano_pagina = 50
        try:
            perfil = self.framework()
            registros = self.revisar(lote.id, 0, tamano_pagina)
            if registros is None:
                return
        except Exception as exc:
            messagebox.showerror(
                'No se pudieron consultar los registros', mensaje_error(exc, 'No se pudieron cargar las fichas. Revisa la conexión del lote e inténtalo de nuevo.'), parent=self,
            )
            return

        raiz = self.winfo_toplevel()
        estado_ventana_previo = raiz.state()
        geometria_previa = raiz.geometry()
        maximizada_por_revision = (
            raiz.winfo_viewable() and estado_ventana_previo != 'zoomed'
        )
        if maximizada_por_revision:
            raiz.state('zoomed')

        ventana = ttk.Frame(self._historial_contenedor, style='Panel.TFrame')
        ventana.grid(row=0, column=0, sticky='nsew')
        self._historial_paginas['revision'] = ventana
        ventana.columnconfigure(0, weight=1)
        ventana.rowconfigure(2, weight=1)
        ruta_revision = ttk.Frame(ventana, style='Panel.TFrame')
        ruta_revision.grid(row=0, column=0, sticky='ew', padx=ESPACIO_M, pady=(0, ESPACIO_S))
        ruta_revision.columnconfigure(1, weight=1)
        cabecera_revision = ttk.Frame(ventana, style='Panel.TFrame')
        cabecera_revision.grid(row=1, column=0, sticky='ew', padx=ESPACIO_M)
        cabecera_revision.columnconfigure(1, weight=1)
        crear_icono(
            cabecera_revision, 'file', color=TEXTO_PRIMARIO, size=24, fondo=FONDO,
        ).grid(row=0, column=0, rowspan=2, sticky='w', padx=(0, ESPACIO_S))
        ttk.Label(
            cabecera_revision, text='Revisión individual de fichas',
            style='Titulo.Panel.TLabel',
        ).grid(row=0, column=1, sticky='w', pady=(8, 2))
        ttk.Label(
            cabecera_revision,
            text=f'{lote.id} · {os.path.basename(lote.fuente)}  —  '
                 'Selecciona una ficha para revisar sus campos.',
            style='Panel.TLabel',
        ).grid(row=1, column=1, sticky='w', pady=(0, 4))

        cambios_aplicados = False

        def cerrar_revision():
            """Cierra la revisión y coordina la actualización del panel."""
            self._historial_paginas.pop('revision', None)
            ventana.destroy()
            if cambios_aplicados:
                self.actualizar(seleccionar=lote.id)
            self._mostrar_pagina_historial('detalle')
            self._cabecera_panel.grid()
            self._flow_panel.grid_remove()
            if self.demo.get():
                self.aviso.grid()
            else:
                self.aviso.grid_remove()
            self._navegacion_panel.grid()
            if maximizada_por_revision:
                raiz.state('normal')
                raiz.geometry(geometria_previa)

        ruta_texto = f'Inicio  ›  Historial  ›  {lote.id}  ›  Revisión'
        texto_pendientes = tk.StringVar(ventana)
        texto_ruta = tk.StringVar(ventana, value=ruta_texto)

        def actualizar_pendientes(*, exigir=False):
            """Consulta cuántas propuestas del lote faltan por resolver."""
            try:
                cantidad = self.contar_pendientes(lote.id)
                texto_pendientes.set(f'Propuestas pendientes: {cantidad:,}')
            except Exception:
                texto_pendientes.set('No se pudo consultar el número de propuestas pendientes.')
                if exigir:
                    raise
            finally:
                texto_ruta.set(f'{ruta_texto}   ·   {texto_pendientes.get()}')
            if exigir:
                comprobar_propuestas_resueltas(cantidad)

        def confirmar_revision():
            """Solicita la confirmación y refresca la evidencia del lote."""
            if self.confirmar_revision is None:
                messagebox.showerror(
                    'No se pudo confirmar la revisión',
                    'No está disponible la confirmación de revisión. Actualiza la pantalla e inténtalo de nuevo.',
                    parent=ventana,
                )
                return
            try:
                actualizar_pendientes(exigir=True)
            except Exception as exc:
                messagebox.showwarning('Revisión pendiente', mensaje_error(exc,
                                       'No se pudieron comprobar las propuestas del lote. Revisa la conexión y vuelve a intentarlo.'),
                                       parent=ventana)
                return
            if not messagebox.askyesno(
                'Confirmar revisión',
                f'¿Confirmas que terminaste de revisar el lote {lote.id}? '
                'Se generará la constancia en PDF.',
                parent=ventana,
            ):
                return
            try:
                self.confirmar_revision(lote.id)
            except Exception as exc:
                actualizar_pendientes()
                messagebox.showerror(
                    'No se pudo confirmar la revisión',
                    mensaje_error(exc, 'No se guardó la confirmación. Comprueba tu acceso y vuelve a intentarlo.'),
                    parent=ventana,
                )
                return
            cerrar_revision()
            self.actualizar(seleccionar=lote.id)

        ttk.Button(
            ruta_revision, text='← Volver al lote',
            command=cerrar_revision, style='Primary.TButton',
        ).grid(row=0, column=0, sticky='w', padx=(0, ESPACIO_M))
        ttk.Label(
            ruta_revision,
            textvariable=texto_ruta,
            style='Estado.TLabel',
        ).grid(row=0, column=1, sticky='w')
        puede_confirmar_revision = bool(
            self.confirmar_revision is not None
            and self.politica(lote, self.demo.get())['revision']
            and lote.estado in ('concluido', 'con_incidencias')
            and not lote.pendientes and lote.correctos
        )
        if puede_confirmar_revision:
            actualizar_pendientes()
            ttk.Button(
                ruta_revision, text='Confirmar revisión',
                command=confirmar_revision, style='Secondary.TButton',
            ).grid(row=0, column=2, sticky='e', padx=(ESPACIO_M, 0))
        navegacion_pagina = ttk.Frame(cabecera_revision, style='Panel.TFrame')
        navegacion_pagina.grid(row=1, column=2, sticky='e', padx=(ESPACIO_M, 0))
        navegacion_pagina.columnconfigure(1, weight=1)
        estado_pagina = ttk.Label(navegacion_pagina, style='Panel.TLabel')
        estado_pagina.grid(row=0, column=1, sticky='ew', padx=ESPACIO_XS)

        area = ttk.Panedwindow(ventana, orient='horizontal')
        area.grid(row=2, column=0, sticky='nsew', padx=12, pady=8)
        listado = ttk.Frame(area, padding=10, style='Tarjeta.TFrame')
        detalle = ttk.Frame(area, padding=10, style='Tarjeta.TFrame')
        area.add(listado, weight=1)
        area.add(detalle, weight=2)
        listado.columnconfigure(0, weight=1)
        listado.rowconfigure(1, weight=1)
        detalle.columnconfigure(0, weight=1)
        detalle.rowconfigure(2, weight=1)

        def ajustar_divisor():
            if not ventana.winfo_exists():
                return
            ancho = area.winfo_width()
            if ancho > 1:
                area.sashpos(0, min(330, max(180, int(ancho * 0.23))))

        ajuste_pendiente = ventana.after_idle(ajustar_divisor)
        busqueda_pendiente = None
        filtro_pendiente = None
        foco_pendiente = None

        def cancelar_temporizadores(evento):
            if evento.widget is ventana:
                for pendiente in (ajuste_pendiente, busqueda_pendiente, filtro_pendiente, foco_pendiente):
                    if pendiente is not None:
                        ventana.after_cancel(pendiente)
        ventana.bind('<Destroy>', cancelar_temporizadores, add='+')

        encabezado_lista = ttk.Frame(listado, style='Tarjeta.TFrame')
        encabezado_lista.grid(row=0, column=0, sticky='ew', pady=(0, 8))
        crear_icono(
            encabezado_lista, 'database', color=TEXTO_PRIMARIO, size=18,
            fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        ttk.Label(
            encabezado_lista, text='Fichas del lote', style='Nombre.TLabel',
        ).pack(side='left')
        opciones_estado = {'Todas las fichas': None, 'Fichas con errores': 'Con errores',
                           'Fichas con advertencias': 'Con advertencias', 'Fichas válidas': 'Válida'}
        selector_estado = ttk.Combobox(encabezado_lista, state='readonly', values=list(opciones_estado), width=22)
        selector_estado.current(0)
        selector_estado.pack(side='bottom', anchor='w', before=encabezado_lista.winfo_children()[0],
                             pady=(ESPACIO_XS, 0))
        lista_registros = ttk.Treeview(
            listado, columns=('ficha', 'estado'),
            show='headings', selectmode='browse', style='Lotes.Treeview',
            # La lista se expande con la ventana sin empujar la paginación fuera.
            height=6,
        )
        for columna, titulo, ancho in (
            ('ficha', 'Ficha', 120),
            ('estado', 'Estado', 150),
        ):
            lista_registros.heading(columna, text=titulo)
            lista_registros.column(
                columna, width=ancho, minwidth=48, anchor='center',
            )
        lista_registros.grid(row=1, column=0, sticky='nsew')
        scroll_registros = ttk.Scrollbar(
            listado, orient='vertical', command=lista_registros.yview,
        )
        scroll_registros.grid(row=1, column=1, sticky='ns')
        lista_registros.configure(yscrollcommand=scroll_registros.set)

        encabezado_registro = ttk.Frame(detalle, style='Tarjeta.TFrame')
        encabezado_registro.grid(row=0, column=0, sticky='ew', pady=(0, 8))
        encabezado_registro.columnconfigure(1, weight=1)
        crear_icono(
            encabezado_registro, 'file', color=TEXTO_PRIMARIO, size=18,
            fondo=SUPERFICIE,
        ).grid(row=0, column=0, sticky='w', padx=(0, ESPACIO_XS))
        lbl_registro = ttk.Label(
            encabezado_registro,
            text='Selecciona un registro para revisar sus campos.',
            style='Nombre.TLabel',
        )
        lbl_registro.grid(row=0, column=1, sticky='w')
        acciones_revision = ttk.Frame(encabezado_registro, style='Tarjeta.TFrame')
        acciones_revision.grid(row=1, column=0, columnspan=3, sticky='w', pady=(5, 0))
        lbl_aviso_registro = ttk.Label(
            detalle, text='', style='Tarjeta.TLabel', wraplength=680,
        )
        lbl_aviso_registro.grid(row=1, column=0, sticky='w', pady=(0, 6))
        vistas_detalle = ttk.Notebook(detalle, style='Revision.TNotebook')
        vistas_detalle.grid(row=2, column=0, sticky='nsew')
        marco_campos = ttk.Frame(vistas_detalle, padding=8)
        marco_ejemplares = ttk.Frame(vistas_detalle, padding=8)
        marco_xml = ttk.Frame(vistas_detalle, padding=8)
        vistas_detalle.add(marco_campos, text='▤  Datos bibliográficos')
        tab_issues = ttk.Frame(vistas_detalle, padding=8)
        tab_issues.columnconfigure(0, weight=1)
        tab_issues.rowconfigure(0, weight=1)
        texto_issues = tk.Text(tab_issues, height=5, wrap='word', font=(FUENTE, TAM_CUERPO), padx=8, pady=8)
        texto_issues.grid(row=0, column=0, sticky='nsew')
        scroll_issues = ttk.Scrollbar(tab_issues, command=texto_issues.yview)
        scroll_issues.grid(row=0, column=1, sticky='ns')
        texto_issues.configure(yscrollcommand=scroll_issues.set, state='disabled')
        vistas_detalle.add(tab_issues, text='Incidencias de la ficha')
        vistas_detalle.add(marco_ejemplares, text='▦  Ejemplares')
        vistas_detalle.add(marco_xml, text='<>  Vista completa')
        for marco in (marco_campos, marco_ejemplares, marco_xml):
            marco.columnconfigure(0, weight=1)
        marco_campos.rowconfigure(0, weight=1)
        marco_ejemplares.rowconfigure(1, weight=1)
        marco_xml.rowconfigure(0, weight=1)

        tabla_campos = ttk.Treeview(
            marco_campos, columns=('etiqueta', 'indicadores', 'contenido'),
            show='headings', style='Lotes.Treeview', height=5,
        )
        for columna, titulo, ancho in (
            ('etiqueta', 'Campo', 75),
            ('indicadores', 'Detalle', 90),
            ('contenido', 'Contenido', 340),
        ):
            tabla_campos.heading(columna, text=titulo)
            tabla_campos.column(
                columna, width=ancho, minwidth=65,
                anchor='w' if columna == 'contenido' else 'center',
                stretch=columna == 'contenido',
            )
        tabla_campos.grid(row=0, column=0, sticky='nsew')
        scroll_campos = ttk.Scrollbar(
            marco_campos, orient='vertical', command=tabla_campos.yview,
        )
        scroll_campos.grid(row=0, column=1, sticky='ns')
        scroll_campos_x = ttk.Scrollbar(
            marco_campos, orient='horizontal', command=tabla_campos.xview,
        )
        scroll_campos_x.grid(row=1, column=0, sticky='ew')
        tabla_campos.configure(
            yscrollcommand=scroll_campos.set, xscrollcommand=scroll_campos_x.set,
        )

        campos_ejemplar = (
            ('num_adqui', 'Núm. adquisición'),
            ('biblioteca', 'Biblioteca'),
            ('branch_koha', 'Sucursal de destino'),
            ('volumen', 'Volumen'),
            ('ejemplar', 'Ejemplar'),
            ('tomo', 'Tomo'),
            ('accesible', 'Accesible'),
            ('fecha_ingreso', 'Fecha ingreso'),
            ('signatura', 'Signatura'),
        )
        tabla_ejemplares = ttk.Treeview(
            marco_ejemplares, columns=('dato', 'valor'), height=5,
            show='tree headings', style='Lotes.Treeview',
        )
        lbl_estado_ejemplares = ttk.Label(
            marco_ejemplares, text='', style='Panel.TLabel', wraplength=700,
        )
        lbl_estado_ejemplares.grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 7),
        )
        tabla_ejemplares.heading('#0', text='Ejemplar')
        tabla_ejemplares.column('#0', width=120, minwidth=95, stretch=False)
        tabla_ejemplares.heading('dato', text='Dato')
        tabla_ejemplares.column('dato', width=155, minwidth=115, stretch=False)
        tabla_ejemplares.heading('valor', text='Valor')
        tabla_ejemplares.column('valor', width=320, minwidth=200, stretch=True)
        tabla_ejemplares.grid(row=1, column=0, sticky='nsew')
        scroll_ejemplares = ttk.Scrollbar(
            marco_ejemplares, orient='vertical', command=tabla_ejemplares.yview,
        )
        scroll_ejemplares.grid(row=1, column=1, sticky='ns')
        tabla_ejemplares.configure(yscrollcommand=scroll_ejemplares.set)

        texto_xml = tk.Text(
            marco_xml, height=5, wrap='none', font=('Consolas', 10),
            background=FONDO_CAMPO_TEXTO, foreground=TEXTO,
            insertbackground=TEXTO_PRIMARIO, relief='flat',
            padx=10, pady=8,
        )
        texto_xml.grid(row=0, column=0, sticky='nsew')
        texto_xml_y = ttk.Scrollbar(
            marco_xml, orient='vertical', command=texto_xml.yview,
        )
        texto_xml_y.grid(row=0, column=1, sticky='ns')
        texto_xml_x = ttk.Scrollbar(
            marco_xml, orient='horizontal', command=texto_xml.xview,
        )
        texto_xml_x.grid(row=1, column=0, sticky='ew')
        texto_xml.configure(
            yscrollcommand=texto_xml_y.set, xscrollcommand=texto_xml_x.set,
            state='disabled',
        )

        def boton_con_icono(parent, nombre_icono, texto, comando, estado='normal'):
            grupo = ttk.Frame(parent, style='Tarjeta.TFrame')
            posicion = len(parent.winfo_children()) - 1
            grupo.grid(row=posicion // 2, column=posicion % 2, sticky='w', padx=(0, ESPACIO_S), pady=2)
            icono = crear_icono(
                grupo, nombre_icono, color=TEXTO_PRIMARIO, size=16, fondo=SUPERFICIE,
            )
            icono.pack(side='left', padx=(0, ESPACIO_XS))
            boton = ttk.Button(
                grupo, text=texto, command=comando, state=estado,
                style='RevisionAction.TButton',
            )
            boton.pack(side='left')
            icono.configure(cursor='hand2')
            icono.bind('<Button-1>', lambda _evento: boton.invoke())
            return boton

        inicio_pagina = 0
        filtro_activo = None
        indice_estados = None
        generacion_filtro = 0
        refrescar_revision = False
        registros_actuales = []
        registro_seleccionado = [None]

        def abrir_pagina_auxiliar(clave, titulo, nombre_icono):
            pagina = ttk.Frame(self._historial_contenedor, style='Panel.TFrame')
            pagina.grid(row=0, column=0, sticky='nsew')
            pagina.columnconfigure(0, weight=1)
            pagina.rowconfigure(1, weight=1)
            self._historial_paginas[clave] = pagina
            encabezado = ttk.Frame(pagina, style='Panel.TFrame')
            encabezado.grid(row=0, column=0, sticky='ew', padx=ESPACIO_M)
            encabezado.columnconfigure(1, weight=1)
            crear_icono(
                encabezado, nombre_icono, color=TEXTO_PRIMARIO, size=24, fondo=FONDO,
            ).grid(row=0, column=0, sticky='w', padx=(0, ESPACIO_S))
            ttk.Label(
                encabezado, text=titulo, style='Titulo.Panel.TLabel',
            ).grid(row=0, column=1, sticky='w', pady=ESPACIO_S)
            ttk.Button(
                encabezado, text='← Volver a revisión',
                command=lambda: cerrar_pagina_auxiliar(clave, pagina),
                style='Secondary.TButton',
            ).grid(row=0, column=2, sticky='e')
            contenido = ttk.Frame(pagina, style='Panel.TFrame', padding=ESPACIO_M)
            contenido.grid(row=1, column=0, sticky='nsew')
            contenido.columnconfigure(0, weight=1)
            contenido.rowconfigure(1, weight=1)
            self._mostrar_pagina_historial(clave)
            return contenido, pagina

        def cerrar_pagina_auxiliar(clave, pagina):
            nonlocal refrescar_revision
            if self._historial_paginas.get(clave) is pagina:
                self._historial_paginas.pop(clave)
            pagina.destroy()
            self._mostrar_pagina_historial('revision')
            if clave == 'propuestas' and refrescar_revision:
                refrescar_revision = False
                aplicar_filtro(conservar=True)

        def mostrar_registro(_evento=None):
            """Actualiza los datos bibliográficos, ejemplares e incidencias de la ficha."""
            seleccion = lista_registros.selection()
            if not seleccion:
                return
            registro = next(
                (item for item in registros_actuales
                 if str(item['id_ficha_acceso']) == seleccion[0]),
                None,
            )
            if registro is None:
                return
            registro_seleccionado[0] = registro
            boton_editar.configure(state='normal' if politica_revision.get('proponer_correccion') else 'disabled')
            boton_observaciones.configure(
                state='normal' if self.politica(
                    lote, self.demo.get(),
                ).get('registrar_observacion') else 'disabled',
            )
            issues = registro['incidencias_actuales']
            texto_issues.configure(state='normal')
            texto_issues.delete('1.0', 'end')
            detalle_avisos, cantidad = texto_revision(issues, registro.get('motivos_migracion', []))
            texto_issues.insert('1.0', detalle_avisos)
            texto_issues.configure(state='disabled')
            vistas_detalle.tab(tab_issues, text=f'Incidencias ({cantidad})')
            lbl_registro.config(
                text=f'Ficha {registro["id_ficha_acceso"]} · '
                     f'Código de registro: {registro.get("id_control") or "Sin valor"} · '
                     f'{estado_ficha(issues)}',
            )
            tabla_campos.delete(*tabla_campos.get_children())
            tabla_ejemplares.delete(*tabla_ejemplares.get_children())
            lbl_estado_ejemplares.config(text='')
            texto_xml.configure(state='normal')
            texto_xml.delete('1.0', tk.END)
            texto_xml.configure(state='disabled')
            try:
                campos, aviso = campos_para_revision(registro)
            except ValueError as exc:
                campos = []
                aviso = 'No se pudieron mostrar los datos de esta ficha.'
                tabla_campos.insert(
                    '', 'end',
                    values=('—', '—', 'Datos no disponibles para esta ficha.'),
                )
            lbl_aviso_registro.config(
                text=aviso,
                foreground=ADVERTENCIA if aviso else TEXTO_MUTADO,
            )
            if campos:
                for campo in campos:
                    tabla_campos.insert(
                        '', 'end',
                        values=(
                            campo['etiqueta'], campo['indicadores'],
                            campo['contenido'],
                        ),
                    )
            ejemplares = registro.get('ejemplares', [])
            recuperados_marc = False
            if not ejemplares:
                try:
                    # MARC 952 es respaldo; no contiene todos los datos tabulares.
                    ejemplares = ejemplares_desde_registro_marc(registro)
                    recuperados_marc = bool(ejemplares)
                except ValueError as exc:
                    lbl_estado_ejemplares.config(
                        text='No se pudieron mostrar los ejemplares de esta ficha. Revisa sus datos.',
                        foreground=ADVERTENCIA,
                    )
            if registro.get('estado') == 'VALIDADO' and not recuperados_marc and ejemplares:
                lbl_estado_ejemplares.config(text='Se muestran los ejemplares del archivo original. En «Datos bibliográficos» puedes consultar los datos preparados para descargar.')
            elif recuperados_marc:
                lbl_estado_ejemplares.config(
                    text='No hay ejemplares guardados por separado. Se muestran los datos disponibles de la ficha; los datos originales del archivo no se pueden recuperar desde aquí.',
                    foreground=ADVERTENCIA,
                )
            elif ejemplares:
                lbl_estado_ejemplares.config(
                    text=f'{len(ejemplares):,} ejemplar(es) recuperado(s) del destino.',
                    foreground=TEXTO_SECUNDARIO,
                )
            elif not lbl_estado_ejemplares.cget('text'):
                lbl_estado_ejemplares.config(
                    text='No hay ejemplares guardados para esta ficha.',
                    foreground=TEXTO_SECUNDARIO,
                )
            for indice, ejemplar in enumerate(ejemplares, start=1):
                iid = f'ejemplar-{indice}'
                tabla_ejemplares.insert(
                    '', 'end', iid=iid, text=f'Ejemplar {indice}',
                    values=('', ''), open=True,
                )
                for clave, etiqueta in campos_ejemplar:
                    valor = ejemplar.get(clave)
                    tabla_ejemplares.insert(
                        iid, 'end', text='',
                        values=(etiqueta, '—' if valor is None or valor == '' else valor),
                    )
            texto_xml.configure(state='normal')
            texto_xml.delete('1.0', tk.END)
            texto_xml.insert(
                '1.0', registro.get('marca_marcxml') or
                'No hay una copia completa guardada para esta ficha.',
            )
            texto_xml.configure(state='disabled')

        def registrar_observacion():
            """Abre el formulario de observaciones para la ficha actual."""
            registro = registro_seleccionado[0]
            if (registro is None or not self.politica(
                    lote, self.demo.get()).get('registrar_observacion')):
                return
            dialogo, pagina_observaciones = abrir_pagina_auxiliar(
                'observaciones',
                f'Observaciones de la ficha {registro["id_ficha_acceso"]}',
                'activity',
            )
            ttk.Label(
                dialogo,
                text='Observaciones previas de esta ficha (autor, fecha y nota):',
                style='Panel.TLabel',
            ).grid(row=0, column=0, sticky='w', padx=12, pady=(12, 6))
            tabla_notas = ttk.Treeview(
                dialogo, columns=('fecha', 'usuario', 'nota'),
                show='headings', style='Lotes.Treeview',
            )
            for columna, titulo, ancho in (
                ('fecha', 'Fecha', 150), ('usuario', 'Usuario', 120),
                ('nota', 'Observación', 420),
            ):
                tabla_notas.heading(columna, text=titulo)
                tabla_notas.column(
                    columna, width=ancho, minwidth=90,
                    stretch=columna == 'nota',
                    anchor='w' if columna == 'nota' else 'center',
                )
            tabla_notas.grid(
                row=1, column=0, sticky='nsew', padx=12, pady=(0, 8),
            )
            notas_scroll = ttk.Scrollbar(
                dialogo, orient='vertical', command=tabla_notas.yview,
            )
            notas_scroll.grid(row=1, column=1, sticky='ns', pady=(0, 8))
            tabla_notas.configure(yscrollcommand=notas_scroll.set)

            def cargar_observaciones():
                """Recupera y presenta las observaciones guardadas."""
                try:
                    # El historial queda acotado a la ficha y al lote abiertos.
                    observaciones = self.listar_observaciones(
                        lote.id, registro['id_ficha_acceso'],
                    )
                except Exception as exc:
                    messagebox.showerror(
                        'No se pudieron consultar las observaciones',
                        mensaje_error(exc, 'No se pudieron cargar las observaciones. Revisa la conexión e inténtalo de nuevo.'), parent=dialogo,
                    )
                    return False
                tabla_notas.delete(*tabla_notas.get_children())
                for observacion in observaciones:
                    fecha = observacion['fecha']
                    tabla_notas.insert(
                        '', 'end',
                        values=(
                            fecha.strftime('%Y-%m-%d %H:%M:%S')
                            if hasattr(fecha, 'strftime') else str(fecha),
                            observacion['usuario'], observacion['observacion'],
                        ),
                    )
                return True

            ttk.Label(
                dialogo, text='Nueva observación (máximo 5000 caracteres):',
                style='Panel.TLabel',
            ).grid(row=2, column=0, sticky='w', padx=12, pady=(0, 4))
            texto_observacion = tk.Text(
                dialogo, height=4, wrap='word',
                font=(FUENTE, TAM_CUERPO), relief='solid', bd=1,
            )
            texto_observacion.grid(
                row=3, column=0, sticky='ew', padx=12,
            )

            def guardar_observacion():
                """Registra la observación introducida para la ficha."""
                texto = texto_observacion.get('1.0', 'end-1c')
                try:
                    self.registrar_observacion(
                        lote.id, registro['id_ficha_acceso'], texto,
                    )
                except Exception as exc:
                    messagebox.showerror(
                        'No se pudo guardar la observación', mensaje_error(exc, 'No se pudo guardar la observación. Revisa la conexión y vuelve a intentarlo.'),
                        parent=dialogo,
                    )
                    return
                texto_observacion.delete('1.0', tk.END)
                cargar_observaciones()

            botones_observacion = ttk.Frame(dialogo, padding=12)
            botones_observacion.grid(row=4, column=0, sticky='ew')
            ttk.Button(
                botones_observacion, text='Volver a revisión',
                command=lambda: cerrar_pagina_auxiliar(
                    'observaciones', pagina_observaciones,
                ),
            ).pack(side='right')
            ttk.Button(
                botones_observacion, text='Guardar observación',
                style='Primary.TButton', command=guardar_observacion,
            ).pack(side='right', padx=(0, 8))
            cargar_observaciones()

        def editar_registro():
            """Abre una copia editable de la ficha para proponer correcciones."""
            registro = registro_seleccionado[0]
            if (registro is None
                    or not self.politica(lote, self.demo.get()).get('proponer_correccion')):
                return
            record, aviso_edicion = record_para_edicion(registro)
            if aviso_edicion:
                messagebox.showwarning(
                    'Recuperación del registro', aviso_edicion, parent=ventana,
                )

            editor, pagina_editor = abrir_pagina_auxiliar(
                'editor',
                f'Proponer corrección · ficha {registro["id_ficha_acceso"]}',
                'settings',
            )
            editor.columnconfigure(0, weight=1)
            editor.rowconfigure(2, weight=1)
            aviso_editor = tk.StringVar()
            ttk.Label(
                editor,
                textvariable=aviso_editor,
                style='Panel.TLabel', wraplength=850,
            ).grid(row=0, column=0, sticky='w', padx=14, pady=(12, 8))
            leader_var = tk.StringVar(value=record.leader)
            leader_frame = ttk.Frame(editor, padding=(12, 4))
            leader_frame.grid(row=1, column=0, sticky='ew')
            ttk.Label(leader_frame, text='LDR (24 caracteres)').pack(side='left', padx=(0, 8))
            ttk.Entry(leader_frame, textvariable=leader_var, width=35).pack(side='left')

            marco_campos = ttk.Frame(editor, padding=12)
            marco_campos.grid(row=2, column=0, sticky='nsew')
            marco_campos.columnconfigure(0, weight=1)
            marco_campos.rowconfigure(0, weight=1)
            tabla_edicion = ttk.Treeview(
                marco_campos,
                columns=('tag', 'indicadores', 'contenido', 'revision'),
                show='headings', style='Lotes.Treeview',
            )
            for columna, titulo, ancho in (
                ('tag', 'Campo', 85), ('indicadores', 'Indicadores', 95),
                ('contenido', 'Contenido / subcampos', 460), ('revision', 'Revisión', 140),
            ):
                tabla_edicion.heading(columna, text=titulo)
                tabla_edicion.column(
                    columna, width=ancho, minwidth=75,
                    stretch=columna == 'contenido',
                    anchor='w' if columna == 'contenido' else 'center',
                )
            tabla_edicion.grid(row=0, column=0, sticky='nsew')
            edicion_scroll = ttk.Scrollbar(
                marco_campos, orient='vertical', command=tabla_edicion.yview,
            )
            edicion_scroll.grid(row=0, column=1, sticky='ns')
            edicion_scroll_x = ttk.Scrollbar(
                marco_campos, orient='horizontal', command=tabla_edicion.xview,
            )
            edicion_scroll_x.grid(row=1, column=0, sticky='ew')
            tabla_edicion.configure(
                yscrollcommand=edicion_scroll.set,
                xscrollcommand=edicion_scroll_x.set,
            )

            formulario = ttk.LabelFrame(
                editor, text='  Campo seleccionado o nuevo  ', padding=(12, 8),
            )
            formulario.grid(row=3, column=0, sticky='ew', padx=12)
            formulario.columnconfigure(3, weight=1)
            tag_var = tk.StringVar()
            indicadores_var = tk.StringVar()
            ttk.Label(formulario, text='Campo').grid(row=0, column=0, padx=(0, 5), sticky='w')
            ttk.Entry(formulario, textvariable=tag_var, width=8).grid(row=1, column=0, sticky='w')
            ttk.Label(
                formulario, text='Indicadores (# = espacio)',
            ).grid(row=0, column=1, padx=(12, 5), sticky='w')
            ttk.Entry(
                formulario, textvariable=indicadores_var, width=10,
            ).grid(row=1, column=1, sticky='w')
            ttk.Label(
                formulario, text='Contenido / subcampos ($a texto | $b texto)',
            ).grid(
                row=0, column=2, columnspan=2, padx=(12, 5), sticky='w',
            )
            contenido_editor = tk.Text(
                formulario, height=3, wrap='word',
                font=(FUENTE_MONO, TAM_CUERPO), background=FONDO_CAMPO_TEXTO,
                foreground=TEXTO, insertbackground=TEXTO_PRIMARIO,
                relief='solid', bd=1, padx=7, pady=5,
            )
            contenido_editor.grid(
                row=1, column=2, columnspan=2, sticky='ew',
                padx=(12, 0), pady=(2, 0),
            )

            campos_editables = list(record.fields)

            def firma_registro(registro_marc):
                """Representa el registro para comparar cambios hechos en el editor."""
                campos = []
                for campo in registro_marc.fields:
                    if campo.is_control_field():
                        indicadores = ()
                        contenido = campo.data
                    else:
                        indicadores = tuple(campo.indicators)
                        contenido = tuple(
                            (subcampo.code, subcampo.value)
                            for subcampo in campo.subfields
                        )
                    campos.append((campo.tag, indicadores, contenido))
                return str(registro_marc.leader), tuple(campos)

            firma_original = firma_registro(record)

            def registro_editado():
                """Reconstruye la ficha a partir de los campos editados."""
                propuesta = Record(force_utf8=True)
                propuesta.leader = leader_var.get()
                propuesta.fields = list(campos_editables)
                return propuesta

            def hay_cambios():
                """Comprueba si el contenido propuesto difiere del registro inicial."""
                return firma_registro(registro_editado()) != firma_original

            def presentar_campos(seleccionar=None):
                """Recarga la tabla de campos editables y sus avisos."""
                tabla_edicion.delete(*tabla_edicion.get_children())
                problemas = validar_ficha(registro_editado(), perfil)
                ocurrencias = {}
                for indice, campo in enumerate(campos_editables):
                    if campo.is_control_field():
                        indicadores, contenido = '', campo.data or ''
                    else:
                        indicadores = ''.join(
                            indicador.strip() or '#' for indicador in campo.indicators
                        )
                        contenido = texto_subcampos(campo)
                    ocurrencias[campo.tag] = ocurrencias.get(campo.tag, 0) + 1
                    del_campo = [i for i in problemas if i.campo == campo.tag
                                 and i.ocurrencia in (0, ocurrencias[campo.tag])]
                    tabla_edicion.insert(
                        '', 'end', iid=str(indice),
                        values=(campo.tag, indicadores, contenido, estado_ficha(del_campo)),
                    )
                primero = next((i for i in problemas if i.gravedad == ERROR_MARC), None)
                aviso_editor.set(f'{estado_ficha(problemas)} · {len(problemas)} incidencias'
                                 + (f' · {primero.texto()}' if primero else ''))
                if seleccionar is not None and 0 <= seleccionar < len(campos_editables):
                    tabla_edicion.selection_set(str(seleccionar))
                actualizar_modo_editor(seleccionar is not None)

            def limpiar_formulario():
                tag_var.set('')
                indicadores_var.set('')
                contenido_editor.delete('1.0', tk.END)
                seleccion = tabla_edicion.selection()
                if seleccion:
                    tabla_edicion.selection_remove(*seleccion)
                formulario_estado.config(text='')
                actualizar_modo_editor(False)

            def seleccionar_campo(_evento=None):
                """Carga en el formulario el campo seleccionado y su diagnóstico."""
                seleccion = tabla_edicion.selection()
                if not seleccion:
                    limpiar_formulario()
                    return
                campo = campos_editables[int(seleccion[0])]
                tag_var.set(campo.tag)
                if campo.is_control_field():
                    indicadores_var.set('')
                    contenido_editor.delete('1.0', tk.END)
                    contenido_editor.insert('1.0', campo.data or '')
                else:
                    indicadores_var.set(''.join(
                        indicador.strip() or '#' for indicador in campo.indicators
                    ))
                    contenido = texto_subcampos(campo)
                    contenido_editor.delete('1.0', tk.END)
                    contenido_editor.insert('1.0', contenido)
                num = sum(f.tag == campo.tag for f in campos_editables[:int(seleccion[0])+1])
                actuales = [i for i in validar_ficha(registro_editado(), perfil)
                            if i.campo == campo.tag and i.ocurrencia in (0, num)]
                formulario_estado.configure(text=mensaje_actual(actuales[0]) if actuales else '')
                actualizar_modo_editor(True)

            def campo_validado(indice=None):
                """Construye y comprueba el campo antes de insertarlo o reemplazarlo."""
                campo = campo_desde_editor(
                    tag_var.get(), indicadores_var.get(),
                    contenido_editor.get('1.0', 'end-1c'),
                )

                if not es_repetible(campo.tag, perfil) and any(
                        f.tag == campo.tag for pos, f in enumerate(campos_editables) if pos != indice):
                    raise ValueError(f'{campo.tag} no es repetible.')
                return campo

            def guardar_campo():
                """Aplica el cambio a la copia de trabajo del editor."""
                seleccion = tabla_edicion.selection()
                indice = int(seleccion[0]) if seleccion else None
                try:
                    campo = campo_validado(indice)
                except ValueError as exc:
                    messagebox.showerror('Campo no válido', mensaje_error(exc, 'Revisa el número del campo, sus indicadores y su contenido antes de guardarlo.'), parent=editor)
                    return
                if indice is None:
                    campos_editables.append(campo)
                    indice = len(campos_editables) - 1
                else:
                    campos_editables[indice] = campo
                presentar_campos(indice)

            def eliminar_campo():
                """Retira el campo seleccionado de la copia de trabajo."""
                seleccion = tabla_edicion.selection()
                if not seleccion:
                    messagebox.showwarning(
                        'Selecciona un campo', 'Selecciona el campo que deseas quitar.',
                        parent=editor,
                    )
                    return
                indice = int(seleccion[0])
                del campos_editables[indice]
                presentar_campos()
                limpiar_formulario()

            def nuevo_campo():
                limpiar_formulario()

            tabla_edicion.bind('<<TreeviewSelect>>', seleccionar_campo)
            acciones_campo = ttk.Frame(editor, padding=(12, 8))
            acciones_campo.grid(row=4, column=0, sticky='ew')
            acciones_campo.columnconfigure(3, weight=1)
            boton_nuevo = ttk.Button(
                acciones_campo, text='Nuevo campo', command=nuevo_campo,
            )
            boton_nuevo.grid(row=0, column=0, padx=(0, 6), sticky='w')
            boton_nuevo.grid_remove()
            boton_guardar = ttk.Button(
                acciones_campo, text='Agregar campo', command=guardar_campo,
            )
            boton_guardar.grid(row=0, column=0, sticky='w')
            boton_quitar = ttk.Button(
                acciones_campo, text='Quitar campo', command=eliminar_campo,
            )
            boton_quitar.grid(row=0, column=2, padx=(6, 0), sticky='w')
            boton_quitar.grid_remove()
            formulario_estado = ttk.Label(
                acciones_campo, style='Panel.TLabel',
            )
            formulario_estado.grid(row=0, column=3, padx=8, sticky='w')
            formulario_estado.configure(wraplength=280)

            def actualizar_modo_editor(campo_seleccionado):
                if campo_seleccionado:
                    boton_nuevo.grid()
                    boton_guardar.configure(text='Guardar cambios')
                    boton_guardar.grid_configure(column=1, padx=(0, 6))
                    boton_quitar.grid()
                    formulario_estado.grid_configure(column=3)
                else:
                    boton_nuevo.grid_remove()
                    boton_guardar.configure(text='Agregar campo')
                    boton_guardar.grid_configure(column=0, padx=0)
                    boton_quitar.grid_remove()
                    formulario_estado.grid_configure(column=2)
                actualizar_estado_envio()

            def enviar_propuesta():
                """Valida la ficha editada y envía sus copias como una propuesta."""
                nonlocal cambios_aplicados
                seleccion = tabla_edicion.selection()
                if seleccion:
                    activo = campos_editables[int(seleccion[0])]
                    try:
                        pendiente = campo_desde_editor(tag_var.get(), indicadores_var.get(), contenido_editor.get('1.0', 'end-1c'))
                        if pendiente != activo and str(pendiente) != str(activo):
                            raise ValueError('Guarda los cambios del campo antes de enviar.')
                    except ValueError as exc:
                        messagebox.showwarning('Campo pendiente', mensaje_error(exc, 'Revisa el campo que estás editando antes de enviar la corrección.'), parent=editor)
                        return
                elif tag_var.get().strip() or contenido_editor.get('1.0', 'end-1c').strip():
                    messagebox.showwarning('Campo pendiente', 'Pulsa Agregar campo antes de enviar.', parent=editor)
                    return
                if not hay_cambios():
                    messagebox.showwarning(
                        'Sin cambios',
                        'Haz y guarda al menos un cambio antes de enviar la corrección.',
                        parent=editor,
                    )
                    return
                try:
                    marcxml, iso2709 = serializar_registro(registro_editado(), perfil)
                    self.proponer(
                        lote.id, registro['id_ficha_acceso'], marcxml, iso2709,
                        registro['huella_revision'],
                    )
                except Exception as exc:
                    messagebox.showerror(
                        'No se pudo proponer la corrección', mensaje_error(exc, 'No se pudo enviar la corrección. Revisa los campos marcados y comprueba la conexión antes de volver a intentarlo.'), parent=editor,
                    )
                    return
                cerrar_pagina_auxiliar('editor', pagina_editor)
                cambios_aplicados = True
                actualizar_pendientes()
                messagebox.showinfo(
                    'Corrección pendiente',
                    'La corrección se envió y quedó pendiente de revisión. '
                    'La ficha conservará sus datos actuales hasta que se apruebe.',
                    parent=ventana,
                )
                cargar_pagina(inicio_pagina)

            def actualizar_estado_envio(*_):
                cambios = hay_cambios()
                boton_enviar.configure(state='normal' if cambios else 'disabled')
                estado_envio.set(
                    'Los cambios están listos para enviar.'
                    if cambios else 'Guarda al menos un cambio para continuar.'
                )

            barra_editor = ttk.Frame(editor, padding=(12, 6, 12, 12))
            barra_editor.grid(row=5, column=0, sticky='ew')
            estado_envio = tk.StringVar(
                value='Guarda al menos un cambio para continuar.',
            )
            ttk.Label(
                barra_editor, textvariable=estado_envio,
                style='Panel.TLabel', wraplength=360,
            ).pack(side='left')
            fijo = record.get('008')
            if fijo and len(fijo.data or '') == 40 and fuente_catalogacion_008(fijo.data[39]) != fijo.data[39]:
                def ajustar_fuente():
                    seleccion = tabla_edicion.selection()
                    if not seleccion or campos_editables[int(seleccion[0])].tag != '008' or tag_var.get() != '008':
                        messagebox.showinfo('Fuente de catalogación', 'Selecciona el campo 008.', parent=editor)
                        return
                    valor = contenido_editor.get('1.0', 'end-1c')
                    if len(valor) != 40:
                        messagebox.showwarning('Campo 008', 'El campo debe tener 40 caracteres.', parent=editor)
                        return
                    contenido_editor.replace('1.0', 'end-1c', valor[:39] + fuente_catalogacion_008(valor[39]))
                    guardar_campo()
                ttk.Button(barra_editor, text='Ajustar 008/39', command=ajustar_fuente).pack(side='left', padx=6)
            ttk.Button(
                barra_editor, text='Volver a revisión',
                command=lambda: cerrar_pagina_auxiliar('editor', pagina_editor),
            ).pack(side='right')
            boton_enviar = ttk.Button(
                barra_editor, text='Enviar corrección',
                style='Primary.TButton', command=enviar_propuesta,
            )
            boton_enviar.pack(side='right', padx=(0, 8))
            leader_var.trace_add('write', actualizar_estado_envio)
            pendiente = next((i for i in registro['incidencias_actuales'] if i.gravedad == ERROR_MARC
                              and i.campo.isdecimal()), None)
            indice = next((p for p, campo in enumerate(campos_editables)
                           if pendiente and campo.tag == pendiente.campo
                           and sum(f.tag == campo.tag for f in campos_editables[:p+1]) == (pendiente.ocurrencia or 1)), None)
            presentar_campos(indice)
            if pendiente and indice is None:
                tag_var.set(pendiente.campo)
                formulario_estado.configure(text=pendiente.detalle)

        def revisar_propuestas():
            """Abre la lista de propuestas pendientes y su comparación."""
            if not self.politica(lote, self.demo.get()).get('aprobar_correccion'):
                return
            try:
                propuestas = self.listar_propuestas(lote.id)
            except Exception as exc:
                messagebox.showerror(
                    'No se pudieron consultar las propuestas', mensaje_error(exc, 'No se pudieron cargar las correcciones pendientes. Revisa la conexión e inténtalo de nuevo.'),
                    parent=ventana,
                )
                return
            if not propuestas:
                messagebox.showinfo(
                    'Sin propuestas pendientes',
                    'Este lote no tiene correcciones pendientes de aprobación.',
                    parent=ventana,
                )
                return

            revision, pagina_propuestas = abrir_pagina_auxiliar(
                'propuestas', f'Correcciones pendientes · {lote.id}', 'check',
            )
            revision.columnconfigure(0, weight=1)
            actualizar_pendientes()
            ttk.Label(revision, textvariable=texto_pendientes, style='Panel.TLabel').grid(
                row=0, column=0, sticky='w', padx=14, pady=10)
            propuesta_tabla = ttk.Treeview(
                revision, columns=('ficha', 'usuario', 'fecha'),
                show='headings', selectmode='browse', height=5, style='Lotes.Treeview',
            )
            for columna, titulo, ancho in (
                ('ficha', 'Ficha', 100), ('usuario', 'Propuesta por', 150),
                ('fecha', 'Fecha', 180),
            ):
                propuesta_tabla.heading(columna, text=titulo)
                propuesta_tabla.column(columna, width=ancho, anchor='center')
            propuesta_tabla.grid(row=1, column=0, sticky='nsew', padx=(14,0))
            barra_propuestas = ttk.Scrollbar(revision, command=propuesta_tabla.yview)
            barra_propuestas.grid(row=1, column=1, sticky='ns', padx=(0,14))
            propuesta_tabla.configure(yscrollcommand=barra_propuestas.set)
            for propuesta in propuestas:
                propuesta_tabla.insert(
                    '', 'end', iid=str(propuesta['id']),
                    values=(
                        propuesta['id_ficha_acceso'], propuesta['propuesto_por'],
                        str(propuesta['fecha_creacion']),
                    ),
                )
            comparacion = ttk.Panedwindow(revision, orient='horizontal')
            comparacion.grid(row=2, column=0, sticky='nsew', padx=14, pady=10)
            revision.rowconfigure(2, weight=1)
            vistas_comparacion = []
            for titulo in ('Versión actual', 'Versión propuesta'):
                bloque = ttk.Frame(comparacion, padding=8, style='Tarjeta.TFrame')
                bloque.columnconfigure(0, weight=1)
                bloque.rowconfigure(1, weight=1)
                ttk.Label(bloque, text=titulo, style='Nombre.TLabel').grid(
                    row=0, column=0, sticky='w', pady=(0, 6),
                )
                tabla = ttk.Treeview(
                    bloque, columns=('tag', 'ind', 'cambio', 'contenido'),
                    show='headings', style='Lotes.Treeview',
                )
                for columna, texto, ancho in (
                    ('tag', 'Campo', 65), ('ind', 'Ind.', 60),
                    ('cambio', 'Cambio', 100), ('contenido', 'Subcampos', 280),
                ):
                    tabla.heading(columna, text=texto)
                    tabla.column(
                        columna, width=ancho,
                        anchor='w' if columna == 'contenido' else 'center',
                        stretch=columna == 'contenido',
                    )
                tabla.grid(row=1, column=0, sticky='nsew')
                scroll = ttk.Scrollbar(
                    bloque, orient='vertical', command=tabla.yview,
                )
                scroll.grid(row=1, column=1, sticky='ns')
                tabla.configure(yscrollcommand=scroll.set)
                tabla.tag_configure('Modificado', background=ADVERTENCIA_SUAVE, foreground=TEXTO)
                tabla.tag_configure('Agregado', background=EXITO_SUAVE, foreground=TEXTO)
                tabla.tag_configure('Eliminado', background=ERROR_SUAVE, foreground=TEXTO)
                comparacion.add(bloque, weight=1)
                vistas_comparacion.append(tabla)

            estado_propuesta = ttk.Label(revision, style='Panel.TLabel')
            estado_propuesta.grid(row=3, column=0, sticky='ew', padx=14)

            def pintar_propuesta(_evento=None):
                """Muestra las diferencias y habilita las decisiones autorizadas."""
                boton_aprobar.configure(state='disabled')
                boton_rechazar.configure(state='disabled')
                seleccion = propuesta_tabla.selection()
                if not seleccion:
                    return
                propuesta = next(
                    (item for item in propuestas
                     if str(item['id']) == seleccion[0]),
                    None,
                )
                if propuesta is None:
                    return
                versiones = (
                    {
                        'marca_marcxml': propuesta['marca_marcxml_actual'],
                        'marca_iso2709': propuesta['marca_iso2709_actual'],
                    },
                    {
                        'marca_marcxml': propuesta['marca_marcxml_propuesta'],
                        'marca_iso2709': propuesta['marca_iso2709_propuesta'],
                    },
                )
                try:
                    campos_versiones = [
                        campos_para_revision(version)[0] for version in versiones
                    ]
                except ValueError as exc:
                    messagebox.showerror(
                        'Propuesta inválida', mensaje_error(exc, 'No se pudieron leer los cambios de esta propuesta. Actualiza la revisión; si continúa el problema, pide ayuda al administrador.'), parent=revision,
                    )
                    return
                cambios_versiones = cambios_propuesta(*campos_versiones)
                for tabla, campos, cambios in zip(vistas_comparacion, campos_versiones, cambios_versiones):
                    tabla.delete(*tabla.get_children())
                    primera_diferencia = None
                    for campo, cambio in zip(campos, cambios):
                        fila = tabla.insert(
                            '', 'end',
                            values=(
                                campo['etiqueta'], campo['indicadores'],
                                cambio, campo['contenido'],
                            ),
                            tags=(cambio,) if cambio else (),
                        )
                        if cambio and primera_diferencia is None:
                            primera_diferencia = fila
                    tabla.yview_moveto(0)
                    if primera_diferencia is not None:
                        tabla.see(primera_diferencia)
                boton_aprobar.configure(state='normal' if propuesta.get('puede_aprobar', False) else 'disabled')
                boton_rechazar.configure(state='normal' if propuesta.get('puede_rechazar', False) else 'disabled')
                aviso = propuesta.get('motivo_aprobar') or propuesta.get('motivo_rechazar') or ''
                estado_propuesta.config(
                    text=f'Propuesta #{propuesta["id"]} · ficha '
                         f'{propuesta["id_ficha_acceso"]} · autor: '
                         f'{propuesta["propuesto_por"]}. Al aprobar se actualizará '
                         'la ficha con estos cambios.' + (f'\n{aviso}' if aviso else ''),
                    wraplength=850,
                )

            def resolver_seleccion(aprobar):
                """Confirma la decisión y marca la revisión para refrescar sus fichas."""
                nonlocal indice_estados, refrescar_revision, cambios_aplicados, generacion_filtro
                seleccion = propuesta_tabla.selection()
                if not seleccion:
                    messagebox.showwarning(
                        'Selecciona una propuesta',
                        'Selecciona la corrección que deseas revisar.',
                        parent=revision,
                    )
                    return
                propuesta_id = int(seleccion[0])
                propuesta = next(p for p in propuestas if p['id'] == propuesta_id)
                accion = 'aprobar' if aprobar else 'rechazar'
                if not propuesta.get(f'puede_{accion}', False):
                    messagebox.showwarning(
                        'Se necesita otra persona para revisar',
                        propuesta.get(f'motivo_{accion}') or 'Actualiza la lista de propuestas para comprobar tus permisos.',
                        parent=revision,
                    )
                    return
                if not messagebox.askyesno(
                    'Confirmar decisión',
                    '¿Aprobar esta corrección y guardar los cambios en la ficha?'
                    if aprobar else '¿Rechazar esta corrección? La ficha conservará sus datos actuales.',
                    parent=revision,
                ):
                    return
                try:
                    self.resolver_propuesta(lote.id, propuesta_id, aprobar)
                except Exception as exc:
                    messagebox.showerror(
                        'No se pudo resolver la corrección', mensaje_error(exc, 'No se pudo guardar la decisión. Actualiza la lista de propuestas y comprueba la conexión antes de volver a intentarlo.'),
                        parent=revision,
                    )
                    return
                posicion = propuesta_tabla.index(seleccion[0])
                desplazamiento = propuesta_tabla.yview()[0]
                propuestas.remove(propuesta)
                propuesta_tabla.delete(seleccion[0])
                cambios_aplicados = True
                actualizar_pendientes()
                if aprobar:
                    indice_estados = None
                    generacion_filtro += 1
                    refrescar_revision = True
                pendientes = propuesta_tabla.get_children()
                if pendientes:
                    siguiente = pendientes[min(posicion, len(pendientes)-1)]
                    propuesta_tabla.selection_set(siguiente)
                    propuesta_tabla.focus(siguiente)
                    propuesta_tabla.yview_moveto(desplazamiento)
                    propuesta_tabla.see(siguiente)
                else:
                    for tabla in vistas_comparacion:
                        tabla.delete(*tabla.get_children())
                    estado_propuesta.configure(text='Todas las propuestas de esta lista están resueltas.')
                pintar_propuesta()

            propuesta_tabla.bind('<<TreeviewSelect>>', pintar_propuesta)
            botonera = ttk.Frame(revision, padding=12)
            botonera.grid(row=4, column=0, sticky='ew')
            ttk.Button(
                botonera, text='Volver a revisión',
                command=lambda: cerrar_pagina_auxiliar(
                    'propuestas', pagina_propuestas,
                ),
            ).pack(side='right')
            boton_rechazar = ttk.Button(
                botonera, text='Rechazar', command=lambda: resolver_seleccion(False),
            )
            boton_rechazar.pack(side='right', padx=(0, 8))
            boton_aprobar = ttk.Button(
                botonera, text='Aprobar y aplicar',
                style='Primary.TButton',
                command=lambda: resolver_seleccion(True),
            )
            boton_aprobar.pack(side='right', padx=(0, 8))
            propuesta_tabla.selection_set(str(propuestas[0]['id']))
            pintar_propuesta()

        def total_visible():
            return len(indice_estados[filtro_activo]) if filtro_activo and indice_estados is not None else lote.correctos

        def aplicar_filtro(_evento=None, conservar=False):
            """Aplica el filtro de estados y prepara el índice cuando hace falta."""
            nonlocal indice_estados, filtro_activo, generacion_filtro, busqueda_pendiente, filtro_pendiente
            generacion_filtro += 1
            if filtro_pendiente is not None:
                ventana.after_cancel(filtro_pendiente)
                filtro_pendiente = None
            turno = generacion_filtro
            if busqueda_pendiente is not None:
                ventana.after_cancel(busqueda_pendiente)
                busqueda_pendiente = None
            elegido = opciones_estado[selector_estado.get()]
            anterior = registro_seleccionado[0]
            ficha = anterior['id_ficha_acceso'] if conservar and anterior else None

            def presentar():
                nonlocal filtro_activo
                filtro_activo = elegido
                inicio = inicio_pagina if conservar else 0
                if elegido and ficha is not None:
                    inicio = next((i for i, (fid, _) in enumerate(indice_estados[elegido]) if fid == ficha), inicio)
                inicio = min(inicio, max(0, total_visible()-1)) // tamano_pagina * tamano_pagina
                cargar_pagina(inicio, seleccionar=ficha)

            if not elegido or indice_estados is not None:
                presentar()
                return
            grupos = {estado: [] for estado in opciones_estado.values() if estado}
            def indexar(inicio):
                """Clasifica las fichas por páginas para evitar una lectura de golpe."""
                nonlocal indice_estados, filtro_pendiente
                filtro_pendiente = None
                if not ventana.winfo_exists() or turno != generacion_filtro:
                    return
                try:
                    pagina = self.revisar(lote.id, inicio, tamano_pagina)
                    if pagina is None:
                        raise AvisoUsuario('Se canceló la consulta del filtro.')
                    for r in pagina:
                        estado = estado_ficha(incidencias_revision(r, perfil))
                        grupos[estado].append((r['id_ficha_acceso'], inicio))
                except Exception as exc:
                    selector_estado.set(next(k for k,v in opciones_estado.items() if v == filtro_activo))
                    messagebox.showerror('Filtro de fichas', mensaje_error(exc, 'No se pudo consultar el lote completo.'), parent=ventana)
                    estado_pagina.configure(text='Consulta del filtro interrumpida.')
                    return
                siguiente = inicio + tamano_pagina
                if siguiente < lote.correctos:
                    estado_pagina.configure(text=f'Clasificando {siguiente:,} de {lote.correctos:,}')
                    filtro_pendiente = ventana.after(1, indexar, siguiente)
                else:
                    indice_estados = grupos
                    presentar()
            indexar(0)

        selector_estado.bind('<<ComboboxSelected>>', aplicar_filtro)

        def cargar_pagina(inicio, inicial=None, seleccionar=None):
            """Cambia la página de fichas y conserva la selección solicitada."""
            nonlocal inicio_pagina, registros_actuales, indice_estados
            try:
                if filtro_activo and indice_estados is not None:
                    grupo = indice_estados[filtro_activo][inicio:inicio+tamano_pagina]
                    por_id = {}
                    for origen in dict.fromkeys(offset for _, offset in grupo):
                        bloque = self.revisar(lote.id, origen, tamano_pagina)
                        if bloque is None:
                            return
                        por_id.update((r['id_ficha_acceso'], r) for r in bloque)
                    pagina = [por_id[fid] for fid, _ in grupo]
                else:
                    pagina = inicial if inicial is not None else self.revisar(lote.id, inicio, tamano_pagina)
                if pagina is None:
                    return
                for registro in pagina:
                    registro['incidencias_actuales'] = incidencias_revision(registro, perfil)
                if filtro_activo and any(estado_ficha(r['incidencias_actuales']) != filtro_activo for r in pagina):
                    indice_estados = None
                    aplicar_filtro()
                    return
            except Exception as exc:
                messagebox.showerror('No se pudieron consultar los registros', mensaje_error(exc,
                    'No se pudieron cargar las fichas. Revisa la conexión del lote e inténtalo de nuevo.'), parent=ventana)
                return
            inicio_pagina = inicio
            registros_actuales = pagina
            lista_registros.delete(*lista_registros.get_children())
            for registro in registros_actuales:
                ficha = str(registro['id_ficha_acceso'])
                lista_registros.insert('', 'end', iid=ficha, values=(ficha, estado_ficha(registro['incidencias_actuales'])))
            fin = inicio_pagina + len(registros_actuales)
            estado_pagina.config(
                text=f'Registros {inicio_pagina + 1:,}–{fin:,} de '
                     f'{total_visible():,}' if pagina else 'Sin fichas para este filtro',
            )
            boton_anterior.configure(
                state='normal' if inicio_pagina > 0 else 'disabled',
            )
            boton_siguiente.configure(
                state='normal' if fin < total_visible() else 'disabled',
            )
            if not pagina:
                registro_seleccionado[0] = None
                boton_editar.state(['disabled'])
                boton_observaciones.state(['disabled'])
                lbl_registro.configure(text='Sin fichas para este filtro.')
                lbl_aviso_registro.configure(text='')
                lbl_estado_ejemplares.configure(text='')
                for tabla in (tabla_campos, tabla_ejemplares):
                    tabla.delete(*tabla.get_children())
                for texto in (texto_xml, texto_issues):
                    texto.configure(state='normal')
                    texto.delete('1.0', 'end')
                    texto.configure(state='disabled')
                vistas_detalle.tab(tab_issues, text='Incidencias')
                return True
            clave = str(seleccionar)
            if not lista_registros.exists(clave):
                clave = str(registros_actuales[0]['id_ficha_acceso'])
            lista_registros.selection_set(clave)
            lista_registros.see(clave)
            mostrar_registro()
            return True

        def buscar_incidencia(direccion):
            """Navega hasta la ficha con incidencias en la dirección solicitada."""
            actual = registro_seleccionado[0]
            if not actual:
                return
            pos = next(i for i, fila in enumerate(registros_actuales) if fila is actual)
            nonlocal busqueda_pendiente
            if busqueda_pendiente is not None:
                ventana.after_cancel(busqueda_pendiente)
            def buscar(indice):
                nonlocal busqueda_pendiente
                busqueda_pendiente = None
                if not ventana.winfo_exists() or self._historial_pagina_actual != 'revision':
                    return
                while 0 <= indice < len(registros_actuales):
                    fila = registros_actuales[indice]
                    if fila['incidencias_actuales']:
                        clave = str(fila['id_ficha_acceso'])
                        lista_registros.selection_set(clave)
                        lista_registros.see(clave)
                        mostrar_registro()
                        vistas_detalle.select(tab_issues)
                        return
                    indice += direccion
                pagina = inicio_pagina + direccion * tamano_pagina
                if 0 <= pagina < total_visible() and cargar_pagina(pagina):
                    busqueda_pendiente = ventana.after(1, buscar, 0 if direccion > 0 else len(registros_actuales) - 1)
                else:
                    messagebox.showinfo('Revisión de incidencias', 'Llegaste al final de la búsqueda.', parent=ventana)
            buscar(pos + direccion)

        saltos = ttk.Frame(listado, style='Tarjeta.TFrame')
        saltos.grid(row=2, column=0, columnspan=2, sticky='ew')
        for indice, (etiqueta, sentido) in enumerate((('← Incidencia', -1), ('Incidencia →', 1))):
            ttk.Button(saltos, text=etiqueta, command=lambda d=sentido: buscar_incidencia(d)).grid(row=0, column=indice, sticky='ew')
        if self.posicion_convertida:
            def ir_a_ficha():
                """Busca una ficha por número y carga la página donde aparece."""
                nonlocal busqueda_pendiente
                ficha = simpledialog.askinteger('Ir a ficha', 'Número de ficha:', parent=ventana, minvalue=0)
                if ficha is None:
                    return
                if busqueda_pendiente is not None:
                    ventana.after_cancel(busqueda_pendiente)
                    busqueda_pendiente = None
                boton_ir.state(['disabled'])

                def mostrar_posicion(posicion, error=None):
                    if not ventana.winfo_exists():
                        return
                    boton_ir.state(['!disabled'])
                    if error:
                        messagebox.showerror('Ir a ficha', mensaje_error(error, 'No se pudo buscar la ficha. Comprueba el número e inténtalo de nuevo.'), parent=ventana)
                    elif posicion is None:
                        messagebox.showinfo('Ir a ficha', f'La ficha {ficha} no figura entre las convertidas de este lote.', parent=ventana)
                    else:
                        if filtro_activo and indice_estados is not None:
                            coincidencia = next((i for i, (fid, _) in enumerate(indice_estados[filtro_activo]) if fid == ficha), None)
                            if coincidencia is None:
                                if not messagebox.askyesno('Ir a ficha', 'La ficha queda fuera del filtro. ¿Mostrar todas las fichas?', parent=ventana):
                                    return
                                selector_estado.current(0)
                                aplicar_filtro()
                            else:
                                posicion = coincidencia
                        cargar_pagina(posicion // tamano_pagina * tamano_pagina, seleccionar=ficha)

                def consultar():
                    try:
                        posicion = self.posicion_convertida(lote.id, ficha)
                    except (OSError, ValueError, sqlite3.Error) as exc:
                        self.publicar(mostrar_posicion, None, str(exc))
                    else:
                        self.publicar(mostrar_posicion, posicion)
                Thread(target=consultar, daemon=True).start()

            boton_ir = ttk.Button(listado, text='Ir a ficha…', command=ir_a_ficha)
            boton_ir.grid(row=3, column=0, columnspan=2, sticky='w', pady=ESPACIO_XS)
        lista_registros.bind('<<TreeviewSelect>>', mostrar_registro)
        boton_anterior = ttk.Button(
            navegacion_pagina, text='← Anterior',
            command=lambda: cargar_pagina(max(0, inicio_pagina - tamano_pagina)),
        )
        boton_anterior.grid(row=0, column=0, sticky='w')
        politica_revision = self.politica(lote, self.demo.get())
        boton_observaciones = boton_con_icono(
            acciones_revision, 'activity', 'Observaciones',
            registrar_observacion, 'disabled',
        )
        boton_editar = boton_con_icono(
            acciones_revision, 'settings', 'Corregir / proponer',
            editar_registro,
            estado='normal' if politica_revision.get('proponer_correccion') else 'disabled',
        )
        boton_propuestas = boton_con_icono(
            acciones_revision, 'check', 'Revisar propuestas',
            revisar_propuestas,
            'normal' if politica_revision.get('aprobar_correccion') else 'disabled',
        )
        boton_siguiente = ttk.Button(
            navegacion_pagina, text='Siguiente →',
            command=lambda: cargar_pagina(inicio_pagina + tamano_pagina),
        )
        boton_siguiente.grid(row=0, column=2, sticky='e')
        self._cabecera_panel.grid_remove()
        self._flow_panel.grid_remove()
        self.aviso.grid_remove()
        self._navegacion_panel.grid_remove()
        self._mostrar_vista('historial')
        self._mostrar_pagina_historial('revision')
        cargar_pagina(0, inicial=registros)
        foco_pendiente = ventana.after_idle(lista_registros.focus_set)

    def _detener(self):
        lote = self.lote_actual()
        if self.politica(lote, self.demo.get())['detener']:
            self.detener(lote.id)

    def _reprocesar(self):
        lote = self.lote_actual()
        if lote and self.politica(lote, self.demo.get()).get('reprocesar'):
            self.reprocesar(lote.id)

    def _incidencias(self):
        lote = self.lote_actual()
        if lote and self.politica(lote, self.demo.get())['incidencias']:
            self._mostrar_detalle('incidencias')

    def _actividad(self):
        lote = self.lote_actual()
        if lote:
            self._mostrar_detalle('actividad')

    def _resumen(self):
        lote = self.lote_actual()
        if not lote or not self.politica(lote, self.demo.get())['resumen']:
            return
        try:
            ruta = self.descargar_informe(lote.id)
        except Exception as exc:
            messagebox.showerror('No se pudo descargar la constancia',
                                 mensaje_error(exc, 'Comprueba el acceso a la carpeta de descargas e inténtalo de nuevo.'),
                                 parent=self)
            return
        messagebox.showinfo('Constancia descargada', f'Se guardó la constancia en\n{ruta}', parent=self)
