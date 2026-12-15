"""Sistema de diseno NexoMARC.

Centraliza paleta de colores, tipografia, espaciado y componentes reutilizables
para que toda la aplicacion comparta un mismo lenguaje visual sin duplicar
definiciones de estilo en cada pantalla.
"""
from tkinter import ttk
import tkinter as tk
from tkinter import messagebox
import json
import logging
import os
from pathlib import Path
import sys


# ---------------------------------------------------------------------------
# Paleta de colores
# ---------------------------------------------------------------------------
# Tonos guinda (marca principal) y variantes
PRIMARIO = '#6d0c2e'
PRIMARIO_HOVER = '#8e2a50'
PRIMARIO_ACTIVO = '#4a0822'
PRIMARIO_SUAVE = '#f3e8ec'
TEXTO_PRIMARIO = PRIMARIO
TEXTO_PRIMARIO_HOVER = PRIMARIO_HOVER
FONDO_SELECCION = PRIMARIO_SUAVE
TEXTO_SELECCION = PRIMARIO

# Fondo y superficies
FONDO = '#f7f5f2'
SUPERFICIE = '#ffffff'
SUPERFICIE_ALT = '#f1eeec'
BORDE = '#e8e2de'
BORDE_ENFOQUE = '#6d0c2e'

# Texto
TEXTO = '#302a31'
TEXTO_SECUNDARIO = '#5c565d'
TEXTO_MUTADO = '#625c63'
TEXTO_INVERSO = '#ffffff'

# Estados semanticos
EXITO = '#367963'
EXITO_SUAVE = '#e8f2ed'
ADVERTENCIA = '#a36d23'
ADVERTENCIA_SUAVE = '#f7eada'
ERROR = '#956c42'
ERROR_SOLIDO = '#956c42'
ERROR_SUAVE = '#f5edea'
INFO = '#477bbb'
INFO_SUAVE = '#eef2f8'

# Shell tipo aplicacion web.
NOCHE = '#171d2d'
NOCHE_ALT = '#222a3d'
NOCHE_BORDE = '#30394f'
BARRA_LATERAL = '#39232f'
BARRA_LATERAL_HOVER = '#503443'
BARRA_LATERAL_ACTIVA = '#654052'
BARRA_LATERAL_MUTADO = '#c5b7bf'
TARJETA_METRICA = ('#27334a', '#762040', '#17666a', '#51477e')
ACENTO_TEAL = '#26a69a'
TEXTO_SOBRE_NOCHE = '#c2c9d8'
TEXTO_NAVEGACION = '#d2d7e2'
TEXTO_NAVEGACION_APAGADA = '#a8b0c2'
TEXTO_ROL_NOCHE = '#e8dce2'
TEXTO_DESHABILITADO_NOCHE = '#b0b8c7'
NOCHE_HOVER_CONTROL = '#313b52'
PRIMARIO_DESHABILITADO = '#c8b7bd'
ERROR_HOVER = '#b55a3c'
ERROR_PRESIONADO = '#8c5338'
FONDO_CAMPO_TEXTO = '#fbfaf9'
TEXTO_ESTADO_PENDIENTE = '#687287'
TEXTO_ESTADO_ESPERA = '#777078'
FONDO_ESTADO_PENDIENTE = '#e6eaf1'


_TOKENS_COLOR = (
    'PRIMARIO', 'PRIMARIO_HOVER', 'PRIMARIO_ACTIVO', 'PRIMARIO_SUAVE',
    'TEXTO_PRIMARIO', 'TEXTO_PRIMARIO_HOVER', 'FONDO_SELECCION',
    'TEXTO_SELECCION',
    'PRIMARIO_DESHABILITADO', 'FONDO', 'SUPERFICIE', 'SUPERFICIE_ALT',
    'FONDO_CAMPO_TEXTO', 'BORDE', 'BORDE_ENFOQUE', 'TEXTO',
    'TEXTO_SECUNDARIO', 'TEXTO_MUTADO', 'TEXTO_INVERSO', 'EXITO',
    'EXITO_SUAVE', 'ADVERTENCIA', 'ADVERTENCIA_SUAVE', 'ERROR',
    'ERROR_SOLIDO', 'ERROR_SUAVE', 'ERROR_HOVER', 'ERROR_PRESIONADO',
    'INFO', 'INFO_SUAVE',
    'NOCHE', 'NOCHE_ALT', 'NOCHE_BORDE', 'NOCHE_HOVER_CONTROL',
    'BARRA_LATERAL', 'BARRA_LATERAL_HOVER', 'BARRA_LATERAL_ACTIVA',
    'BARRA_LATERAL_MUTADO', 'TEXTO_SOBRE_NOCHE', 'TEXTO_NAVEGACION',
    'TEXTO_NAVEGACION_APAGADA', 'TEXTO_ROL_NOCHE',
    'TEXTO_DESHABILITADO_NOCHE', 'TEXTO_ESTADO_PENDIENTE',
    'TEXTO_ESTADO_ESPERA', 'FONDO_ESTADO_PENDIENTE',
    'TARJETA_METRICA', 'ACENTO_TEAL',
)
_PALETA_NORMAL = {nombre: globals()[nombre] for nombre in _TOKENS_COLOR}

PALETAS_CONTRASTE = {
    'normal': _PALETA_NORMAL,
    'suave': {
        **_PALETA_NORMAL,
        'PRIMARIO': '#5b2637',
        'PRIMARIO_HOVER': '#74384b',
        'PRIMARIO_ACTIVO': '#431a28',
        'PRIMARIO_SUAVE': '#eadde0',
        'TEXTO_PRIMARIO': '#5b2637',
        'TEXTO_PRIMARIO_HOVER': '#74384b',
        'FONDO_SELECCION': '#ddd2c0',
        'TEXTO_SELECCION': '#29241f',
        'PRIMARIO_DESHABILITADO': '#cdbdc1',
        'FONDO': '#efe8dc',
        'SUPERFICIE': '#f8f2e8',
        'SUPERFICIE_ALT': '#e5dccd',
        'FONDO_CAMPO_TEXTO': '#f4ecdf',
        'BORDE': '#c9bead',
        'BORDE_ENFOQUE': '#5b2637',
        'TEXTO': '#29241f',
        'TEXTO_SECUNDARIO': '#4d453a',
        'TEXTO_MUTADO': '#554c40',
        'EXITO': '#285c46',
        'EXITO_SUAVE': '#dce9df',
        'ADVERTENCIA': '#704500',
        'ADVERTENCIA_SUAVE': '#f4e5c7',
        'ERROR': '#8c302c',
        'ERROR_SOLIDO': '#8c302c',
        'ERROR_SUAVE': '#f2dfdc',
        'ERROR_HOVER': '#a34238',
        'ERROR_PRESIONADO': '#76251f',
        'INFO': '#174e77',
        'INFO_SUAVE': '#dce9f1',
        'NOCHE': '#29251f',
        'NOCHE_ALT': '#37312a',
        'NOCHE_BORDE': '#4a4036',
        'NOCHE_HOVER_CONTROL': '#443b32',
        'BARRA_LATERAL': '#3c302b',
        'BARRA_LATERAL_HOVER': '#514139',
        'BARRA_LATERAL_ACTIVA': '#665047',
        'BARRA_LATERAL_MUTADO': '#d0c3b4',
        'TEXTO_SOBRE_NOCHE': '#e8dfd1',
        'TEXTO_NAVEGACION': '#f0e8dc',
        'TEXTO_NAVEGACION_APAGADA': '#c9bead',
        'TEXTO_ROL_NOCHE': '#e4d8c6',
        'TEXTO_DESHABILITADO_NOCHE': '#bfb2a2',
        'TEXTO_ESTADO_PENDIENTE': '#51483e',
        'TEXTO_ESTADO_ESPERA': '#5a5045',
        'FONDO_ESTADO_PENDIENTE': '#ddd2c0',
        'TARJETA_METRICA': ('#3b342c', '#623344', '#315c51', '#49415c'),
        'ACENTO_TEAL': '#85b9a7',
    },
    'alto': {
        **_PALETA_NORMAL,
        'PRIMARIO': '#510021',
        'PRIMARIO_HOVER': '#70002e',
        'PRIMARIO_ACTIVO': '#380017',
        'PRIMARIO_SUAVE': '#fff1b8',
        'TEXTO_PRIMARIO': '#510021',
        'TEXTO_PRIMARIO_HOVER': '#70002e',
        'FONDO_SELECCION': '#fff1b8',
        'TEXTO_SELECCION': '#000000',
        'PRIMARIO_DESHABILITADO': '#b8b8b8',
        'FONDO': '#ffffff',
        'SUPERFICIE': '#fafafa',
        'SUPERFICIE_ALT': '#eeeeee',
        'FONDO_CAMPO_TEXTO': '#f2f2f2',
        'BORDE': '#444444',
        'BORDE_ENFOQUE': '#005fcc',
        'TEXTO': '#000000',
        'TEXTO_SECUNDARIO': '#222222',
        'TEXTO_MUTADO': '#333333',
        'EXITO': '#14532d',
        'EXITO_SUAVE': '#dcfce7',
        'ADVERTENCIA': '#713f12',
        'ADVERTENCIA_SUAVE': '#fef3c7',
        'ERROR': '#991b1b',
        'ERROR_SOLIDO': '#991b1b',
        'ERROR_SUAVE': '#fee2e2',
        'ERROR_HOVER': '#7f1d1d',
        'ERROR_PRESIONADO': '#5f1515',
        'INFO': '#1e3a8a',
        'INFO_SUAVE': '#dbeafe',
        'NOCHE': '#000000',
        'NOCHE_ALT': '#1a1a1a',
        'NOCHE_BORDE': '#ffffff',
        'NOCHE_HOVER_CONTROL': '#333333',
        'BARRA_LATERAL': '#080808',
        'BARRA_LATERAL_HOVER': '#222222',
        'BARRA_LATERAL_ACTIVA': '#3a3a3a',
        'BARRA_LATERAL_MUTADO': '#ffffff',
        'TEXTO_SOBRE_NOCHE': '#f2f2f2',
        'TEXTO_NAVEGACION': '#f5f5f5',
        'TEXTO_NAVEGACION_APAGADA': '#e0e0e0',
        'TEXTO_ROL_NOCHE': '#e8e8e8',
        'TEXTO_DESHABILITADO_NOCHE': '#d0d0d0',
        'TEXTO_ESTADO_PENDIENTE': '#444444',
        'TEXTO_ESTADO_ESPERA': '#555555',
        'FONDO_ESTADO_PENDIENTE': '#e6e6e6',
        'TARJETA_METRICA': ('#111111', '#510021', '#14532d', '#1e3a8a'),
        'ACENTO_TEAL': '#005f5f',
    },
    'oscuro': {
        **_PALETA_NORMAL,
        'PRIMARIO': '#925268',
        'PRIMARIO_HOVER': '#a05e72',
        'PRIMARIO_ACTIVO': '#754050',
        'PRIMARIO_SUAVE': '#403238',
        'TEXTO_PRIMARIO': '#dda5b4',
        'TEXTO_PRIMARIO_HOVER': '#e9b8c2',
        'FONDO_SELECCION': '#544149',
        'TEXTO_SELECCION': '#ffffff',
        'PRIMARIO_DESHABILITADO': '#705963',
        'FONDO': '#1f1d1b',
        'SUPERFICIE': '#292725',
        'SUPERFICIE_ALT': '#34312e',
        'FONDO_CAMPO_TEXTO': '#302d2a',
        'BORDE': '#4b4641',
        'BORDE_ENFOQUE': '#f2c36b',
        'TEXTO': '#f2eee8',
        'TEXTO_SECUNDARIO': '#d0c9bf',
        'TEXTO_MUTADO': '#b7afa4',
        'TEXTO_INVERSO': '#ffffff',
        'EXITO': '#a3cfb6',
        'EXITO_SUAVE': '#2b3b32',
        'ADVERTENCIA': '#e5c27c',
        'ADVERTENCIA_SUAVE': '#403723',
        'ERROR': '#e6a39c',
        'ERROR_SOLIDO': '#7f3b3b',
        'ERROR_SUAVE': '#432c2a',
        'ERROR_HOVER': '#914d45',
        'ERROR_PRESIONADO': '#6b3531',
        'INFO': '#a8c9df',
        'INFO_SUAVE': '#2b3942',
        'NOCHE': '#24211f',
        'NOCHE_ALT': '#302c29',
        'NOCHE_BORDE': '#4b4641',
        'NOCHE_HOVER_CONTROL': '#3a3531',
        'BARRA_LATERAL': '#282422',
        'BARRA_LATERAL_HOVER': '#38322e',
        'BARRA_LATERAL_ACTIVA': '#48403c',
        'BARRA_LATERAL_MUTADO': '#c7beb2',
        'TEXTO_SOBRE_NOCHE': '#ddd6cc',
        'TEXTO_NAVEGACION': '#eee8df',
        'TEXTO_NAVEGACION_APAGADA': '#c2b9ae',
        'TEXTO_DESHABILITADO_NOCHE': '#b4aa9e',
        'TEXTO_ESTADO_PENDIENTE': '#bdb4a9',
        'TEXTO_ESTADO_ESPERA': '#b4aa9e',
        'TEXTO_ROL_NOCHE': '#ddd6cc',
        'FONDO_ESTADO_PENDIENTE': '#393532',
        'TARJETA_METRICA': ('#302c29', '#4b333b', '#2d4539', '#353342'),
        'ACENTO_TEAL': '#80b8ae',
    },
}

DESCRIPCIONES_CONTRASTE = {
    'normal': ('Normal', 'Conserva los colores actuales de NexoMARC.'),
    'suave': ('Lectura cálida', 'Fondos crema, sin blanco puro, para reducir el resplandor y mantener texto oscuro y legible.'),
    'alto': ('Alto contraste', 'Texto y bordes muy definidos, con foco azul para facilitar la lectura.'),
    'oscuro': ('Oscuro', 'Superficies oscuras y texto claro para trabajar con menos brillo ambiental.'),
}

PREFERENCIAS_PATH = (
    Path(os.environ.get('APPDATA') or Path.home())
    / 'NexoMARC' / 'preferencias.json'
)


def _leer_perfil_guardado():
    """Recupera la preferencia de contraste usada al iniciar la aplicación."""
    try:
        with PREFERENCIAS_PATH.open('r', encoding='utf-8') as archivo:
            preferencia = json.load(archivo)
    except FileNotFoundError:
        return 'normal'
    except (OSError, json.JSONDecodeError) as exc:
        logging.warning('No se pudo leer la preferencia de contraste: %s', exc)
        return 'normal'
    if not isinstance(preferencia, dict):
        logging.warning('Se ignora una preferencia de contraste con formato no válido.')
        return 'normal'
    perfil = preferencia.get('contraste', 'normal')
    if not isinstance(perfil, str) or perfil not in PALETAS_CONTRASTE:
        logging.warning('Se ignora un perfil de contraste no reconocido: %r', perfil)
        return 'normal'
    return perfil


PERFIL_CONTRASTE_ACTUAL = _leer_perfil_guardado()
globals().update(PALETAS_CONTRASTE[PERFIL_CONTRASTE_ACTUAL])
_MAPAS_ESTILO_BASE = {}
_CONFIG_ESTILO_BASE = {}


def contraste_ratio(texto, fondo):
    """Calcula la relación de contraste WCAG entre dos colores hexadecimales."""
    def luminancia(color):
        canales = [int(color[indice:indice + 2], 16) / 255 for indice in (1, 3, 5)]
        lineales = [
            canal / 12.92 if canal <= 0.04045 else ((canal + 0.055) / 1.055) ** 2.4
            for canal in canales
        ]
        return 0.2126 * lineales[0] + 0.7152 * lineales[1] + 0.0722 * lineales[2]

    mayor, menor = sorted((luminancia(texto), luminancia(fondo)), reverse=True)
    return (mayor + 0.05) / (menor + 0.05)


def _normalizar_color(valor):
    """Convierte un valor de color a la representación usada por la paleta."""
    if not isinstance(valor, str):
        valor = str(valor)
    valor = valor.strip()
    if len(valor) == 7 and valor.startswith('#'):
        return valor.lower()
    return valor


def _mapa_colores(origen, destino):
    """Construye las equivalencias para cambiar el contraste de la interfaz."""
    def mapa_tokens(tokens):
        resultado = {}
        for token_origen, token_destino in tokens:
            valor_origen = origen[token_origen]
            valor_destino = destino[token_destino]
            if isinstance(valor_origen, str) and isinstance(valor_destino, str):
                resultado[_normalizar_color(valor_origen)] = valor_destino
        return resultado

    tokens_fondo = (
        'FONDO', 'SUPERFICIE', 'SUPERFICIE_ALT', 'FONDO_CAMPO_TEXTO',
        'PRIMARIO', 'PRIMARIO_HOVER', 'PRIMARIO_ACTIVO', 'PRIMARIO_SUAVE',
        'PRIMARIO_DESHABILITADO', 'ERROR_SOLIDO', 'ERROR_HOVER',
        'ERROR_PRESIONADO', 'EXITO_SUAVE', 'ADVERTENCIA_SUAVE',
        'ERROR_SUAVE', 'INFO_SUAVE', 'NOCHE', 'NOCHE_ALT',
        'NOCHE_HOVER_CONTROL', 'BARRA_LATERAL', 'BARRA_LATERAL_HOVER',
        'BARRA_LATERAL_ACTIVA', 'FONDO_ESTADO_PENDIENTE',
    )
    tokens_texto = (
        'TEXTO', 'TEXTO_SECUNDARIO', 'TEXTO_MUTADO', 'TEXTO_INVERSO',
        'PRIMARIO', 'PRIMARIO_HOVER', 'TEXTO_PRIMARIO',
        'TEXTO_PRIMARIO_HOVER', 'EXITO', 'ADVERTENCIA', 'ERROR',
        'ERROR_HOVER', 'ERROR_PRESIONADO', 'INFO', 'TEXTO_SOBRE_NOCHE',
        'TEXTO_NAVEGACION', 'TEXTO_NAVEGACION_APAGADA', 'TEXTO_ROL_NOCHE',
        'TEXTO_DESHABILITADO_NOCHE', 'TEXTO_ESTADO_PENDIENTE',
        'TEXTO_ESTADO_ESPERA',
    )
    tokens_borde = ('BORDE', 'NOCHE_BORDE', 'BORDE_ENFOQUE')
    mapa_fondo = mapa_tokens(tuple((token, token) for token in tokens_fondo))
    mapa_texto = mapa_tokens((
        (token, 'TEXTO_PRIMARIO' if token == 'PRIMARIO' else
         'TEXTO_PRIMARIO_HOVER' if token == 'PRIMARIO_HOVER' else token)
        for token in tokens_texto
    ))
    mapa_borde = mapa_tokens(tuple((token, token) for token in tokens_borde))
    return {
        'background': mapa_fondo,
        'fieldbackground': mapa_fondo,
        'troughcolor': mapa_fondo,
        'selectbackground': mapa_fondo,
        'foreground': mapa_texto,
        'bordercolor': mapa_borde,
        'lightcolor': mapa_borde,
        'darkcolor': mapa_borde,
        'highlightbackground': mapa_borde,
        'highlightcolor': mapa_borde,
        'insertbackground': mapa_tokens((
            ('PRIMARIO', 'TEXTO_PRIMARIO'),
            ('TEXTO_PRIMARIO', 'TEXTO_PRIMARIO'),
        )),
    }


def _remapear_color(valor, mapa, opcion='foreground'):
    """Aplica la equivalencia de color que corresponde a una opción del control."""
    opciones = mapa.get(opcion, mapa['foreground'])
    return opciones.get(_normalizar_color(valor), valor)


def _tipo_opcion_color(opcion):
    """Clasifica la opción de color para aplicar la equivalencia adecuada."""
    if opcion in (
        'background', 'activebackground', 'selectbackground',
        'troughcolor', 'buttonbackground', 'fieldbackground',
        'indicatorbackground',
    ):
        return 'background'
    if opcion in (
        'bordercolor', 'lightcolor', 'darkcolor',
        'highlightbackground', 'highlightcolor', 'focuscolor',
    ):
        return 'bordercolor'
    if opcion == 'insertbackground':
        return 'insertbackground'
    return 'foreground'


def _normalizar_configuracion_estilo(configuracion, mapa):
    """Adapta colores de configuración a la paleta activa."""
    opciones_color = {
        'background', 'foreground', 'fieldbackground', 'bordercolor',
        'lightcolor', 'darkcolor', 'troughcolor', 'selectbackground',
        'selectforeground', 'focuscolor', 'indicatorcolor',
        'indicatorbackground',
    }
    return {
        opcion: (
            _remapear_color(valor, mapa, _tipo_opcion_color(opcion))
            if opcion in opciones_color and opcion != 'indicatorbackground'
            else valor
        )
        for opcion, valor in configuracion.items()
    }


def _normalizar_mapa_estilo(mapas, mapa):
    """Adapta los colores de los estados de un estilo ttk."""
    opciones_color = {
        'background', 'foreground', 'fieldbackground', 'bordercolor',
        'lightcolor', 'darkcolor', 'troughcolor', 'selectbackground',
        'selectforeground', 'focuscolor', 'indicatorcolor',
        'indicatorbackground',
    }
    resultado = {}
    for opcion, estados in mapas.items():
        if opcion not in opciones_color:
            resultado[opcion] = estados
            continue
        nuevos_estados = []
        for entrada in estados:
            if len(entrada) < 2:
                nuevos_estados.append(entrada)
                continue
            especificacion = entrada[:-1]
            estado = (
                especificacion[0]
                if len(especificacion) == 1
                else tuple(especificacion)
            )
            nuevos_estados.append((
                estado,
                _remapear_color(
                    entrada[-1], mapa, _tipo_opcion_color(opcion),
                ),
            ))
        resultado[opcion] = nuevos_estados
    return resultado


def guardar_preferencia_contraste(perfil, ruta=None):
    if perfil not in PALETAS_CONTRASTE:
        raise ValueError(f'Perfil de contraste no reconocido: {perfil}')
    destino = Path(ruta) if ruta is not None else PREFERENCIAS_PATH
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(destino.name + '.tmp')
    temporal.write_text(
        json.dumps({'contraste': perfil}, ensure_ascii=False),
        encoding='utf-8',
    )
    os.replace(temporal, destino)


def _recorrer_widgets(widget):
    """Enumera los controles descendientes de una ventana."""
    yield widget
    for hijo in widget.winfo_children():
        yield from _recorrer_widgets(hijo)


def _recolorear_widget(widget, mapa):
    """Actualiza los colores de un control ya creado."""
    opciones_color = {
        'background', 'foreground', 'activebackground', 'activeforeground',
        'disabledforeground', 'highlightbackground', 'highlightcolor',
        'insertbackground', 'selectbackground', 'selectforeground',
        'troughcolor', 'buttonbackground',
    }
    for opcion in opciones_color.intersection(widget.keys()):
        actual = widget.cget(opcion)
        nuevo = _remapear_color(actual, mapa, _tipo_opcion_color(opcion))
        if nuevo != actual:
            widget.configure(**{opcion: nuevo})

    if isinstance(widget, tk.Canvas):
        opciones_por_tipo = {
            'arc': ('fill', 'outline'),
            'oval': ('fill', 'outline'),
            'polygon': ('fill', 'outline'),
            'rectangle': ('fill', 'outline'),
            'line': ('fill',),
            'text': ('fill',),
        }
        for elemento in widget.find_all():
            for opcion in opciones_por_tipo.get(widget.type(elemento), ()):
                actual = widget.itemcget(elemento, opcion)
                tags = widget.gettags(elemento)
                tipo = (
                    'background'
                    if opcion == 'fill' and (
                        'fondo_icono' in tags
                        or (
                            _normalizar_color(actual) in mapa['background']
                            and _normalizar_color(actual) not in mapa['foreground']
                        )
                    )
                    else 'foreground'
                )
                nuevo = _remapear_color(actual, mapa, tipo)
                if nuevo != actual:
                    widget.itemconfigure(elemento, **{opcion: nuevo})
    elif isinstance(widget, tk.Text):
        for etiqueta in widget.tag_names():
            for opcion in ('foreground', 'background'):
                actual = widget.tag_cget(etiqueta, opcion)
                nuevo = _remapear_color(actual, mapa, opcion)
                if nuevo != actual:
                    widget.tag_configure(etiqueta, **{opcion: nuevo})
    elif isinstance(widget, ttk.Treeview):
        pendientes = list(widget.get_children(''))
        while pendientes:
            elemento = pendientes.pop()
            for etiqueta in widget.item(elemento, 'tags'):
                for opcion in ('foreground', 'background'):
                    actual = widget.tag_configure(etiqueta, opcion)
                    nuevo = _remapear_color(actual, mapa, opcion)
                    if nuevo != actual:
                        widget.tag_configure(etiqueta, **{opcion: nuevo})
            pendientes.extend(widget.get_children(elemento))


def _recolorear_estilos(raiz, mapa, perfil):
    """Aplica la nueva paleta a los estilos de la ventana."""
    estilo = ttk.Style(raiz)
    nombres = set()
    for widget in _recorrer_widgets(raiz):
        if isinstance(widget, ttk.Widget):
            nombre = widget.cget('style') or widget.winfo_class()
            nombres.add(nombre)
    estilos_interactivos = (
        'TCombobox', 'TCheckbutton', 'TRadiobutton',
    )
    claves_estilos_base = {}
    for nombre in estilos_interactivos:
        clave = (estilo.theme_use(), nombre)
        if nombre in nombres:
            if clave not in _MAPAS_ESTILO_BASE:
                mapa_normal = _mapa_colores(
                    PALETAS_CONTRASTE[PERFIL_CONTRASTE_ACTUAL],
                    PALETAS_CONTRASTE['normal'],
                )
                _MAPAS_ESTILO_BASE[clave] = _normalizar_mapa_estilo(
                    estilo.map(nombre) or {}, mapa_normal,
                )
            if clave not in _CONFIG_ESTILO_BASE:
                mapa_normal = _mapa_colores(
                    PALETAS_CONTRASTE[PERFIL_CONTRASTE_ACTUAL],
                    PALETAS_CONTRASTE['normal'],
                )
                _CONFIG_ESTILO_BASE[clave] = _normalizar_configuracion_estilo(
                    estilo.configure(nombre) or {}, mapa_normal,
                )
        claves_estilos_base[nombre] = clave

    opciones_color = {
        'background', 'foreground', 'fieldbackground', 'bordercolor',
        'lightcolor', 'darkcolor', 'troughcolor', 'selectbackground',
        'selectforeground', 'focuscolor', 'indicatorcolor',
        'indicatorbackground',
    }
    for nombre in nombres:
        configuracion = estilo.configure(nombre) or {}
        cambios = {
            opcion: _remapear_color(valor, mapa, _tipo_opcion_color(opcion))
            for opcion, valor in configuracion.items()
            if opcion in opciones_color and _remapear_color(
                valor, mapa, _tipo_opcion_color(opcion),
            ) != valor
        }
        if cambios:
            estilo.configure(nombre, **cambios)
        mapas = estilo.map(nombre) or {}
        cambios_mapa = {}
        for opcion, estados in mapas.items():
            if opcion not in opciones_color:
                continue
            nuevos_estados = []
            for entrada in estados:
                if len(entrada) < 2:
                    nuevos_estados.append(entrada)
                    continue
                especificacion = entrada[:-1]
                estado = (
                    especificacion[0]
                    if len(especificacion) == 1
                    else tuple(especificacion)
                )
                nuevos_estados.append((
                    estado,
                    _remapear_color(
                        entrada[-1], mapa, _tipo_opcion_color(opcion),
                    ),
                ))
            if nuevos_estados != estados:
                cambios_mapa[opcion] = nuevos_estados
        if cambios_mapa:
            estilo.map(nombre, **cambios_mapa)
    paleta = PALETAS_CONTRASTE[perfil]
    if 'TCombobox' in nombres:
        if perfil == 'normal':
            estilo.map(
                'TCombobox', **_MAPAS_ESTILO_BASE[claves_estilos_base['TCombobox']],
            )
            estilo.configure(
                'TCombobox',
                **_CONFIG_ESTILO_BASE[claves_estilos_base['TCombobox']],
            )
        else:
            estilo.configure(
                'TCombobox',
                background=paleta['SUPERFICIE'],
                fieldbackground=paleta['FONDO_CAMPO_TEXTO'],
                foreground=paleta['TEXTO'],
            )
            estilo.map(
                'TCombobox',
                background=[
                    ('active', paleta['SUPERFICIE_ALT']),
                    ('pressed', paleta['SUPERFICIE_ALT']),
                ],
                fieldbackground=[
                    ('disabled', paleta['SUPERFICIE_ALT']),
                    ('readonly', paleta['SUPERFICIE']),
                    ('!disabled', paleta['FONDO_CAMPO_TEXTO']),
                ],
                foreground=[
                    ('disabled', paleta['TEXTO_MUTADO']),
                    ('readonly', paleta['TEXTO']),
                    ('!disabled', paleta['TEXTO']),
                ],
                bordercolor=[('focus', paleta['BORDE_ENFOQUE'])],
                arrowcolor=[('disabled', paleta['TEXTO_MUTADO'])],
            )
    for nombre in ('TCheckbutton', 'TRadiobutton'):
        if nombre not in nombres:
            continue
        if perfil == 'normal':
            estilo.map(nombre, **_MAPAS_ESTILO_BASE[claves_estilos_base[nombre]])
            estilo.configure(
                nombre, **_CONFIG_ESTILO_BASE[claves_estilos_base[nombre]],
            )
        else:
            estilo.configure(
                nombre,
                foreground=paleta['TEXTO'],
                indicatorbackground=paleta['SUPERFICIE_ALT'],
            )
            estilo.map(
                nombre,
                foreground=[
                    ('disabled', paleta['TEXTO_MUTADO']),
                    ('active', paleta['TEXTO_PRIMARIO']),
                ],
                indicatorbackground=[
                    ('disabled', 'alternate', paleta['SUPERFICIE_ALT']),
                    ('disabled', paleta['SUPERFICIE_ALT']),
                    ('selected', paleta['TEXTO_PRIMARIO']),
                    ('alternate', paleta['TEXTO_PRIMARIO']),
                    ('pressed', paleta['SUPERFICIE']),
                ],
            )
    if 'Quiet.TButton' in nombres:
        activo = PALETAS_CONTRASTE[perfil]['TEXTO_PRIMARIO']
        estilo.map('Quiet.TButton', foreground=[('active', activo)])
    if 'ContrasteOpcionActiva.TRadiobutton' in nombres:
        acento = PALETAS_CONTRASTE[perfil]['TEXTO_PRIMARIO']
        estilo.configure(
            'ContrasteOpcionActiva.TRadiobutton',
            indicatorbackground=acento,
        )
        estilo.map(
            'ContrasteOpcionActiva.TRadiobutton',
            indicatorbackground=[('selected', acento), ('active', acento)],
        )
    if 'Lotes.Treeview' in nombres:
        paleta = PALETAS_CONTRASTE[perfil]
        estilo.map(
            'Lotes.Treeview',
            background=[('selected', paleta['FONDO_SELECCION'])],
            foreground=[('selected', paleta['TEXTO_SELECCION'])],
        )


def _actualizar_modulos_importadores(perfil):
    """Actualiza las referencias de color en módulos ya cargados."""
    paleta = PALETAS_CONTRASTE[perfil]
    # Las pantallas existentes importan estos colores directamente desde ui_kit.
    for nombre in ('gui_app', 'login_screen', 'panel_lotes'):
        modulo = sys.modules.get(nombre)
        if modulo is None:
            continue
        for token in _TOKENS_COLOR:
            if token in modulo.__dict__:
                modulo.__dict__[token] = paleta[token]
        if 'PERFIL_CONTRASTE_ACTUAL' in modulo.__dict__:
            modulo.PERFIL_CONTRASTE_ACTUAL = perfil
    login = sys.modules.get('login_screen')
    if login is not None:
        login.LOGIN_FONDO = paleta['FONDO']
        login.LOGIN_TARJETA = paleta['SUPERFICIE']
        login.LOGIN_TEXTO = paleta['TEXTO']
        login.LOGIN_SECUNDARIO = paleta['TEXTO_SECUNDARIO']
        login.LOGIN_OSCURO = paleta['NOCHE']
    aplicacion = sys.modules.get('gui_app')
    clase = getattr(aplicacion, 'MigracionApp', None) if aplicacion else None
    if clase is not None:
        clase.COLORES = {
            **clase.COLORES,
            'fondo': paleta['FONDO'],
            'superficie': paleta['SUPERFICIE'],
            'texto': paleta['TEXTO'],
            'texto_secundario': paleta['TEXTO_SECUNDARIO'],
            'borde': paleta['BORDE'],
            'guinda': paleta['PRIMARIO'],
            'guinda_hover': paleta['PRIMARIO_HOVER'],
            'guinda_suave': paleta['PRIMARIO_SUAVE'],
            'barra_lateral': paleta['BARRA_LATERAL'],
            'barra_lateral_hover': paleta['BARRA_LATERAL_HOVER'],
            'barra_lateral_activa': paleta['BARRA_LATERAL_ACTIVA'],
            'barra_lateral_muted': paleta['BARRA_LATERAL_MUTADO'],
            'verde': paleta['EXITO'],
            'verde_suave': paleta['EXITO_SUAVE'],
            'tierra': paleta['ADVERTENCIA'],
        }


def aplicar_contraste(raiz, perfil, guardar=True):
    global PERFIL_CONTRASTE_ACTUAL
    if perfil not in PALETAS_CONTRASTE:
        raise ValueError(f'Perfil de contraste no reconocido: {perfil}')
    if guardar:
        guardar_preferencia_contraste(perfil)
    anterior = PALETAS_CONTRASTE[PERFIL_CONTRASTE_ACTUAL]
    siguiente = PALETAS_CONTRASTE[perfil]
    mapa = _mapa_colores(anterior, siguiente)
    _recolorear_estilos(raiz, mapa, perfil)
    for widget in _recorrer_widgets(raiz):
        _recolorear_widget(widget, mapa)
    globals().update(siguiente)
    PERFIL_CONTRASTE_ACTUAL = perfil
    _actualizar_modulos_importadores(perfil)
    COLORES_ESTADO_LOTE.clear()
    COLORES_ESTADO_LOTE.update({
        'en_espera': {'texto': TEXTO_ESTADO_PENDIENTE, 'fondo': FONDO_ESTADO_PENDIENTE},
        'en_proceso': {'texto': TEXTO_PRIMARIO, 'fondo': PRIMARIO_SUAVE},
        'concluido': {'texto': EXITO, 'fondo': EXITO_SUAVE},
        'con_incidencias': {'texto': ADVERTENCIA, 'fondo': ADVERTENCIA_SUAVE},
        'detenido': {'texto': ERROR, 'fondo': ERROR_SUAVE},
    })


def abrir_selector_contraste(parent):
    """Abre el diálogo para previsualizar y elegir una paleta."""
    ventana = tk.Toplevel(parent)
    ventana.title('Contraste y lectura')
    ventana.transient(parent.winfo_toplevel())
    ventana.configure(background=SUPERFICIE)
    ventana.grab_set()

    estilo = ttk.Style(ventana)
    estilo.configure('ContrasteDialog.TFrame', background=SUPERFICIE)
    estilo.configure(
        'ContrasteOpcion.TFrame', background=SUPERFICIE_ALT,
        padding=(ESPACIO_S, ESPACIO_XS),
    )
    estilo.configure(
        'ContrasteOpcionActiva.TFrame', background=PRIMARIO_SUAVE,
        padding=(ESPACIO_S, ESPACIO_XS),
    )
    estilo.configure(
        'ContrasteOpcion.TRadiobutton', background=SUPERFICIE_ALT,
        foreground=TEXTO, font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
        padding=(ESPACIO_XS, 4), indicatorbackground=SUPERFICIE_ALT,
    )
    estilo.map(
        'ContrasteOpcion.TRadiobutton',
        background=[('active', SUPERFICIE_ALT)],
        foreground=[('active', TEXTO_PRIMARIO)],
    )
    estilo.configure(
        'ContrasteOpcionActiva.TRadiobutton', background=PRIMARIO_SUAVE,
        foreground=TEXTO_PRIMARIO,
        font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
        padding=(ESPACIO_XS, 4), indicatorbackground=TEXTO_PRIMARIO,
    )
    estilo.map(
        'ContrasteOpcionActiva.TRadiobutton',
        indicatorbackground=[
            ('selected', TEXTO_PRIMARIO), ('active', TEXTO_PRIMARIO),
        ],
    )
    estilo.configure(
        'ContrasteOpcionHint.TLabel', background=SUPERFICIE_ALT,
        foreground=TEXTO_SECUNDARIO, font=(FUENTE, TAM_CUERPO),
    )
    estilo.configure(
        'ContrasteOpcionActivaHint.TLabel', background=PRIMARIO_SUAVE,
        foreground=TEXTO, font=(FUENTE, TAM_CUERPO),
    )
    estilo.configure(
        'ContrasteEstado.TLabel', background=SUPERFICIE_ALT,
        foreground=TEXTO_SECUNDARIO, padding=(ESPACIO_S, ESPACIO_XS),
        font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
    )

    marco = ttk.Frame(
        area_desplazable(ventana, dialogo=True), padding=(ESPACIO_L, ESPACIO_M),
        style='ContrasteDialog.TFrame',
    )
    marco.pack(fill='both', expand=True)
    ttk.Label(
        marco, text='Elige cómo quieres ver NexoMARC',
        style='CardTitle.TLabel', wraplength=480,
    ).pack(anchor='w', pady=(0, ESPACIO_XS))
    ttk.Label(
        marco,
        text='No hay una combinación igual para todas las personas. Elige la que te resulte más cómoda; se guardará para tus próximas sesiones.',
        style='CardHint.TLabel', wraplength=480,
    ).pack(anchor='w', pady=(0, ESPACIO_M))

    seleccion = tk.StringVar(value=PERFIL_CONTRASTE_ACTUAL)
    opciones = {}
    for clave, (titulo, descripcion) in DESCRIPCIONES_CONTRASTE.items():
        fila = ttk.Frame(marco, style='ContrasteOpcion.TFrame')
        fila.pack(fill='x', pady=(0, ESPACIO_XS))
        opcion = ttk.Radiobutton(
            fila, text=titulo, variable=seleccion, value=clave,
            style='ContrasteOpcion.TRadiobutton',
        )
        opcion.pack(anchor='w', fill='x')
        ayuda = ttk.Label(
            fila, text=descripcion, style='ContrasteOpcionHint.TLabel',
            wraplength=440, justify='left',
        )
        ayuda.pack(anchor='w', padx=(30, ESPACIO_XS), pady=(0, ESPACIO_XS))
        fila.bind('<Button-1>', lambda _evento, valor=clave: seleccion.set(valor))
        ayuda.bind('<Button-1>', lambda _evento, valor=clave: seleccion.set(valor))
        opciones[clave] = (fila, opcion, ayuda)

    def actualizar_opcion(*_):
        for clave, (fila, opcion, ayuda) in opciones.items():
            activa = clave == seleccion.get()
            fila.configure(
                style='ContrasteOpcionActiva.TFrame'
                if activa else 'ContrasteOpcion.TFrame',
            )
            opcion.configure(
                style='ContrasteOpcionActiva.TRadiobutton'
                if activa else 'ContrasteOpcion.TRadiobutton',
            )
            ayuda.configure(
                style='ContrasteOpcionActivaHint.TLabel'
                if activa else 'ContrasteOpcionHint.TLabel',
            )

    seleccion.trace_add('write', actualizar_opcion)
    actualizar_opcion()

    estado = ttk.Label(
        marco,
        text=f'Vista activa: {DESCRIPCIONES_CONTRASTE[seleccion.get()][0]}',
        style='ContrasteEstado.TLabel',
    )
    estado.pack(fill='x', pady=(ESPACIO_S, 0))
    botones = ttk.Frame(marco, style='ContrasteDialog.TFrame')
    botones.pack(fill='x', pady=(ESPACIO_M, 0))
    ttk.Button(
        botones, text='Cerrar', command=ventana.destroy,
        style='Secondary.TButton',
    ).pack(side='right', padx=(ESPACIO_S, 0))

    def aplicar():
        try:
            aplicar_contraste(parent.winfo_toplevel(), seleccion.get())
        except OSError as exc:
            messagebox.showerror(
                'No se pudo guardar la preferencia',
                f'No se guardó el cambio de contraste. Comprueba que puedas guardar archivos en tu carpeta de usuario.\n\n{exc}',
                parent=ventana,
            )
            return
        except tk.TclError as exc:
            messagebox.showerror(
                'No se pudo aplicar el contraste',
                f'No se pudo actualizar toda la ventana. El perfil quedó guardado para la próxima vez que abras NexoMARC.\n\n{exc}',
                parent=ventana,
            )
            return
        estado.configure(
            text=f'Vista activa: {DESCRIPCIONES_CONTRASTE[seleccion.get()][0]}',
        )
        ventana.lift()

    ttk.Button(
        botones, text='Aplicar', command=aplicar, style='Primary.TButton',
    ).pack(side='right')
    ventana.update_idletasks()
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - ventana.winfo_width()) // 2)
    y = parent.winfo_rooty() + max(0, (parent.winfo_height() - ventana.winfo_height()) // 2)
    ventana.geometry(f'+{x}+{y}')


# ---------------------------------------------------------------------------
# Tipografia
# ---------------------------------------------------------------------------
FUENTE = 'Calibri'
FUENTE_MONO = 'Consolas'

TAM_TITULO_PAGINA = 20
TAM_SUBTITULO_PAGINA = 11
TAM_TARJETA_TITULO = 13
TAM_CAMPO_ETIQUETA = 9
TAM_CAMPO_ENTRADA = 10
TAM_CUERPO = 10
TAM_BOTON = 10
TAM_TABLA_ENCABEZADO = 9
TAM_TABLA_CUERPO = 9
TAM_METRICA_VALOR = 16
TAM_METRICA_ETIQUETA = 9


# ---------------------------------------------------------------------------
# Espaciado (sistema de 8px)
# ---------------------------------------------------------------------------
ESPACIO_XS = 4
ESPACIO_S = 8
ESPACIO_M = 16
ESPACIO_L = 24
ESPACIO_XL = 32


# ---------------------------------------------------------------------------
# Estilos ttk
# ---------------------------------------------------------------------------
def instalar_estilos(raiz: tk.Tk) -> ttk.Style:
    """Configura y devuelve el estilo ttk de la aplicacion."""
    estilo = ttk.Style(raiz)
    try:
        estilo.theme_use('clam')
    except tk.TclError:
        pass

    fuente = (FUENTE, TAM_CUERPO)

    # Base
    estilo.configure('.', font=fuente, foreground=TEXTO, background=FONDO)
    estilo.configure('TFrame', background=FONDO)
    estilo.configure('App.TFrame', background=FONDO)
    estilo.configure('Panel.TFrame', background=FONDO)
    estilo.configure('Tarjeta.TFrame', background=SUPERFICIE)

    # Labels
    estilo.configure('TLabel', background=FONDO, foreground=TEXTO, font=fuente)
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
    estilo.configure('Hero.TFrame', background=NOCHE)
    estilo.configure('HeroTitle.TLabel', background=NOCHE, foreground=TEXTO_INVERSO,
                     font=(FUENTE, 19, 'bold'))
    estilo.configure('HeroHint.TLabel', background=NOCHE, foreground=TEXTO_SOBRE_NOCHE,
                     font=(FUENTE, TAM_CUERPO))
    estilo.configure('Field.TLabel', background=SUPERFICIE, foreground=TEXTO_SECUNDARIO,
                     font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))

    # Encabezados de pagina
    estilo.configure('AppTitle.TLabel', background=FONDO, foreground=TEXTO,
                     font=(FUENTE, TAM_TITULO_PAGINA, 'bold'))
    estilo.configure('PageTitle.TLabel', background=FONDO, foreground=TEXTO,
                     font=(FUENTE, TAM_TITULO_PAGINA + 6, 'bold'))

    # Entradas
    estilo.configure('TEntry', fieldbackground=SUPERFICIE, foreground=TEXTO,
                     bordercolor=BORDE, lightcolor=BORDE_ENFOQUE, darkcolor=BORDE_ENFOQUE,
                     padding=(8, 7), font=(FUENTE, TAM_CAMPO_ENTRADA))
    estilo.map('TEntry', bordercolor=[('focus', BORDE_ENFOQUE), ('!focus', BORDE)])

    # Botones
    estilo.configure('TButton', font=(FUENTE, TAM_BOTON, 'bold'), padding=(12, 8),
                     background=SUPERFICIE_ALT, foreground=TEXTO, bordercolor=BORDE)
    estilo.map('TButton',
               background=[('active', SUPERFICIE), ('disabled', SUPERFICIE_ALT)],
               foreground=[('disabled', TEXTO_MUTADO)])

    estilo.configure('Primary.TButton', background=PRIMARIO, foreground=TEXTO_INVERSO,
                     bordercolor=PRIMARIO)
    estilo.map('Primary.TButton',
               background=[('active', PRIMARIO_HOVER), ('pressed', PRIMARIO_ACTIVO),
                           ('disabled', PRIMARIO_DESHABILITADO)],
               foreground=[('disabled', TEXTO_MUTADO)])

    estilo.configure('Secondary.TButton', background=PRIMARIO_SUAVE, foreground=TEXTO_PRIMARIO,
                     bordercolor=BORDE)
    estilo.map('Secondary.TButton',
               background=[('active', PRIMARIO), ('pressed', PRIMARIO_ACTIVO)],
               foreground=[('active', TEXTO_INVERSO), ('pressed', TEXTO_INVERSO)])

    estilo.configure(
        'Contrast.TButton', background=PRIMARIO_SUAVE,
        foreground=TEXTO_PRIMARIO, bordercolor=PRIMARIO,
        borderwidth=1, padding=(10, 7),
        font=(FUENTE, TAM_BOTON, 'bold'),
    )
    estilo.map(
        'Contrast.TButton',
        background=[('active', SUPERFICIE_ALT), ('pressed', PRIMARIO)],
        foreground=[('active', TEXTO_PRIMARIO_HOVER), ('pressed', TEXTO_INVERSO)],
        bordercolor=[('focus', BORDE_ENFOQUE)],
    )

    estilo.configure('Quiet.TButton', background=FONDO, foreground=TEXTO_SECUNDARIO,
                     borderwidth=0, padding=(8, 6))
    estilo.map(
        'Quiet.TButton', foreground=[('active', TEXTO_PRIMARIO)],
    )

    estilo.configure('Nav.TButton', background=BARRA_LATERAL, foreground=TEXTO_NAVEGACION,
                     borderwidth=0, anchor='w', padding=(14, 11),
                     font=(FUENTE, TAM_CUERPO))
    estilo.map('Nav.TButton',
               background=[('active', BARRA_LATERAL_HOVER), ('disabled', BARRA_LATERAL)],
               foreground=[('active', TEXTO_INVERSO),
                           ('disabled', TEXTO_NAVEGACION_APAGADA)])
    estilo.configure('NavActive.TButton', background=BARRA_LATERAL_ACTIVA,
                     foreground=TEXTO_INVERSO, borderwidth=0, anchor='w',
                     padding=(14, 11), font=(FUENTE, TAM_CUERPO, 'bold'))
    estilo.map('NavActive.TButton', background=[('active', BARRA_LATERAL_ACTIVA)])
    estilo.configure('HeroQuiet.TButton', background=SUPERFICIE_ALT,
                     foreground=TEXTO_SECUNDARIO, borderwidth=0, padding=(8, 6))
    estilo.map('HeroQuiet.TButton',
               background=[('active', NOCHE_HOVER_CONTROL), ('pressed', NOCHE)],
               foreground=[('active', TEXTO_INVERSO),
                           ('disabled', TEXTO_DESHABILITADO_NOCHE)])

    estilo.configure('Peligro.TButton', background=ERROR_SOLIDO, foreground=TEXTO_INVERSO,
                     bordercolor=ERROR_SOLIDO)
    estilo.map('Peligro.TButton',
               background=[('active', ERROR_HOVER), ('pressed', ERROR_PRESIONADO)],
               foreground=[('disabled', TEXTO_MUTADO)])

    # Separadores
    estilo.configure('TSeparator', background=BORDE)

    # Progressbar
    estilo.configure('Horizontal.TProgressbar', troughcolor=BORDE, background=PRIMARIO,
                     thickness=8, borderwidth=0)

    # Checkbutton / Radiobutton
    estilo.configure('TCheckbutton', background=FONDO, foreground=TEXTO, font=fuente)
    estilo.map('TCheckbutton', foreground=[('active', TEXTO_PRIMARIO)])

    # Labelframe
    estilo.configure('TLabelframe', background=SUPERFICIE, bordercolor=BORDE,
                     relief='solid', borderwidth=1)
    estilo.configure('TLabelframe.Label', background=SUPERFICIE, foreground=TEXTO,
                     font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))

    # Notebook (pestanas)
    estilo.configure('TNotebook', background=FONDO, borderwidth=0)
    estilo.configure('TNotebook.Tab', background=SUPERFICIE_ALT, foreground=TEXTO_SECUNDARIO,
                     font=(FUENTE, TAM_BOTON, 'bold'), padding=(16, 10), borderwidth=0)
    estilo.map('TNotebook.Tab',
               background=[('selected', SUPERFICIE), ('active', SUPERFICIE)],
               foreground=[('selected', TEXTO), ('active', TEXTO)])

    # Treeview (tablas)
    estilo.configure('Lotes.Treeview', background=SUPERFICIE, fieldbackground=SUPERFICIE,
                     foreground=TEXTO, rowheight=34, font=(FUENTE, TAM_TABLA_CUERPO),
                     bordercolor=BORDE, lightcolor=BORDE, darkcolor=BORDE)
    estilo.configure('Lotes.Treeview.Heading', background=SUPERFICIE_ALT,
                     foreground=TEXTO_SECUNDARIO, font=(FUENTE, TAM_TABLA_ENCABEZADO, 'bold'),
                     padding=(8, 9))
    estilo.map('Lotes.Treeview',
               background=[('selected', FONDO_SELECCION)],
               foreground=[('selected', TEXTO_SELECCION)])

    # Progreso de lote
    estilo.configure('Lotes.Horizontal.TProgressbar', background=PRIMARIO,
                     troughcolor=BORDE, thickness=8)
    estilo.configure('Hero.Horizontal.TProgressbar', background=ACENTO_TEAL,
                     troughcolor=NOCHE_BORDE, thickness=10, borderwidth=0)

    return estilo


# ---------------------------------------------------------------------------
# Componentes de ayuda
# ---------------------------------------------------------------------------
def tarjeta(parent, padding=(ESPACIO_M, ESPACIO_M), **kwargs):
    """Devuelve un Frame con estilo de tarjeta."""
    frame = ttk.Frame(parent, style='Tarjeta.TFrame', padding=padding, **kwargs)
    return frame


def crear_icono(parent, nombre, color=None, size=20, fondo=None):
    """Dibuja iconos vectoriales sencillos en un Canvas, sin recursos externos."""
    color = color or TEXTO_SECUNDARIO
    fondo = fondo or SUPERFICIE
    lienzo = tk.Canvas(
        parent, width=size, height=size, background=fondo,
        highlightthickness=0, borderwidth=0,
    )
    escala = size / 24
    grosor = max(1.4, size / 10)

    def puntos(coordenadas):
        return tuple(valor * escala for valor in coordenadas)

    def linea(coordenadas, cerrar=False):
        coords = puntos(coordenadas)
        if cerrar:
            lienzo.create_polygon(
                *coords, fill='', outline=color, width=grosor,
                joinstyle='round', tags=('icono', 'contorno'),
            )
        else:
            lienzo.create_line(
                *coords, fill=color, width=grosor,
                capstyle='round', joinstyle='round', tags=('icono', 'trazo'),
            )

    def oval(x1, y1, x2, y2, relleno=''):
        lienzo.create_oval(
            *puntos((x1, y1, x2, y2)), outline=color,
            fill=relleno, width=grosor,
            tags=('icono', 'contorno', 'fondo_icono')
            if relleno else ('icono', 'contorno'),
        )

    def rectangulo(x1, y1, x2, y2):
        lienzo.create_rectangle(
            *puntos((x1, y1, x2, y2)), outline=color,
            width=grosor, tags=('icono', 'contorno'),
        )

    iconos = {
        'home': lambda: (
            linea((3, 11, 12, 4, 21, 11)),
            linea((6, 10, 6, 20, 18, 20, 18, 10)),
            linea((10, 20, 10, 14, 14, 14, 14, 20)),
        ),
        'connect': lambda: (
            linea((8, 3, 8, 8, 16, 8, 16, 3)),
            linea((5, 8, 5, 13, 19, 13, 19, 8)),
            linea((12, 13, 12, 20)),
            linea((9, 20, 15, 20)),
        ),
        'database': lambda: (
            oval(4, 3, 20, 9),
            linea((4, 6, 4, 18)),
            linea((20, 6, 20, 18)),
            linea((4, 12, 6, 14, 12, 15, 18, 14, 20, 12)),
            linea((4, 18, 6, 20, 12, 21, 18, 20, 20, 18)),
        ),
        'settings': lambda: (
            linea((4, 6, 20, 6)), linea((4, 12, 20, 12)),
            linea((4, 18, 20, 18)), oval(8, 4, 12, 8, fondo),
            oval(14, 10, 18, 14, fondo), oval(6, 16, 10, 20, fondo),
        ),
        'play': lambda: linea((7, 4, 19, 12, 7, 20), cerrar=True),
        'check': lambda: linea((4, 12, 10, 18, 20, 6)),
        'activity': lambda: (
            linea((3, 19, 8, 13, 12, 16, 19, 6)),
            linea((15, 6, 19, 6, 19, 10)),
        ),
        'users': lambda: (
            oval(8, 3, 15, 10),
            linea((4, 20, 5, 16, 8, 13, 15, 13, 18, 16, 19, 20)),
            oval(2, 6, 7, 11),
            linea((2, 19, 3, 16, 6, 14)),
        ),
        'user': lambda: (
            oval(8, 3, 16, 11),
            linea((4, 21, 5, 17, 8, 14, 16, 14, 19, 17, 20, 21)),
        ),
        'lock': lambda: (
            linea((7, 10, 7, 7, 9, 4, 12, 3, 15, 4, 17, 7, 17, 10)),
            rectangulo(5, 10, 19, 21),
            linea((12, 14, 12, 17)),
        ),
        'eye': lambda: (
            linea((2, 12, 6, 7, 12, 5, 18, 7, 22, 12, 18, 17, 12, 19, 6, 17, 2, 12)),
            oval(9, 9, 15, 15),
        ),
        'logout': lambda: (
            rectangulo(3, 4, 12, 20),
            linea((9, 12, 21, 12, 17, 8)),
            linea((21, 12, 17, 16)),
        ),
        'refresh': lambda: (
            linea((19, 8, 19, 4, 15, 4)),
            linea((19, 5, 15, 4, 12, 3, 8, 4, 5, 7, 4, 12, 5, 17, 9, 20, 14, 20, 18, 17)),
            linea((5, 16, 5, 20, 9, 20)),
        ),
        'download': lambda: (
            linea((12, 3, 12, 15, 7, 10)),
            linea((12, 15, 17, 10)),
            linea((4, 17, 4, 21, 20, 21, 20, 17)),
        ),
        'plus': lambda: (linea((12, 4, 12, 20)), linea((4, 12, 20, 12))),
        'chart': lambda: (
            linea((4, 20, 4, 4)), linea((4, 20, 21, 20)),
            rectangulo(7, 13, 10, 20), rectangulo(12, 9, 15, 20),
            rectangulo(17, 5, 20, 20),
        ),
        'search': lambda: (oval(3, 3, 15, 15), linea((14, 14, 21, 21))),
        'file': lambda: (
            rectangulo(5, 3, 16, 21), linea((8, 9, 13, 9)),
            linea((8, 13, 13, 13)), linea((8, 17, 13, 17)),
            linea((16, 3, 20, 7, 20, 17)),
        ),
    }
    if nombre not in iconos:
        raise ValueError(f'Icono no reconocido: {nombre}')
    iconos[nombre]()
    lienzo.icon_name = nombre
    return lienzo


def colorear_icono(lienzo, color, fondo=None):
    fondo = fondo or lienzo.cget('background')
    lienzo.configure(background=fondo)
    lienzo.itemconfigure('trazo', fill=color)
    lienzo.itemconfigure('contorno', outline=color)
    lienzo.itemconfigure('fondo_icono', fill=fondo)


def seccion_tarjeta(parent, texto, padding=(ESPACIO_M, ESPACIO_M)):
    """LabelFrame con estilo de tarjeta para agrupar controles."""
    return ttk.LabelFrame(parent, text=f'  {texto}  ', padding=padding, style='Tarjeta.TFrame')


def campo_formulario(parent, texto, variable, ancho=30, show=None, estilo_label='Field.TLabel'):
    """Crea una etiqueta + entrada alineada horizontalmente."""
    fila = ttk.Frame(parent, style='App.TFrame')
    fila.columnconfigure(1, weight=1)
    ttk.Label(fila, text=texto, style=estilo_label).grid(
        row=0, column=0, sticky='w', padx=(0, 8), pady=ESPACIO_S)
    entrada = ttk.Entry(fila, textvariable=variable, width=ancho, show=show)
    entrada.grid(row=0, column=1, sticky='ew', pady=ESPACIO_S)
    return fila, entrada


def encabezado_pagina(
    parent, titulo, estilo_pagina='App.TFrame', icono='file',
):
    """Encabezado de página con icono y título destacado."""
    contenedor = ttk.Frame(parent, style=estilo_pagina)
    contenedor.pack(
        fill='x', padx=ESPACIO_L, pady=(ESPACIO_L, ESPACIO_M),
    )
    crear_icono(
        contenedor, icono, color=TEXTO_PRIMARIO, size=28, fondo=FONDO,
    ).pack(side='left', padx=(0, ESPACIO_S))
    texto = ttk.Frame(contenedor, style=estilo_pagina)
    texto.pack(side='left', fill='x', expand=True)
    ttk.Label(texto, text=titulo, style='PageTitle.TLabel').pack(anchor='w')
    return contenedor


def boton_accion(parent, texto, comando, estilo='Primary.TButton', ancho=None, estado='normal'):
    """Botón de acción con estilo consistente."""
    return ttk.Button(
        parent, text=texto, command=comando, style=estilo, state=estado,
    )


def badge_estado(parent, texto, color, fondo=None):
    """Etiqueta tipo badge para estados."""
    return tk.Label(
        parent, text=texto, bg=fondo or SUPERFICIE, fg=color,
        font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'), padx=ESPACIO_M, pady=ESPACIO_XS,
    )


def mensaje_estado(parent, tipo, texto):
    """Devuelve un Frame con icono (texto) y mensaje segun el tipo semantico."""
    iconos = {
        'exito': ('✔', EXITO),
        'advertencia': ('⚠', ADVERTENCIA),
        'error': ('✖', ERROR),
        'info': ('ℹ', INFO),
    }
    icono, color = iconos.get(tipo, ('ℹ', INFO))
    frame = tk.Frame(parent, bg=SUPERFICIE)
    tk.Label(frame, text=icono, bg=SUPERFICIE, fg=color,
             font=(FUENTE, 12, 'bold')).pack(side='left', padx=(0, ESPACIO_S))
    tk.Label(frame, text=texto, bg=SUPERFICIE, fg=TEXTO,
             font=(FUENTE, TAM_CUERPO)).pack(side='left', anchor='w')
    return frame


def separador(parent, orient='horizontal', pady=ESPACIO_M, padx=0):
    """Separador visual consistente."""
    sep = ttk.Separator(parent, orient=orient)
    if orient == 'horizontal':
        sep.pack(fill='x', pady=pady, padx=padx)
    else:
        sep.pack(fill='y', padx=pady, pady=padx)
    return sep


def preparar_ventana(ventana, titulo, geometria, minimo, padre, modal=False):
    """Aplica las dimensiones, el fondo y el centrado comunes a ventanas auxiliares."""
    ventana.title(titulo)
    ventana.geometry(geometria)
    ventana.minsize(*minimo)
    ventana.configure(background=FONDO)
    ventana.transient(padre)
    ventana.update_idletasks()
    ancho = ventana.winfo_width()
    alto = ventana.winfo_height()
    x = padre.winfo_rootx() + max(0, (padre.winfo_width() - ancho) // 2)
    y = padre.winfo_rooty() + max(0, (padre.winfo_height() - alto) // 2)
    ventana.geometry(f'{ancho}x{alto}+{x}+{y}')
    if modal:
        ventana.grab_set()
    return ventana


def animar_valor(widget, destino, duracion=180):
    """Interpola suavemente una barra de progreso sin bloquear la interfaz."""
    destino = max(0.0, min(float(widget.cget('maximum')), float(destino)))
    inicio = float(widget.cget('value'))
    anterior = getattr(widget, '_animacion_valor_id', None)
    if anterior is not None:
        try:
            widget.after_cancel(anterior)
        except tk.TclError:
            pass
    pasos = max(1, duracion // 16)

    def cancelar(_evento=None):
        identificador = getattr(widget, '_animacion_valor_id', None)
        if identificador is not None:
            try:
                widget.after_cancel(identificador)
            except tk.TclError:
                pass
            widget._animacion_valor_id = None

    if not getattr(widget, '_animacion_valor_destroy_bind', False):
        widget.bind('<Destroy>', cancelar, add='+')
        widget._animacion_valor_destroy_bind = True

    def avanzar(paso=1):
        if not widget.winfo_exists():
            return
        proporcion = min(1.0, paso / pasos)
        suave = 1 - (1 - proporcion) ** 3
        widget.configure(value=inicio + (destino - inicio) * suave)
        if proporcion < 1:
            widget._animacion_valor_id = widget.after(
                16, avanzar, paso + 1,
            )
        else:
            widget._animacion_valor_id = None

    avanzar()


# Colores de estado de lote (reutilizados en panel_lotes)
COLORES_ESTADO_LOTE = {
    'en_espera': {'texto': TEXTO_ESTADO_PENDIENTE, 'fondo': FONDO_ESTADO_PENDIENTE},
    'en_proceso': {'texto': PRIMARIO, 'fondo': PRIMARIO_SUAVE},
    'concluido': {'texto': EXITO, 'fondo': EXITO_SUAVE},
    'con_incidencias': {'texto': ADVERTENCIA, 'fondo': ADVERTENCIA_SUAVE},
    'detenido': {'texto': ERROR, 'fondo': ERROR_SUAVE},
}


def _mover_rueda(evento):
    """Recorre primero el control bajo el puntero y luego la página visible."""
    if not evento.delta:
        return
    widget = evento.widget
    raiz = widget.winfo_toplevel()
    if evento.time:
        try:
            puntero = raiz.winfo_containing(evento.x_root, evento.y_root)
        except KeyError:  # Lista desplegable nativa de Tk.
            return
        if puntero is not None and puntero.winfo_toplevel() is raiz:
            widget = puntero
    horizontal = bool(evento.state & 1)
    pasos = max(1, abs(evento.delta) // 120) * (-1 if evento.delta > 0 else 1)

    def desplazar(control, cantidad):
        vista = control.xview if horizontal else control.yview
        antes = vista()
        if not antes or (antes[0] <= 0 if pasos < 0 else antes[1] >= 1):
            return False
        vista('scroll', pasos * cantidad, 'units')
        return vista() != antes

    if isinstance(widget, (tk.Text, tk.Listbox, ttk.Treeview)):
        if desplazar(widget, 3):
            return 'break'
    # La cabecera, iconos y márgenes también desplazan la página activa.
    for lienzo in reversed(raiz._visores_rueda):
        if lienzo.winfo_ismapped() and desplazar(lienzo, 1):
            break
    return 'break'


def _activar_rueda(raiz, lienzo):
    """Intercepta la rueda antes de que Tk la consuma o cambie una selección."""
    if not hasattr(raiz, '_visores_rueda'):
        raiz._visores_rueda = []

        def conectar(evento):
            control = evento.widget
            if isinstance(control, tk.Misc) and not getattr(control, '_rueda_activa', False):
                control.bind('<MouseWheel>', _mover_rueda, add='+')
                control._rueda_activa = True

        raiz.bind('<Map>', conectar, add='+')
        # La ventana puede estar visible al pasar del acceso al panel.
        if raiz.winfo_ismapped():
            raiz.bind('<MouseWheel>', _mover_rueda, add='+')
            raiz._rueda_activa = True
    raiz._visores_rueda.append(lienzo)
    lienzo.bind('<Destroy>', lambda _: raiz._visores_rueda.remove(lienzo), add='+')


def area_desplazable(parent, *, dialogo=False):
    """Permite recorrer el contenido sin recortar los controles al cambiar la escala."""
    visor = ttk.Frame(parent, style='App.TFrame')
    visor.pack(fill='both', expand=True)
    # Al ocultar ambas barras el lienzo no debe encoger el visor a 1x1.
    if not dialogo:
        visor.grid_propagate(False)
    visor.rowconfigure(0, weight=1)
    visor.columnconfigure(0, weight=1)
    lienzo = tk.Canvas(visor, bg=FONDO, highlightthickness=0, width=2, height=2)
    parent.visor_contenido = lienzo
    lienzo.grid(row=0, column=0, sticky='nsew')
    vertical = ttk.Scrollbar(visor, orient='vertical', command=lienzo.yview)
    horizontal = ttk.Scrollbar(visor, orient='horizontal', command=lienzo.xview)
    lienzo.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    f = ttk.Frame(lienzo, style='App.TFrame')
    lienzo.create_window(0, 0, anchor='nw', window=f)

    contenido = ttk.Frame(f, style='App.TFrame')
    contenido.grid(row=0, column=0, sticky='nsew')

    def ajustar(_evento):
        ancho, alto = visor.winfo_width(), visor.winfo_height()
        minimo, altura = contenido.winfo_reqwidth(), contenido.winfo_reqheight()
        if dialogo:
            lienzo.configure(width=min(minimo, visor.winfo_screenwidth() - 80),
                             height=min(altura, visor.winfo_screenheight() - 140))
        # Una barra puede reducir el espacio disponible para el otro eje.
        if minimo > ancho - (vertical.winfo_reqwidth() if altura > alto else 0):
            horizontal.grid(row=1, column=0, sticky='ew')
            alto -= horizontal.winfo_reqheight()
        else:
            horizontal.grid_remove()
        if altura > alto:
            vertical.grid(row=0, column=1, sticky='ns')
            ancho -= vertical.winfo_reqwidth()
        else:
            vertical.grid_remove()
        f.columnconfigure(0, minsize=max(1, ancho))
        f.rowconfigure(0, minsize=max(1, alto))
        lienzo.configure(scrollregion=(0, 0, max(minimo, ancho), max(altura, alto)))

    def mostrar_foco(evento):
        campo = evento.widget
        if not str(campo).startswith(str(contenido) + '.'):
            return
        for eje in ('x', 'y'):
            horizontal = eje == 'x'
            inicio = (campo.winfo_rootx() - lienzo.winfo_rootx() if horizontal
                      else campo.winfo_rooty() - lienzo.winfo_rooty())
            largo = campo.winfo_width() if horizontal else campo.winfo_height()
            visible = lienzo.winfo_width() if horizontal else lienzo.winfo_height()
            if largo <= visible and (inicio < 0 or inicio + largo > visible):
                salto = inicio - (visible - largo) / 2
                if horizontal:
                    lienzo.xview_moveto((lienzo.canvasx(0) + salto) / f.winfo_width())
                else:
                    lienzo.yview_moveto((lienzo.canvasy(0) + salto) / f.winfo_height())

    visor.bind('<Configure>', ajustar)
    contenido.bind('<Configure>', ajustar)
    raiz = visor.winfo_toplevel()
    _activar_rueda(raiz, lienzo)
    enlace = raiz.bind('<FocusIn>', mostrar_foco, add='+')
    visor.bind('<Destroy>', lambda _: raiz.unbind('<FocusIn>', enlace), add='+')
    return contenido


def mostrar_seccion(secciones, activa):
    """Solo la sección visible participa en el cálculo del espacio necesario."""
    for seccion in secciones:
        if seccion is not activa:
            seccion.grid_remove()
    activa.grid(row=0, column=0, sticky='nsew')
    activa.tkraise()
    padre = activa
    while padre is not None:
        visor = getattr(padre, 'visor_contenido', None)
        if visor is not None:
            visor.xview_moveto(0)
            visor.yview_moveto(0)
        padre = padre.master
