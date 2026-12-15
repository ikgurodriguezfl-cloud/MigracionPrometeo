"""Interfaz grafica de la migracion Prometeo Access -> MySQL MARC21 -> Koha."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pymysql.err import OperationalError, InterfaceError, ProgrammingError
from configuracion import leer_configuracion, guardar_ajustes, validar_puerto
import json
import os
import sqlite3
import threading
from io import BytesIO
from queue import Empty, Queue
from collections import deque
from time import monotonic
from typing import Optional, Dict, Any, List

from auth import AuthenticationService
from avisos import AvisoUsuario, comprobar_propuestas_resueltas, mensaje_error
from informe_revision import VERSION_CONSTANCIA, descargar_pdf, estado_final, generar_pdf
from access_reader import AccessReader, huella_respaldo
from marc_converter import MarcConverter
from validacion_marc import ERROR as ERROR_MARC, Incidencia, estado_ficha, cargar_framework, inspeccionar_copias, validar_ficha
from exportacion_marc import exportar_lote
from mysql_writer import MySQLWriter
from lotes import ESTADOS, ETAPAS, HistorialLotes, acciones_lote, ahora
from panel_lotes import PanelLotes, incidencias_revision
from permissions import (
    requerir_permiso, AccesoDenegado, tiene_permiso, motivo_bloqueo_correccion,
)
from ui_kit import (
    area_desplazable, mostrar_seccion,
    FONDO, SUPERFICIE, SUPERFICIE_ALT, TEXTO, TEXTO_SECUNDARIO,
    TEXTO_MUTADO, TEXTO_INVERSO,
    PRIMARIO, PRIMARIO_HOVER, PRIMARIO_ACTIVO, PRIMARIO_SUAVE,
    TEXTO_PRIMARIO, TEXTO_PRIMARIO_HOVER, FONDO_SELECCION, TEXTO_SELECCION,
    BARRA_LATERAL, BARRA_LATERAL_HOVER, BARRA_LATERAL_ACTIVA, BARRA_LATERAL_MUTADO,
    NOCHE, NOCHE_ALT, NOCHE_BORDE, NOCHE_HOVER_CONTROL,
    TEXTO_SOBRE_NOCHE, TEXTO_NAVEGACION, TEXTO_NAVEGACION_APAGADA,
    TEXTO_ROL_NOCHE, FONDO_CAMPO_TEXTO, PRIMARIO_DESHABILITADO,
    ERROR_HOVER, ERROR_PRESIONADO,
    BORDE, BORDE_ENFOQUE, EXITO, EXITO_SUAVE, ADVERTENCIA, ADVERTENCIA_SUAVE,
    ERROR, ERROR_SOLIDO, ERROR_SUAVE,
    PERFIL_CONTRASTE_ACTUAL,
    FUENTE, FUENTE_MONO,
    TAM_TITULO_PAGINA, TAM_TARJETA_TITULO,
    TAM_CAMPO_ETIQUETA, TAM_CAMPO_ENTRADA, TAM_CUERPO, TAM_BOTON,
    TAM_TABLA_ENCABEZADO, TAM_TABLA_CUERPO, TAM_METRICA_VALOR, TAM_METRICA_ETIQUETA,
    ESPACIO_XS, ESPACIO_S, ESPACIO_M, ESPACIO_L, ESPACIO_XL,
    instalar_estilos, tarjeta, seccion_tarjeta, campo_formulario,
    encabezado_pagina, boton_accion, badge_estado, mensaje_estado, separador,
    animar_valor, crear_icono, colorear_icono,
    COLORES_ESTADO_LOTE,
    abrir_selector_contraste,
)


AVISO_DESTINO_PENDIENTE = (
    'Pide al administrador que configure dónde se guardarán los registros. '
    'Cuando termine, vuelve a iniciar sesión.'
)


class _DetencionSolicitada(Exception):
    """Señal interna para terminar entre operaciones, sin cortar una ficha."""


class MigracionApp:
    """Coordina la interfaz de migración, sus servicios y el estado de la sesión."""

    COLORES = {
        'fondo': FONDO,
        'superficie': SUPERFICIE,
        'texto': TEXTO,
        'texto_secundario': TEXTO_SECUNDARIO,
        'borde': BORDE,
        'guinda': PRIMARIO,
        'guinda_hover': PRIMARIO_HOVER,
        'guinda_suave': PRIMARIO_SUAVE,
        'barra_lateral': BARRA_LATERAL,
        'barra_lateral_hover': BARRA_LATERAL_HOVER,
        'barra_lateral_activa': BARRA_LATERAL_ACTIVA,
        'barra_lateral_muted': BARRA_LATERAL_MUTADO,
        'verde': EXITO,
        'verde_suave': EXITO_SUAVE,
        'tierra': ADVERTENCIA,
    }

    def __init__(self, root: tk.Tk, historial_lotes=None,
                 auth_service: Optional[AuthenticationService] = None,
                 session_token: Optional[str] = None, on_logout=None):
        """Prepara los servicios y el estado de trabajo para la sesión actual."""
        self.root = root
        self.auth_service = auth_service
        self.session_token = session_token
        self.on_logout = on_logout
        
        # Obtención del perfil para la matriz de permisos
        self.perfil_usuario = self.auth_service.get_profile(self.session_token) if self.auth_service else "Ejecucion"
        self.usuario_nombre = (
            self.auth_service.get_username(self.session_token)
            if self.auth_service else "Usuario"
        )
        
        self.root.title(f'NexoMARC | Migración de catálogos · Perfil: {self.perfil_usuario}')
        ancho = min(1480, self.root.winfo_screenwidth() - 48)
        alto = min(940, self.root.winfo_screenheight() - 72)
        self.root.geometry(f'{ancho}x{alto}')
        self.root.minsize(min(800, ancho), min(480, alto))
        self.root.configure(background=self.COLORES['fondo'])

        self.config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json')
        self.config = self.cargar_config()
        self.numero_coleccion = tk.StringVar()
        self._opciones_coleccion = {}
        self._mysql_guardado = dict(self.config.get('mysql', {}))
        self.ediciones_dewey = {'Sin confirmar': '', 'Completa': '0', 'Abreviada': '1'}
        self.ruta_framework = self.config.get("framework_koha_csv", "")
        self._exportando = False

        self.access_reader: Optional[AccessReader] = None

        self.marc_converter = MarcConverter()

        # Valores por defecto para Koha (942 y 952)
        self.var_item_type_bib = tk.StringVar(value=self.config.get(
            'item_type_bib', self.marc_converter.item_type_bib))
        self.var_item_type_item = tk.StringVar(value=self.config.get(
            'item_type_item', self.marc_converter.item_type_item))
        self.var_homebranch = tk.StringVar(value=self.config.get(
            'homebranch', self.marc_converter.homebranch))
        self.var_holdingbranch = tk.StringVar(value=self.config.get(
            'holdingbranch', self.marc_converter.holdingbranch))

        self.marc_converter = MarcConverter(
            item_type_bib=self.var_item_type_bib.get(),
            item_type_item=self.var_item_type_item.get(),
            homebranch=self.var_homebranch.get(),
            holdingbranch=self.var_holdingbranch.get(),
        )
        self.migracion_en_curso = False
        self._preparando_lote = False
        self._validando_access = False
        self._validando_mysql = False
        self._mysql_validado = False
        self._configuracion_confirmada = False
        self._detencion_solicitada = threading.Event()
        self.historial_lotes = historial_lotes if historial_lotes is not None else HistorialLotes()
        self._lote_actual_id = None
        self._lote_resultado_id = None
        self._lote_reprocesar_id = None
        self._validacion_access = None
        self._total_access = None
        self._eventos_ui = Queue()
        self._registro_log = []
        self._cerrando = False

        self._crear_interfaz()
        self._cargar_config_en_ui()
        self._actualizar_panel()
        self._procesar_eventos_ui()
        if self.historial_lotes.error_carga:
            self.log('[AVISO] ' + self.historial_lotes.error_carga)
            self.root.after(0, messagebox.showwarning, 'Historial no disponible',
                            'No se pudo abrir el historial. El archivo anterior se conservó. Pide ayuda al administrador para recuperarlo antes de iniciar otra migración.')

    def _crear_interfaz(self):
        """Construye las pantallas y registra la navegación principal."""
        self._estilos_interfaz()

        distribucion = area_desplazable(self.root)

        encabezado = tk.Frame(
            distribucion, bg=NOCHE, padx=ESPACIO_L, pady=ESPACIO_S,
            highlightthickness=1, highlightbackground=NOCHE_BORDE,
        )
        encabezado.pack(fill='x')
        marca = tk.Frame(encabezado, bg=NOCHE)
        marca.pack(side='left')
        crear_icono(
            marca, 'database', color=TEXTO_INVERSO, size=22, fondo=NOCHE,
        ).pack(side='left', padx=(0, ESPACIO_S))
        identidad = tk.Frame(marca, bg=NOCHE)
        identidad.pack(side='left')
        tk.Label(
            identidad, text='NexoMARC', bg=NOCHE,
            fg=TEXTO_INVERSO, font=(FUENTE, 12, 'bold'),
        ).pack(anchor='w')
        tk.Label(
            identidad, text='Migración de catálogos', bg=NOCHE,
            fg=TEXTO_SOBRE_NOCHE, font=(FUENTE, TAM_CUERPO),
        ).pack(anchor='w', pady=(2, 0))

        cuenta = tk.Frame(encabezado, bg=NOCHE)
        cuenta.pack(side='right')
        ttk.Label(
            cuenta, text=self.usuario_nombre, style='HeroUser.TLabel',
        ).pack(side='left', padx=(0, ESPACIO_S))
        tk.Frame(cuenta, bg=NOCHE_BORDE, width=1, height=22).pack(
            side='left', padx=(0, ESPACIO_S),
        )
        ttk.Label(
            cuenta, text='Rol', style='HeroMeta.TLabel',
        ).pack(side='left', padx=(0, ESPACIO_XS))
        ttk.Label(
            cuenta, text=self.perfil_usuario, style='HeroRole.TLabel',
        ).pack(side='left', padx=(0, ESPACIO_M))
        control_contraste = tk.Frame(cuenta, bg=NOCHE)
        control_contraste.pack(side='left', padx=(0, ESPACIO_S))
        icono_contraste = crear_icono(
            control_contraste, 'settings', color=TEXTO_PRIMARIO,
            size=16, fondo=PRIMARIO_SUAVE,
        )
        icono_contraste.pack(side='left', padx=(ESPACIO_S, 0), pady=2)
        boton_contraste = ttk.Button(
            control_contraste, text='Contraste',
            command=self._abrir_selector_contraste,
            style='Contrast.TButton',
        )
        boton_contraste.pack(side='left')
        icono_contraste.configure(cursor='hand2')
        icono_contraste.bind(
            '<Button-1>', lambda _evento: boton_contraste.invoke(),
        )
        ttk.Button(
            cuenta, text='↪  Salir', command=self._cerrar_sesion,
            style='Quiet.TButton',
        ).pack(side='left')

        self.nav_container = tk.Frame(
            distribucion, bg=NOCHE, padx=ESPACIO_L,
        )
        self.nav_container.pack(fill='x')

        self.page_container = ttk.Frame(distribucion, style='App.TFrame')
        self.page_container.pack(fill='both', expand=True)
        # El área disponible la determina la ventana, incluso al cambiar de página.
        self.page_container.grid_propagate(False)
        self.page_container.columnconfigure(0, weight=1)
        self.page_container.rowconfigure(0, weight=1)

        self.frame_conexion = ttk.Frame(self.page_container, style='App.TFrame')
        self.frame_config = ttk.Frame(self.page_container, style='App.TFrame')
        self.frame_migracion = ttk.Frame(self.page_container, style='App.TFrame')
        self.frame_usuarios = ttk.Frame(self.page_container, style='App.TFrame')

        self.panel_lotes = PanelLotes(
            self.page_container, listar=self._lotes_visibles,
            obtener=self._obtener_lote_visible, publicar=self._publicar_ui, politica=self._politica_lote,
            iniciar=self._iniciar_desde_panel, exportar=self._exportar_marcxml,
            revisar=self._obtener_registros_revision, framework=self._framework_actual,
            posicion_convertida=self.historial_lotes.posicion_convertida,
            bloqueos_anteriores=self.historial_lotes.bloqueos_anteriores,
            proponer=self._proponer_correccion,
            listar_propuestas=self._listar_correcciones_pendientes,
            resolver_propuesta=self._resolver_correccion,
            listar_observaciones=self._listar_observaciones_revision,
            registrar_observacion=self._registrar_observacion_revision,
            confirmar_revision=self._confirmar_revision_lote, descargar_informe=self._descargar_constancia,
            contar_pendientes=self._contar_propuestas_lote,
            conexiones=self._preparar_nueva_migracion,
            detener=self._solicitar_detencion,
            reprocesar=self._reprocesar_desde_panel,
        )
        self.paginas = (
            self.panel_lotes,
            self.frame_conexion,
            self.frame_config,
            self.frame_migracion,
            self.frame_usuarios,
        )

        self._nav_items = {}
        self._nav_indicadores = {}
        self._nav_iconos = {}
        navegacion = (
            ('Inicio', self.panel_lotes, None),
            ('Conexión', self.frame_conexion, None),
            ('Preparación', self.frame_config, None),
            ('Migración', self.frame_migracion, None),
            ('Usuarios', self.frame_usuarios, None),
        )
        for texto, pantalla, icono in navegacion:
            if self._pagina_autorizada(pantalla):
                self._crear_boton_navegacion(
                    self.nav_container, texto, pantalla, icono=icono,
                )

        self._crear_pestana_conexion()
        self._crear_pestana_migracion()
        self._crear_pestana_config()
        self._crear_pestana_usuarios()
        if self._administra_destino():
            for variable in (self.entry_host, self.entry_port, self.entry_user, self.entry_pass, self.entry_db):
                variable.trace_add('write', self._cambio_configuracion_mysql)
        self.numero_coleccion.trace_add('write', self._cambio_coleccion)
        self.pagina_actual = self.panel_lotes
        mostrar_seccion(self.paginas, self.panel_lotes)
        self._actualizar_navegacion_secuencial()
        self._actualizar_panel()

    def _crear_boton_navegacion(
        self, parent, texto, pantalla, icono=None, comando=None,
    ):
        elemento = tk.Frame(parent, bg=NOCHE)
        elemento.pack(side='left', padx=(0, ESPACIO_S))
        indicador = tk.Frame(elemento, height=2, bg=NOCHE)
        indicador.pack(side='bottom', fill='x')
        icono = icono or {
            'Inicio': 'home',
            'Conexión': 'connect',
            'Preparación': 'settings',
            'Configuración': 'settings',
            'Migración': 'play',
            'Usuarios': 'users',
        }.get(texto, 'file')
        simbolo = crear_icono(
            elemento, icono, color=TEXTO_NAVEGACION_APAGADA,
            size=16, fondo=NOCHE,
        )
        simbolo.pack(side='left', padx=(ESPACIO_S, 4), pady=ESPACIO_XS)
        boton = tk.Button(
            elemento, text=texto,
            command=comando or (lambda destino=pantalla: self._navegar(destino)),
            anchor='w', padx=5, pady=7, bd=0, relief='flat',
            cursor='hand2', font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
            bg=NOCHE, fg=TEXTO_NAVEGACION,
            activebackground=NOCHE_ALT,
            activeforeground=TEXTO_INVERSO, disabledforeground=TEXTO_NAVEGACION_APAGADA,
            highlightthickness=0,
        )
        boton.pack(side='left', padx=(0, ESPACIO_S))
        boton.bind(
            '<Enter>',
            lambda _evento: boton.configure(
                bg=NOCHE_ALT,
            ) if boton['state'] == 'normal' else None,
        )
        simbolo.bind(
            '<Enter>',
            lambda _evento: boton.configure(
                bg=NOCHE_ALT,
            ) if boton['state'] == 'normal' else None,
        )
        boton.bind(
            '<Leave>',
            lambda _evento, destino=pantalla: self._actualizar_navegacion_secuencial()
            if destino is not None and destino in self._nav_items else None,
        )
        simbolo.bind(
            '<Button-1>',
            lambda _evento: comando() if comando else boton.invoke(),
        )
        boton.bind(
            '<FocusIn>',
            lambda _evento: boton.configure(
                highlightthickness=1, highlightbackground=BORDE_ENFOQUE,
            ),
        )
        boton.bind(
            '<FocusOut>',
            lambda _evento: boton.configure(highlightthickness=0),
        )
        if pantalla is not None:
            self._nav_indicadores[pantalla] = indicador
            self._nav_items[pantalla] = boton
            self._nav_iconos[pantalla] = simbolo

    def _estilos_interfaz(self):
        # Instala el sistema de diseno centralizado y devuelve el estilo para
        # referencias rapidas si fuera necesario.
        instalar_estilos(self.root)
        # Sobrescrituras puntuales de la app principal (mantienen compatibilidad
        # con nombres de estilo ya usados en el resto del codigo).
        estilo = ttk.Style(self.root)
        colores = self.COLORES
        estilo.configure('App.TFrame', background=FONDO)
        estilo.configure('Panel.TFrame', background=FONDO)
        estilo.configure('Tarjeta.TFrame', background=SUPERFICIE)
        estilo.configure('TLabel', background=FONDO, foreground=TEXTO)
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
        estilo.configure('Info.TLabel', background=PRIMARIO_SUAVE, foreground=TEXTO_PRIMARIO,
                         font=(FUENTE, TAM_CUERPO, 'bold'),
                         padding=(ESPACIO_S, ESPACIO_XS))
        estilo.configure('InfoBody.TLabel', background=PRIMARIO_SUAVE, foreground=TEXTO,
                         font=(FUENTE, TAM_CUERPO),
                         padding=(ESPACIO_S, ESPACIO_XS))
        estilo.configure('Hero.TFrame', background=NOCHE)
        estilo.configure('HeroHint.TLabel', background=NOCHE, foreground=TEXTO_SOBRE_NOCHE,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('HeroTitle.TLabel', background=NOCHE, foreground=TEXTO_INVERSO,
                         font=(FUENTE, 12, 'bold'))
        estilo.configure('HeroUser.TLabel', background=NOCHE, foreground=TEXTO_INVERSO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('HeroMeta.TLabel', background=NOCHE, foreground=TEXTO_SOBRE_NOCHE,
                         font=(FUENTE, TAM_CUERPO, 'bold'))
        estilo.configure('HeroRole.TLabel', background=NOCHE, foreground=TEXTO_ROL_NOCHE,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('HeroQuiet.TButton', background=NOCHE_ALT,
                         foreground=TEXTO_INVERSO, borderwidth=0, padding=(8, 6))
        estilo.map('HeroQuiet.TButton',
                   background=[('active', NOCHE_HOVER_CONTROL), ('pressed', NOCHE)])
        estilo.configure('Field.TLabel', background=SUPERFICIE, foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('AppTitle.TLabel', background=FONDO, foreground=TEXTO,
                         font=(FUENTE, TAM_TITULO_PAGINA, 'bold'))
        estilo.configure('PageTitle.TLabel', background=FONDO, foreground=TEXTO,
                         font=(FUENTE, TAM_TITULO_PAGINA + 6, 'bold'))
        estilo.configure('MigrationHint.TLabel', background=SUPERFICIE,
                         foreground=TEXTO_MUTADO, font=(FUENTE, TAM_CUERPO))
        estilo.configure('MigrationStats.TFrame', background=FONDO)
        estilo.configure('MigrationMetricLabel.TLabel', background=FONDO,
                         foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('MigrationPercent.TLabel', background=PRIMARIO_SUAVE,
                         foreground=PRIMARIO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                         padding=(ESPACIO_M, ESPACIO_XS))
        estilo.configure('Migration.Horizontal.TProgressbar',
                         troughcolor=BORDE, background=PRIMARIO,
                         thickness=10, borderwidth=0)
        estilo.configure('TEntry', fieldbackground=SUPERFICIE, foreground=TEXTO,
                         bordercolor=BORDE, lightcolor=BORDE_ENFOQUE, darkcolor=BORDE_ENFOQUE,
                         padding=(9, 7), font=(FUENTE, TAM_CAMPO_ENTRADA))
        estilo.map('TEntry', bordercolor=[('focus', BORDE_ENFOQUE), ('!focus', BORDE)])
        estilo.configure('TButton', font=(FUENTE, TAM_BOTON, 'bold'), padding=(10, 7),
                         background=SUPERFICIE_ALT, foreground=TEXTO, borderwidth=0)
        estilo.map('TButton',
                   background=[('active', SUPERFICIE), ('disabled', SUPERFICIE_ALT)],
                   foreground=[('disabled', TEXTO_MUTADO)])
        estilo.configure('Primary.TButton', background=PRIMARIO, foreground=TEXTO_INVERSO,
                         borderwidth=0)
        estilo.map('Primary.TButton',
                   background=[('active', PRIMARIO_HOVER), ('pressed', PRIMARIO_ACTIVO),
                               ('disabled', PRIMARIO_DESHABILITADO)],
                   foreground=[('disabled', TEXTO_MUTADO)])
        estilo.configure('Secondary.TButton', background=PRIMARIO_SUAVE, foreground=TEXTO_PRIMARIO,
                         borderwidth=0)
        estilo.map('Secondary.TButton',
                   background=[('active', SUPERFICIE_ALT), ('pressed', PRIMARIO_SUAVE)],
                   foreground=[('active', TEXTO_PRIMARIO_HOVER), ('pressed', TEXTO_PRIMARIO)])
        estilo.configure('Quiet.TButton', background=FONDO, foreground=TEXTO_SECUNDARIO,
                         borderwidth=0, padding=(8, 6))
        estilo.map(
            'Quiet.TButton', foreground=[('active', TEXTO_PRIMARIO)],
        )
        estilo.configure('Peligro.TButton', background=ERROR_SOLIDO, foreground=TEXTO_INVERSO,
                         bordercolor=ERROR_SOLIDO)
        estilo.map('Peligro.TButton',
                   background=[('active', ERROR_HOVER), ('pressed', ERROR_PRESIONADO)],
                   foreground=[('disabled', TEXTO_MUTADO)])
        estilo.configure('TSeparator', background=BORDE)
        estilo.configure('Horizontal.TProgressbar', troughcolor=BORDE, background=PRIMARIO,
                         thickness=10, borderwidth=0)
        estilo.configure('TCheckbutton', background=FONDO, foreground=TEXTO,
                         font=(FUENTE, TAM_CUERPO))
        estilo.configure('TLabelframe', background=SUPERFICIE, bordercolor=BORDE,
                         relief='flat', borderwidth=0)
        estilo.configure('TLabelframe.Label', background=SUPERFICIE, foreground=TEXTO,
                         font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'))
        estilo.configure('TNotebook', background=FONDO, borderwidth=0)
        estilo.configure('TNotebook.Tab', background=SUPERFICIE_ALT, foreground=TEXTO_SECUNDARIO,
                         font=(FUENTE, TAM_BOTON, 'bold'), padding=(12, 7), borderwidth=0)
        estilo.map('TNotebook.Tab',
                   background=[('selected', SUPERFICIE), ('active', SUPERFICIE)],
                   foreground=[('selected', TEXTO), ('active', TEXTO)])
        estilo.configure('Lotes.Treeview', background=SUPERFICIE, fieldbackground=SUPERFICIE,
                         foreground=TEXTO, rowheight=32, font=(FUENTE, TAM_TABLA_CUERPO),
                         bordercolor=BORDE, lightcolor=BORDE, darkcolor=BORDE)
        estilo.configure('Lotes.Treeview.Heading', background=SUPERFICIE_ALT,
                         foreground=TEXTO_SECUNDARIO, font=(FUENTE, TAM_TABLA_ENCABEZADO, 'bold'),
                         padding=(10, 7), borderwidth=0)
        estilo.map('Lotes.Treeview',
                   background=[('selected', FONDO_SELECCION)],
                   foreground=[('selected', TEXTO_SELECCION)])
        estilo.configure('Lotes.Horizontal.TProgressbar', background=PRIMARIO,
                         troughcolor=BORDE, thickness=8)
        estilo.configure('Estado.TLabel', background=SUPERFICIE, foreground=TEXTO_PRIMARIO,
                         font=(FUENTE, 9, 'bold'))
        # COLORES se conserva por compatibilidad con el resto de la clase.
        self.COLORES = {
            'fondo': FONDO,
            'superficie': SUPERFICIE,
            'texto': TEXTO,
            'texto_secundario': TEXTO_SECUNDARIO,
            'borde': BORDE,
            'guinda': PRIMARIO,
            'guinda_hover': PRIMARIO_HOVER,
            'guinda_suave': PRIMARIO_SUAVE,
            'barra_lateral': BARRA_LATERAL,
            'barra_lateral_hover': BARRA_LATERAL_HOVER,
            'barra_lateral_activa': BARRA_LATERAL_ACTIVA,
            'barra_lateral_muted': BARRA_LATERAL_MUTADO,
            'verde': EXITO,
            'verde_suave': EXITO_SUAVE,
            'tierra': ADVERTENCIA,
        }
    def _abrir_selector_contraste(self):
        abrir_selector_contraste(self.root)

    def _navegar(self, pantalla):
        """Muestra una pantalla cuando está disponible para el perfil actual."""
        if not self._pagina_autorizada(pantalla):
            messagebox.showerror(
                'Acceso restringido',
                'Tu perfil no tiene permiso para abrir esta sección.',
            )
            return
        if pantalla is self.frame_usuarios and self.auth_service:
            self._actualizar_listas_usuarios()
        if pantalla is self.frame_conexion:
            self._cargar_coleccion()
        self.pagina_actual = pantalla
        mostrar_seccion(self.paginas, pantalla)
        self._actualizar_navegacion_secuencial()

    def _pagina_autorizada(self, pantalla):
        """Comprueba si el perfil puede abrir la pantalla solicitada."""
        if pantalla is self.panel_lotes:
         return self.perfil_usuario in (
           'Ejecucion', 'Revision', 'Aprobacion', 'Administracion',
                  )
        
        permiso_por_pagina = {
            self.frame_conexion: 'validar_access',
            self.frame_config: 'editar_configuracion',
            self.frame_migracion: 'iniciar_conversion',
            self.frame_usuarios: 'gestionar_usuarios',
        }
        permiso = permiso_por_pagina.get(pantalla)
        return permiso is not None and tiene_permiso(self.perfil_usuario, permiso)

    def _requiere_permiso(self, operacion):
        """Comprueba la sesión y muestra un aviso cuando la operación se deniega."""
        if not self._sesion_valida():
            return False
        try:
            requerir_permiso(self.perfil_usuario, operacion)
            return True
        except AccesoDenegado as error:
            messagebox.showerror('Acceso restringido', str(error))
            self.log(f'[BLOQUEO SEGURIDAD] {error}')
            return False

    def _cambio_configuracion_mysql(self, *_):
        """Invalida la comprobación del destino cuando cambian sus datos."""
        self._mysql_validado = False
        if hasattr(self, 'lbl_conteo_mysql'):
            self._establecer_estado_conexion(
                self.marco_estado_mysql, self.icono_estado_mysql,
                self.lbl_conteo_mysql,
                'Cambios sin comprobar. Vuelve a probar la conexión.',
                'pendiente',
            )
        self._actualizar_panel()

    def _actualizar_navegacion_secuencial(self):
        """Habilita las etapas según las comprobaciones y la preparación guardada."""
        if not hasattr(self, 'page_container') or not hasattr(self, 'frame_conexion'):
            return
        actual = self.pagina_actual
        disponible = {
            self.panel_lotes: self._pagina_autorizada(self.panel_lotes),
            self.frame_conexion: (
                self._pagina_autorizada(self.frame_conexion)
                and not self.migracion_en_curso
            ),
            self.frame_config: (
                self._pagina_autorizada(self.frame_config)
                and not self.migracion_en_curso
            ),
            self.frame_migracion: self._pagina_autorizada(self.frame_migracion),
            self.frame_usuarios: self._pagina_autorizada(self.frame_usuarios),
        }
        if not disponible.get(actual, False):
            actual = (
                self.frame_migracion
                if self.migracion_en_curso and disponible[self.frame_migracion]
                else self.panel_lotes
            )
            self.pagina_actual = actual
            mostrar_seccion(self.paginas, actual)

        for pantalla, boton in self._nav_items.items():
            seleccionada = pantalla == actual
            habilitado = disponible.get(pantalla, False)
            fondo = BARRA_LATERAL_ACTIVA if seleccionada else NOCHE
            color = (
                TEXTO_INVERSO if seleccionada else
                TEXTO_NAVEGACION if habilitado else TEXTO_NAVEGACION_APAGADA
            )
            boton.configure(
                state='normal' if habilitado else 'disabled',
                bg=fondo,
                fg=color,
                font=(FUENTE, TAM_CUERPO, 'bold' if seleccionada else 'normal'),
            )
            boton.master.configure(background=fondo)
            self._nav_indicadores[pantalla].configure(
                bg=PRIMARIO_HOVER if seleccionada else NOCHE,
            )
            colorear_icono(self._nav_iconos[pantalla], color, fondo)
        if hasattr(self, 'btn_siguiente_config'):
            self.btn_siguiente_config.configure(
                state='normal' if disponible[self.frame_config] else 'disabled',
            )
        if hasattr(self, 'btn_siguiente_migracion'):
            self.btn_siguiente_migracion.configure(
                state='normal' if disponible[self.frame_migracion] else 'disabled',
            )

    def _continuar_a_configuracion(self):
        """Abre la preparación desde la pantalla de conexión."""
        if not self._requiere_permiso('editar_configuracion'):
            return
        self._navegar(self.frame_config)

    def _continuar_a_migracion(self):
        """Avanza a migración si la preparación está confirmada."""
        if not self._requiere_permiso('iniciar_conversion'):
            return
        try:
            branch_mapping = self._parsear_json_texto(self.txt_mapeo.get('1.0', tk.END), {})
            status_mapping = self._parsear_json_texto(
                self.txt_status.get('1.0', tk.END), self.marc_converter.mapping_defaults(),
            )
            self._validar_mapeo_runtime(branch_mapping, 'sucursales')
            self._validar_mapeo_runtime(status_mapping, 'estados')
        except ValueError as exc:
            messagebox.showerror('Configuración no válida', mensaje_error(exc, 'Revisa los datos de configuración y las equivalencias antes de continuar.'))
            return
        self._configuracion_confirmada = True
        self._actualizar_navegacion_secuencial()
        self._navegar(self.frame_migracion)

    def _configuracion_modificada(self, *_):
        """Marca la preparación como pendiente de guardar al modificarla."""
        self._configuracion_confirmada = False
        self._actualizar_navegacion_secuencial()

    def _texto_mapeo_modificado(self, evento):
        """Actualiza los avisos cuando cambia un texto de equivalencias."""
        widget = evento.widget
        if widget.edit_modified():
            widget.edit_modified(False)
            self._configuracion_modificada()
            self._actualizar_estado_mapeos()

    def _actualizar_estado_mapeos(self):
        """Presenta los problemas detectados en la preparación de equivalencias."""
        if not hasattr(self, 'lbl_estado_mapeo_sucursales'):
            return
        indicadores = (
            (
                self.txt_mapeo, self.lbl_estado_mapeo_sucursales,
                'sucursales', 'regla', 'reglas', {},
            ),
            (
                self.txt_status, self.lbl_estado_mapeo_ejemplares,
                'estados', 'estado', 'estados',
                self.marc_converter.mapping_defaults(),
            ),
        )
        for editor, indicador, nombre, singular, plural, default in indicadores:
            try:
                mapeo = self._parsear_json_texto(
                    editor.get('1.0', tk.END), default,
                )
                self._validar_mapeo_runtime(mapeo, nombre)
            except ValueError:
                texto = 'JSON no válido'
                color, fondo = ERROR, ERROR_SUAVE
            else:
                cantidad = len(mapeo)
                if cantidad:
                    unidad = singular if cantidad == 1 else plural
                    texto = f'✓ {cantidad} {unidad}'
                    color, fondo = EXITO, EXITO_SUAVE
                else:
                    texto = 'Sin equivalencias'
                    color, fondo = TEXTO_MUTADO, SUPERFICIE_ALT
            indicador.configure(
                text=texto, foreground=color, background=fondo,
            )

    def _campo(self, parent, fila, col, texto, valor, ancho=30, show=None):
        ttk.Label(parent, text=texto, style='Field.TLabel').grid(
            row=fila, column=col*2, sticky='w', padx=(4, 8), pady=7,
        )
        var = tk.StringVar(value=valor)
        entry = ttk.Entry(parent, textvariable=var, width=ancho, show=show)
        entry.grid(row=fila, column=col*2+1, sticky='ew', padx=(0, 14), pady=7)
        return var

    def _encabezado_pagina(self, parent, titulo, icono='file'):
        return encabezado_pagina(
            parent, titulo, icono=icono,
        )

    def _crear_pestana_conexion(self):
        """Presenta la selección de Access, la colección y el destino autorizado."""
        f = area_desplazable(self.frame_conexion)
        f.configure(padding=(ESPACIO_L, ESPACIO_M, ESPACIO_L, ESPACIO_XL))
        self._encabezado_pagina(
            f, 'Conecta tus datos', icono='connect',
        )
        tarjetas = ttk.Frame(f, style='App.TFrame')
        tarjetas.pack(fill='both', expand=True)
        tarjetas.columnconfigure(0, weight=1, uniform='conexion')
        tarjetas.columnconfigure(1, weight=1, uniform='conexion')

        lbl_access = seccion_tarjeta(tarjetas, '1. Archivo de origen')
        lbl_access.grid(row=0, column=0, sticky='nsew', padx=(0, ESPACIO_S))
        lbl_access.columnconfigure(0, weight=1)
        self.var_access_path = tk.StringVar(value=self.config.get('access', {}).get('path', ''))
        self.var_access_path.trace_add('write', lambda *_: self._actualizar_info_access())
        fila_archivo = ttk.Frame(lbl_access, style='Tarjeta.TFrame')
        fila_archivo.pack(fill='x', pady=(0, ESPACIO_S))
        fila_archivo.columnconfigure(0, weight=1)
        ttk.Entry(fila_archivo, textvariable=self.var_access_path).grid(
            row=0, column=0, sticky='ew', padx=(0, ESPACIO_S)
        )
        ttk.Button(
            fila_archivo, text='Examinar…', style='Secondary.TButton',
            command=self._seleccionar_access,
        ).grid(
            row=0, column=1,
        )
        self.lbl_info_access = ttk.Label(
            lbl_access, text='Selecciona un archivo .mdb o .accdb.',
            anchor='w', style='CardBody.TLabel', wraplength=550,
        )
        self.lbl_info_access.pack(fill='x', pady=(0, ESPACIO_S))
        self.marco_estado_access = tk.Frame(
            lbl_access, background=SUPERFICIE_ALT,
            padx=ESPACIO_S, pady=ESPACIO_XS,
        )
        self.marco_estado_access.pack(fill='x', pady=(0, ESPACIO_S))
        self.icono_estado_access = crear_icono(
            self.marco_estado_access, 'file', color=TEXTO_SECUNDARIO,
            size=18, fondo=SUPERFICIE_ALT,
        )
        self.icono_estado_access.pack(side='left', padx=(0, ESPACIO_S))
        self.lbl_conteo_access = tk.Label(
            self.marco_estado_access, text='Pendiente de revisión.',
            background=SUPERFICIE_ALT, foreground=TEXTO_SECUNDARIO,
            font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'), anchor='w',
        )
        self.lbl_conteo_access.pack(side='left', fill='x', expand=True)
        nota_solo_lectura = ttk.Frame(lbl_access, style='Tarjeta.TFrame')
        nota_solo_lectura.pack(fill='x', pady=(0, ESPACIO_S))
        crear_icono(
            nota_solo_lectura, 'lock', color=TEXTO_MUTADO,
            size=15, fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        ttk.Label(
            nota_solo_lectura, text='El archivo se abre en modo de solo lectura.',
            style='CardHint.TLabel',
        ).pack(side='left')
        acciones_access = ttk.Frame(lbl_access, style='Tarjeta.TFrame')
        acciones_access.pack(fill='x')
        crear_icono(
            acciones_access, 'check', color=PRIMARIO,
            size=17, fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        self.btn_revisar_access = ttk.Button(
            acciones_access, text='Validar archivo', style='Primary.TButton',
            command=self._probar_access,
        )
        self.btn_revisar_access.pack(side='left')
        self._actualizar_info_access()

        lbl_mysql = seccion_tarjeta(tarjetas, '2. Base de datos de destino')
        lbl_mysql.grid(row=0, column=1, sticky='nsew', padx=(ESPACIO_S, 0))
        lbl_mysql.columnconfigure(1, weight=1)
        lbl_mysql.columnconfigure(3, weight=1)
        if self._administra_destino():
            self._crear_editor_mysql(lbl_mysql)
        else:
            ttk.Label(
                lbl_mysql, text='Destino administrado por la biblioteca',
                style='Field.TLabel',
            ).grid(row=0, column=0, columnspan=4, sticky='w', padx=4, pady=7)
            destino = self._destino_actual()
            texto = (f"Base de datos: {destino['database']}\n"
                     'Puedes comprobar la conexión. Solo Administración puede cambiar el destino.'
                     if destino else AVISO_DESTINO_PENDIENTE)
            ttk.Label(
                lbl_mysql, text=texto, style='CardHint.TLabel', wraplength=390, justify='left',
            ).grid(row=1, column=0, columnspan=4, sticky='w', padx=4, pady=7)
        nota_destino = ttk.Frame(lbl_mysql, style='Tarjeta.TFrame')
        nota_destino.grid(
            row=5, column=0, columnspan=4, sticky='w',
            padx=4, pady=(ESPACIO_S, ESPACIO_M),
        )
        crear_icono(
            nota_destino, 'database', color=TEXTO_MUTADO,
            size=15, fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        ttk.Label(
            nota_destino, text='Limpiar el historial no borra los registros del catálogo.',
            style='CardHint.TLabel',
        ).pack(side='left')
        self.btn_comprobar_mysql = ttk.Button(
            lbl_mysql, text='Comprobar conexión', style='Secondary.TButton',
            command=self._probar_mysql,
        )
        self.btn_comprobar_mysql.grid(
            row=6, column=0, sticky='w', padx=4,
        )
        self.marco_estado_mysql = tk.Frame(
            lbl_mysql, background=SUPERFICIE_ALT,
            padx=ESPACIO_S, pady=ESPACIO_XS,
        )
        self.marco_estado_mysql.grid(
            row=6, column=1, columnspan=3, sticky='ew', padx=ESPACIO_S,
        )
        self.icono_estado_mysql = crear_icono(
            self.marco_estado_mysql, 'connect',
            color=TEXTO_SECUNDARIO, size=18, fondo=SUPERFICIE_ALT,
        )
        self.icono_estado_mysql.pack(side='left', padx=(0, ESPACIO_S))
        self.lbl_conteo_mysql = tk.Label(
            self.marco_estado_mysql, text='Pendiente de comprobación.',
            background=SUPERFICIE_ALT, foreground=TEXTO_SECUNDARIO,
            font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
            anchor='w', wraplength=430,
        )
        self.lbl_conteo_mysql.pack(side='left', fill='x', expand=True)

        ttk.Label(lbl_mysql, text='Número de colección', style='Field.TLabel').grid(
            row=7, column=0, sticky='w', padx=4, pady=ESPACIO_S)
        self.selector_coleccion = ttk.Combobox(lbl_mysql, textvariable=self.numero_coleccion, width=14,
                                              state='readonly', postcommand=self._cargar_coleccion)
        self.selector_coleccion.grid(row=7, column=1, sticky='ew', padx=(0, 14))
        self.aviso_coleccion = ttk.Label(lbl_mysql, style='CardHint.TLabel', wraplength=230)
        self.aviso_coleccion.grid(row=7, column=2, columnspan=2, sticky='w')
        self._cargar_coleccion()
        acciones = ttk.Frame(f, style='App.TFrame')
        acciones.pack(fill='x', pady=(ESPACIO_M, 0))
        self.btn_siguiente_config = ttk.Button(
            acciones, text='Continuar a preparación  →', style='Primary.TButton',
            command=self._continuar_a_configuracion, state='disabled',
        )
        self.btn_siguiente_config.pack(anchor='e')

    def _crear_editor_mysql(self, lbl_mysql):
        """Crea los campos de configuración del destino para Administración."""
        ttk.Label(
            lbl_mysql,
            text='Indica dónde se guardarán los registros.',
            style='CardHint.TLabel',
        ).grid(row=0, column=0, columnspan=4, sticky='w', padx=4, pady=(0, ESPACIO_XS))

        self.entry_host = self._campo(lbl_mysql, 1, 0, 'Servidor', self.config.get('mysql', {}).get('host', 'localhost'))
        self.entry_port = self._campo(lbl_mysql, 1, 1, 'Puerto', str(self.config.get('mysql', {}).get('port', 3306)), ancho=8)
        self.entry_user = self._campo(lbl_mysql, 2, 0, 'Usuario', self.config.get('mysql', {}).get('user', 'root'))
        ttk.Label(lbl_mysql, text='Contraseña', style='Field.TLabel').grid(
            row=2, column=2, sticky='w', padx=(4, 8), pady=7,
        )
        self.entry_pass = tk.StringVar(
            value=self.config.get('mysql', {}).get('password', ''),
        )
        self.entry_pass_widget = ttk.Entry(
            lbl_mysql, textvariable=self.entry_pass, show='*',
        )
        self.entry_pass_widget.grid(
            row=2, column=3, sticky='ew', padx=(0, 14), pady=7,
        )
        self.entry_db = self._campo(
            lbl_mysql, 4, 0, 'Base de datos',
            self.config.get('mysql', {}).get('database', 'prometeo_marc'),
        )
        self.var_mostrar_password_mysql = tk.BooleanVar(value=False)
        self.chk_mostrar_password_mysql = ttk.Checkbutton(
            lbl_mysql, text='Mostrar contraseña',
            variable=self.var_mostrar_password_mysql,
            command=lambda: self.entry_pass_widget.configure(
                show='' if self.var_mostrar_password_mysql.get() else '*',
            ),
        )
        self.chk_mostrar_password_mysql.grid(
            row=3, column=2, columnspan=2, sticky='w', padx=4,
        )

    def _establecer_estado_conexion(self, marco, icono, etiqueta, texto, tipo):
        """Actualiza el indicador visible de la comprobación de conexión."""
        colores = {
            'pendiente': (SUPERFICIE_ALT, TEXTO_SECUNDARIO),
            'comprobando': (PRIMARIO_SUAVE, TEXTO_PRIMARIO),
            'correcto': (EXITO_SUAVE, EXITO),
            'error': (ERROR_SUAVE, ERROR),
        }
        fondo, color = colores[tipo]
        marco.configure(background=fondo)
        etiqueta.configure(text=texto, background=fondo, foreground=color)
        colorear_icono(icono, color, fondo=fondo)

    def _crear_pestana_migracion(self):
        """Prepara la ejecución, su progreso y el resumen del lote."""
        f = area_desplazable(self.frame_migracion)
        f.configure(padding=(ESPACIO_L, ESPACIO_M, ESPACIO_L, ESPACIO_XL))
        self._encabezado_pagina(
            f, 'Inicia la migración', icono='play',
        )

        lbl_flujo = seccion_tarjeta(f, 'Flujo de migración')
        lbl_flujo.pack(fill='x', pady=(0, ESPACIO_M))
        flujo = ttk.Frame(lbl_flujo, style='Tarjeta.TFrame')
        flujo.pack(fill='x')
        flujo.columnconfigure((0, 2, 4), weight=1, uniform='pasos_migracion')
        self._pasos_flujo_migracion = []
        self._conectores_flujo_migracion = []
        for indice, (nombre, detalle) in enumerate((
            ('Configura', 'Define qué fichas procesar.'),
            ('Ejecuta', 'Sigue el avance del proceso.'),
            ('Revisa', 'Consulta el resultado del lote.'),
        )):
            paso = tk.Frame(
                flujo, bg=SUPERFICIE_ALT, padx=ESPACIO_M, pady=ESPACIO_S,
            )
            paso.grid(
                row=0, column=indice * 2, sticky='ew',
                padx=(0 if indice == 0 else ESPACIO_XS, 0),
            )
            paso.columnconfigure(1, weight=1)
            numero = tk.Label(
                paso, text=str(indice + 1), background=SUPERFICIE_ALT,
                foreground=TEXTO_SECUNDARIO,
                font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                padx=ESPACIO_S, pady=ESPACIO_XS,
            )
            numero.grid(row=0, column=0, rowspan=2, sticky='w',
                        padx=(0, ESPACIO_S))
            etiqueta = tk.Label(
                paso, text=nombre, background=SUPERFICIE_ALT,
                foreground=TEXTO_SECUNDARIO,
                font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                anchor='w',
            )
            etiqueta.grid(row=0, column=1, sticky='w')
            detalle_paso = tk.Label(
                paso, text=detalle, background=SUPERFICIE_ALT,
                foreground=TEXTO_MUTADO, font=(FUENTE, TAM_CUERPO),
                anchor='w',
            )
            detalle_paso.grid(row=1, column=1, sticky='w', pady=(ESPACIO_XS, 0))
            self._pasos_flujo_migracion.append(
                (paso, numero, etiqueta, detalle_paso),
            )
            if indice < 2:
                conector = tk.Frame(
                    flujo, background=BORDE, width=28, height=2,
                )
                conector.grid_propagate(False)
                conector.grid(
                    row=0, column=indice * 2 + 1, sticky='ew',
                    padx=ESPACIO_S,
                )
                self._conectores_flujo_migracion.append(conector)

        lbl_opts = seccion_tarjeta(f, 'Opciones de procesamiento')
        lbl_opts.pack(fill='x', pady=(0, ESPACIO_M))
        opciones_limite = ttk.Frame(lbl_opts, style='Tarjeta.TFrame')
        opciones_limite.pack(fill='x')
        opciones_limite.columnconfigure((0, 2), weight=1, uniform='opciones_migracion')
        alcance = ttk.Frame(opciones_limite, style='Tarjeta.TFrame')
        alcance.grid(row=0, column=0, sticky='nw', padx=(0, ESPACIO_L))
        tk.Frame(
            opciones_limite, background=BORDE, width=1, height=56,
            highlightthickness=0, borderwidth=0,
        ).grid(row=0, column=1, sticky='ns', padx=ESPACIO_M)
        ttk.Label(
            alcance, text='Cantidad de fichas', style='Field.TLabel',
        ).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, ESPACIO_S))
        self.var_limite = tk.StringVar(value='0')
        ttk.Entry(
            alcance, textvariable=self.var_limite, width=8,
        ).grid(row=1, column=0, sticky='w', padx=(0, ESPACIO_S))
        ttk.Label(
            alcance, text='0 = todas', style='MigrationHint.TLabel',
        ).grid(row=1, column=1, sticky='w')

        existentes = ttk.Frame(opciones_limite, style='Tarjeta.TFrame')
        existentes.grid(row=0, column=2, sticky='nw')
        ttk.Label(
            existentes, text='Registros existentes', style='Field.TLabel',
        ).pack(anchor='w', pady=(0, ESPACIO_S))
        self.var_saltar_existentes = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            existentes, text='Omitir las ya guardadas',
            variable=self.var_saltar_existentes,
        ).pack(anchor='w')
        self.lbl_existentes_instruccion = ttk.Label(
            existentes,
            text='Al desactivarla: actualiza MARC y agrega faltantes sin borrar ejemplares.',
            style='MigrationHint.TLabel',
            wraplength=620,
        )
        self.lbl_existentes_instruccion.pack(
            anchor='w', pady=(ESPACIO_XS, 0),
        )

        lbl_prog = seccion_tarjeta(f, 'Progreso')
        lbl_prog.pack(fill='both', expand=True)
        lbl_prog.columnconfigure(0, weight=1)
        lbl_prog.columnconfigure(1, weight=0)
        estado_progreso = tk.Frame(
            lbl_prog, background=PRIMARIO_SUAVE,
            padx=ESPACIO_M, pady=ESPACIO_S,
        )
        self.marco_estado_progreso = estado_progreso
        estado_progreso.grid(row=0, column=0, columnspan=2, sticky='ew',
                             pady=(0, ESPACIO_M))
        estado_progreso.columnconfigure(1, weight=1)
        self.icono_estado_migracion = crear_icono(
            estado_progreso, 'activity', color=PRIMARIO,
            size=20, fondo=PRIMARIO_SUAVE,
        )
        self.icono_estado_migracion.grid(
            row=0, column=0, sticky='w', padx=(0, ESPACIO_S),
        )
        self.lbl_estado = tk.Label(
            estado_progreso, text='Listo para iniciar.',
            background=PRIMARIO_SUAVE, foreground=TEXTO_PRIMARIO,
            font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'), anchor='w',
        )
        self.lbl_estado.grid(row=0, column=1, sticky='ew')
        self.btn_revisar_conexion = ttk.Button(
            estado_progreso, text='Ir a Conexión',
            style='Secondary.TButton',
            command=lambda: self._navegar(self.frame_conexion),
        )
        self.btn_revisar_conexion.grid(row=0, column=2, sticky='e',
                                       padx=(ESPACIO_S, 0))
        self.btn_revisar_conexion.grid_remove()

        self.progress = ttk.Progressbar(
            lbl_prog, orient='horizontal', mode='determinate',
            style='Migration.Horizontal.TProgressbar',
        )
        self.progress.grid(row=1, column=0, sticky='ew', pady=(0, ESPACIO_M))
        self.lbl_porcentaje = ttk.Label(
            lbl_prog, text='0 %', style='MigrationPercent.TLabel',
        )
        self.lbl_porcentaje.grid(row=1, column=1, sticky='e', padx=(ESPACIO_S, 0),
                                 pady=(0, ESPACIO_M))

        resumen_migracion = ttk.Frame(
            lbl_prog, style='MigrationStats.TFrame',
            padding=(ESPACIO_S, 0),
        )
        resumen_migracion.grid(row=2, column=0, columnspan=2, sticky='ew')
        for indice in (0, 2, 4, 6, 8):
            resumen_migracion.columnconfigure(indice, weight=1, uniform='resumen_migracion')
        self.estadisticas_migracion = {}
        estilo = ttk.Style(self.root)
        for indice, (clave, titulo, icono, color) in enumerate((
            ('guardadas', 'Guardadas', 'check', EXITO),
            ('omitidas', 'Omitidas', 'refresh', TEXTO_SECUNDARIO),
            ('errores', 'Errores', 'activity', ERROR),
            ('correcciones', 'Por corregir', 'settings', ADVERTENCIA),
            ('ejemplares', 'Ejemplares', 'database', PRIMARIO),
        )):
            columna = indice * 2
            if indice:
                ttk.Separator(
                    resumen_migracion, orient='vertical',
                ).grid(row=0, column=columna - 1, sticky='ns', pady=ESPACIO_S)
            metrica = ttk.Frame(resumen_migracion, style='MigrationStats.TFrame')
            metrica.grid(
                row=0, column=columna, sticky='ew',
                padx=(0 if indice == 0 else ESPACIO_S, ESPACIO_S),
                pady=ESPACIO_S,
            )
            metrica.columnconfigure(1, weight=1)
            crear_icono(
                metrica, icono, color=color, size=20, fondo=FONDO,
            ).grid(row=0, column=0, rowspan=2, sticky='w', padx=(0, ESPACIO_XS))
            ttk.Label(
                metrica, text=titulo, style='MigrationMetricLabel.TLabel',
            ).grid(row=0, column=1, sticky='w')
            estilo.configure(
                f'MigrationMetricValue.{clave}.TLabel',
                background=FONDO, foreground=color,
                font=(FUENTE, TAM_METRICA_VALOR + 2, 'bold'),
            )
            valor = ttk.Label(
                metrica, text='0',
                style=f'MigrationMetricValue.{clave}.TLabel',
            )
            valor.grid(row=1, column=1, sticky='w', pady=(ESPACIO_XS, 0))
            self.estadisticas_migracion[clave] = valor

        btn_frame = ttk.Frame(lbl_prog, style='App.TFrame')
        btn_frame.grid(row=4, column=0, sticky='ew', pady=(ESPACIO_M, 0))
        self.btn_ejecutar = ttk.Button(
            btn_frame, text='Iniciar migración', style='Primary.TButton',
            command=self._iniciar_migracion,
        )
        self.btn_ejecutar.pack(side='right', padx=(ESPACIO_S, 0))
        self.btn_detener = ttk.Button(
            btn_frame, text='Detener', style='Secondary.TButton',
            command=self._solicitar_detencion, state='disabled',
        )
        self.btn_detener.pack(side='left', padx=(0, ESPACIO_S))

        self.acciones_fin_migracion = ttk.Frame(lbl_prog, style='App.TFrame')
        self.acciones_fin_migracion.grid(row=3, column=0, sticky='ew', pady=(ESPACIO_M, 0))
        self.lbl_resultado_migracion = ttk.Label(
            self.acciones_fin_migracion, style='CardHint.TLabel', wraplength=760,
        )
        self.lbl_resultado_migracion.pack(anchor='w')
        self.btn_verificar_lote = ttk.Button(
            btn_frame, text='Verificar lote', style='Primary.TButton',
            command=self._verificar_lote_finalizado,
        )
        self.btn_volver_inicio = ttk.Button(
            btn_frame, text='Volver al inicio', style='Secondary.TButton',
            command=self._volver_inicio_migracion,
        )
        self.btn_otra_migracion = ttk.Button(
            btn_frame, text='Preparar otra migración', style='Primary.TButton',
            command=self._preparar_otra_migracion,
        )
        self.acciones_fin_migracion.grid_remove()

    def _actualizar_flujo_migracion(self, paso_actual):
        """Actualiza los indicadores de las etapas de migración."""
        for indice, (paso, numero, etiqueta, detalle) in enumerate(
            self._pasos_flujo_migracion,
        ):
            if indice == paso_actual:
                fondo, color = PRIMARIO_SUAVE, TEXTO_PRIMARIO
                fondo_numero, color_numero = PRIMARIO, TEXTO_INVERSO
                texto_numero = str(indice + 1)
            elif indice < paso_actual:
                fondo, color = EXITO_SUAVE, EXITO
                fondo_numero, color_numero = EXITO, TEXTO_INVERSO
                texto_numero = '✓'
            else:
                fondo, color = SUPERFICIE_ALT, TEXTO_SECUNDARIO
                fondo_numero, color_numero = SUPERFICIE_ALT, TEXTO_SECUNDARIO
                texto_numero = str(indice + 1)
            paso.configure(bg=fondo)
            etiqueta.configure(background=fondo, foreground=color)
            detalle.configure(background=fondo)
            numero.configure(
                text=texto_numero, background=fondo_numero,
                foreground=color_numero,
            )
        for indice, conector in enumerate(self._conectores_flujo_migracion):
            conector.configure(
                background=EXITO if indice < paso_actual else BORDE,
            )

    def _crear_pestana_config(self):
        """Construye los controles de equivalencias, formato y guardado."""
        pagina = self.frame_config
        pagina.configure(padding=(ESPACIO_L, ESPACIO_M, ESPACIO_L, ESPACIO_M))
        # Reserva la fila de acciones antes de repartir el alto entre los campos.
        acciones = ttk.Frame(pagina, style='App.TFrame')
        acciones.pack(side='bottom', fill='x', pady=(ESPACIO_M, 0))
        f = area_desplazable(pagina)
        self._encabezado_pagina(
            f, 'Prepara los datos', icono='settings',
        )
        tarjetas = ttk.Frame(f, style='App.TFrame')
        tarjetas.pack(fill='both', expand=True)
        tarjetas.columnconfigure(0, weight=1, uniform='mapeos')
        tarjetas.columnconfigure(1, weight=1, uniform='mapeos')

        def guia_equivalencia(parent, origen, destino, ejemplo, icono):
            guia = ttk.Frame(parent, style='Tarjeta.TFrame')
            guia.pack(fill='x', pady=(0, ESPACIO_XS))
            crear_icono(
                guia, icono, color=TEXTO_PRIMARIO, size=18, fondo=SUPERFICIE,
            ).pack(side='left', padx=(0, ESPACIO_XS))
            ttk.Label(
                guia, text=origen, style='Field.TLabel',
            ).pack(side='left')
            ttk.Label(
                guia, text='→', style='CardMetric.TLabel',
            ).pack(side='left', padx=ESPACIO_XS)
            ttk.Label(
                guia, text=destino, style='Field.TLabel',
            ).pack(side='left')
            indicador = tk.Label(
                guia, text='', background=SUPERFICIE_ALT,
                foreground=TEXTO_SECUNDARIO,
                font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                padx=ESPACIO_S, pady=ESPACIO_XS,
            )
            indicador.pack(side='right')
            ttk.Label(
                parent, text=f'Ejemplo: {ejemplo}', style='CardHint.TLabel',
            ).pack(anchor='w', pady=(0, ESPACIO_S))
            return indicador

        lbl_map = seccion_tarjeta(tarjetas, 'Sucursales')
        lbl_map.grid(row=0, column=0, sticky='nsew', padx=(0, ESPACIO_S))
        lbl_map.columnconfigure(0, weight=1)
        self.lbl_estado_mapeo_sucursales = guia_equivalencia(
            lbl_map, 'Código de biblioteca', 'Sucursal Koha',
            '165 → ITT', 'database',
        )
        txt_frame = ttk.Frame(lbl_map, style='Tarjeta.TFrame')
        txt_frame.pack(fill='both', expand=True)
        self.txt_mapeo = tk.Text(
            txt_frame, width=42, height=8, wrap='none',
            font=(FUENTE_MONO, 10), bg=FONDO_CAMPO_TEXTO, fg=TEXTO,
            insertbackground=TEXTO_PRIMARIO, relief='flat',
            padx=10, pady=ESPACIO_M, highlightthickness=1,
            highlightbackground=BORDE,
        )
        self.txt_mapeo.pack(side='left', fill='both', expand=True)
        scroll = ttk.Scrollbar(txt_frame, command=self.txt_mapeo.yview)
        scroll.pack(side='right', fill='y')
        self.txt_mapeo.configure(yscrollcommand=scroll.set)

        ejemplo = json.dumps(self.config.get('koha_branch_mapping', {}), indent=2, ensure_ascii=False)
        self.txt_mapeo.insert('1.0', ejemplo)
        self.txt_mapeo.edit_modified(False)
        self.txt_mapeo.bind('<<Modified>>', self._texto_mapeo_modificado)

        lbl_status = seccion_tarjeta(tarjetas, 'Estados de ejemplares')
        lbl_status.grid(row=0, column=1, sticky='nsew', padx=(ESPACIO_S, 0))
        lbl_status.columnconfigure(0, weight=1)
        self.lbl_estado_mapeo_ejemplares = guia_equivalencia(
            lbl_status, 'Disponibilidad Access', 'Estado Koha',
            '"0" → "available"', 'check',
        )
        status_frame = ttk.Frame(lbl_status, style='Tarjeta.TFrame')
        status_frame.pack(fill='both', expand=True)
        self.txt_status = tk.Text(
            status_frame, width=42, height=8, wrap='none',
            font=(FUENTE_MONO, 10), bg=FONDO_CAMPO_TEXTO, fg=TEXTO,
            insertbackground=TEXTO_PRIMARIO, relief='flat',
            padx=10, pady=ESPACIO_M, highlightthickness=1,
            highlightbackground=BORDE,
        )
        self.txt_status.pack(side='left', fill='both', expand=True)
        scroll_status = ttk.Scrollbar(status_frame, command=self.txt_status.yview)
        scroll_status.pack(side='right', fill='y')
        self.txt_status.configure(yscrollcommand=scroll_status.set)
        ejemplo_status = json.dumps(self.config.get('item_status_mapping', {}), indent=2, ensure_ascii=False)
        self.txt_status.insert('1.0', ejemplo_status)
        self.txt_status.edit_modified(False)
        self.txt_status.bind('<<Modified>>', self._texto_mapeo_modificado)
        self._actualizar_estado_mapeos()

        lbl_tipos = seccion_tarjeta(f, 'Valores predeterminados')
        lbl_tipos.pack(fill='x', pady=(ESPACIO_L, ESPACIO_M))
        ttk.Label(
            lbl_tipos,
            text='Se usan cuando el archivo de origen no incluye estos datos.',
            style='CardHint.TLabel',
        ).pack(anchor='w', pady=(0, ESPACIO_S))

        grid_tipos = ttk.Frame(lbl_tipos, style='Tarjeta.TFrame')
        grid_tipos.pack(fill='x')
        for columna in (1, 3, 5, 7):
            grid_tipos.columnconfigure(columna, weight=1)

        self.entry_item_type_bib = self._campo(grid_tipos, 0, 0, 'Tipo de material', self.var_item_type_bib.get(), ancho=12)
        self.entry_item_type_item = self._campo(grid_tipos, 0, 2, 'Tipo de ejemplar', self.var_item_type_item.get(), ancho=12)
        self.entry_homebranch = self._campo(grid_tipos, 1, 0, 'Sucursal responsable', self.var_homebranch.get(), ancho=12)
        self.entry_holdingbranch = self._campo(grid_tipos, 1, 2, 'Sucursal donde se encuentra', self.var_holdingbranch.get(), ancho=12)
        for variable in (
            self.entry_item_type_bib, self.entry_item_type_item,
            self.entry_homebranch, self.entry_holdingbranch,
        ):
            variable.trace_add('write', self._configuracion_modificada)

        fila_perfil = ttk.Frame(lbl_tipos, style='Tarjeta.TFrame')
        fila_perfil.pack(fill='x', pady=(ESPACIO_S, 0))
        crear_icono(
            fila_perfil, 'file', color=TEXTO_SECUNDARIO,
            size=17, fondo=SUPERFICIE,
        ).pack(side='left', padx=(0, ESPACIO_XS))
        ttk.Label(
            fila_perfil, text='Reglas MARC', style='Field.TLabel',
        ).pack(side='left', padx=(0, ESPACIO_XS))
        self.nombre_framework = ttk.Label(fila_perfil, style='CardHint.TLabel')
        self.nombre_framework.pack(side='left')
        self._mostrar_framework()
        crear_icono(
            fila_perfil, 'chart', color=TEXTO_SECUNDARIO,
            size=17, fondo=SUPERFICIE,
        ).pack(side='left', padx=(ESPACIO_L, ESPACIO_XS))
        ttk.Label(
            fila_perfil, text='Edición Dewey', style='Field.TLabel',
        ).pack(side='left', padx=(0, ESPACIO_XS))
        self.edicion_dewey = tk.StringVar(value=next(
            (nombre for nombre, codigo in self.ediciones_dewey.items() if codigo == self.config.get('edicion_dewey')), 'Sin confirmar'))
        selector = ttk.Combobox(fila_perfil, textvariable=self.edicion_dewey, values=list(self.ediciones_dewey), state='readonly', width=14)
        selector.pack(side='left')
        selector.bind('<<ComboboxSelected>>', self._configuracion_modificada)
        ttk.Button(
            fila_perfil, text='Cargar reglas CSV', style='Secondary.TButton',
            command=self._seleccionar_framework,
        ).pack(side='right')

        ttk.Button(
            acciones, text='← Volver', style='Quiet.TButton',
            command=lambda: self._navegar(self.frame_conexion),
        ).pack(side='left')
        ttk.Button(
            acciones, text='Guardar configuración', style='Secondary.TButton',
            command=self._guardar_config,
        ).pack(side='right', padx=(ESPACIO_S, 0))
        self.btn_siguiente_migracion = ttk.Button(
            acciones, text='Continuar a migración  →', style='Primary.TButton',
            command=self._continuar_a_migracion, state='disabled',
        )
        self.btn_siguiente_migracion.pack(side='right')

    def cargar_config(self) -> Dict:
        """Carga los ajustes locales y maneja los errores de lectura."""
        try:
            return leer_configuracion(self.config_path)
        except (OSError, ValueError):
            messagebox.showwarning('Configuración no disponible',
                'No se pudo leer config.json. Revisa el archivo antes de guardar cambios. '
                'Se usarán los valores predeterminados.')
            return {}

    def _cargar_config_en_ui(self):
        """Aplica al formulario la configuración guardada para la sesión."""
        self.var_access_path.set(self.config.get('access', {}).get('path', ''))
        if self._administra_destino():
            self.entry_host.set(self.config.get('mysql', {}).get('host', 'localhost'))
            self.entry_port.set(str(self.config.get('mysql', {}).get('port', 3306)))
            self.entry_user.set(self.config.get('mysql', {}).get('user', 'root'))
            self.entry_pass.set(self.config.get('mysql', {}).get('password', ''))
            self.entry_db.set(self.config.get('mysql', {}).get('database', 'prometeo_marc'))

        self.var_item_type_bib.set(self.config.get(
            'item_type_bib', self.marc_converter.item_type_bib))
        self.var_item_type_item.set(self.config.get(
            'item_type_item', self.marc_converter.item_type_item))
        self.var_homebranch.set(self.config.get(
            'homebranch', self.marc_converter.homebranch))
        self.var_holdingbranch.set(self.config.get(
            'holdingbranch', self.marc_converter.holdingbranch))

        branch_map = self.config.get('koha_branch_mapping', {})
        status_map = self.config.get('item_status_mapping')

        if not branch_map:
            branch_map = {}
        if status_map is None:
            status_map = self.marc_converter.mapping_defaults()

        self.txt_mapeo.delete('1.0', tk.END)
        self.txt_mapeo.insert('1.0', json.dumps(branch_map, indent=2, ensure_ascii=False))

        self.txt_status.delete('1.0', tk.END)
        self.txt_status.insert('1.0', json.dumps(status_map, indent=2, ensure_ascii=False))
        self._actualizar_estado_mapeos()

    def _framework_actual(self):
        """Carga las reglas del framework de Koha seleccionado."""
        return cargar_framework(getattr(self, 'ruta_framework', ''))

    def _cargar_coleccion(self):
        """Restaura la colección disponible para la sesión actual."""
        guardada = self.config.get('colecciones_conexion', {}).get(self.usuario_nombre, {}).get('id')
        elegida = self._opciones_coleccion.get(self.numero_coleccion.get(), guardada)
        filas = self.auth_service.colecciones_disponibles_conexion(self.session_token) if self.auth_service else []
        self._opciones_coleccion = {fila['numero']: fila['id'] for fila in filas}
        self.selector_coleccion.configure(values=list(self._opciones_coleccion))
        numero = next((n for n, clave in self._opciones_coleccion.items() if clave == elegida), '')
        if len(filas) == 1:
            numero = filas[0]['numero']
        if self.numero_coleccion.get() != numero:
            self.numero_coleccion.set(numero)
        aviso = ''
        if not filas:
            aviso = ('Crea una colección en Usuarios.' if self.perfil_usuario == 'Administracion'
                     else 'Solicita al administrador que te asigne una colección.')
        self.aviso_coleccion.configure(text=aviso)

    def _cambio_coleccion(self, *_):
        """Actualiza el estado de la preparación al cambiar la colección."""
        self._actualizar_info_access()
        self._cambio_configuracion_mysql()

    def _coleccion_sesion(self):
        """Consulta la colección permitida por el servicio de autenticación."""
        preferencia = self.config.get('colecciones_conexion', {}).get(self.usuario_nombre, {})
        if self.auth_service:
            return self.auth_service.coleccion_conexion(self.session_token, preferencia.get('id'))

    def _lotes_visibles(self):
        """Filtra el historial según la colección y el perfil."""
        lotes = self.historial_lotes.listar(resumen=True)
        if self.perfil_usuario == 'Administracion' or not any(l.coleccion_id for l in lotes):
            return lotes
        clave = (self._coleccion_sesion() or {}).get('id')
        return [l for l in lotes if not l.coleccion_id or l.coleccion_id == clave]

    def _comprobar_coleccion_lote(self, lote):
        """Verifica que la colección de un lote esté autorizada para la sesión."""
        if lote and lote.coleccion_id and self.perfil_usuario != 'Administracion':
            if lote.coleccion_id != (self._coleccion_sesion() or {}).get('id'):
                raise AvisoUsuario('Este lote pertenece a otra colección.')

    def _obtener_lote_visible(self, identificador, *, resumen=False):
        """Recupera un lote y verifica que la sesión pueda consultarlo."""
        lote = self.historial_lotes.obtener(identificador, resumen=resumen)
        self._comprobar_coleccion_lote(lote)
        return lote

    def _descargar_constancia(self, identificador):
        """Descarga el PDF vigente para un lote visible."""
        if not self._sesion_valida():
            raise AvisoUsuario('Inicia sesión para descargar la constancia.')
        requerir_permiso(self.perfil_usuario, 'exportar_historial')
        lote = self._obtener_lote_visible(identificador, resumen=True)
        pdf = self.historial_lotes.leer_constancia(lote)
        # Reemitir solo las constancias antiguas afectadas, sin alterar el original.
        if VERSION_CONSTANCIA.encode('ascii') not in pdf:
            archivo, revision = self.historial_lotes.obtener_informe(identificador)
            if (revision and archivo.revision_confirmada_en == lote.revision_confirmada_en
                    and estado_final(archivo, revision) != ESTADOS[archivo.estado]):
                copia = BytesIO()
                generar_pdf(copia, archivo, revision)
                pdf = copia.getvalue()
        return descargar_pdf(lote, pdf)

    def _coleccion_validada(self):
        """Comprueba que la selección de colección corresponda a la sesión."""
        if self.auth_service is None:
            raise AvisoUsuario('Inicia sesión para seleccionar la colección de la migración.')
        return self.auth_service.coleccion_conexion(self.session_token, numero=self.numero_coleccion.get())

    def _mostrar_framework(self):
        nombre = os.path.basename(self.ruta_framework) if self.ruta_framework else 'Reglas del proyecto'
        self.nombre_framework.configure(text=nombre)

    def _seleccionar_framework(self):
        """Abre el selector para cargar y validar un framework CSV."""
        if not self._requiere_permiso('editar_configuracion'):
            return
        ruta = filedialog.askopenfilename(
            title='Seleccionar archivo de reglas del catálogo',
            filetypes=[('Archivo de reglas', '*.csv')],
        )
        if ruta:
            try:
                cargar_framework(ruta)
            except (OSError, ValueError) as exc:
                messagebox.showerror('Reglas del catálogo no válidas', mensaje_error(exc, 'No se pudo leer el archivo de reglas del catálogo. Selecciona un archivo válido e inténtalo de nuevo.'))
                return
            self.ruta_framework = ruta
            self._mostrar_framework()
            self._configuracion_modificada()

    def _guardar_config(self):
        """Valida la preparación y guarda los ajustes permitidos al perfil."""
        if not self._requiere_permiso('editar_configuracion'):
            return
        try:
            branch_mapping = self._parsear_json_texto(self.txt_mapeo.get('1.0', tk.END), {})
            status_mapping = self._parsear_json_texto(
                self.txt_status.get('1.0', tk.END), self.marc_converter.mapping_defaults())
            self._validar_mapeo_runtime(branch_mapping, 'sucursales')
            self._validar_mapeo_runtime(status_mapping, 'estados')
        except ValueError as exc:
            messagebox.showerror('Revisa la configuración', mensaje_error(exc, 'Revisa el puerto y las equivalencias de bibliotecas y estados.'))
            return
        if self._administra_destino() and not self._mysql_validado:
            messagebox.showwarning('Falta comprobar la conexión',
                                   'Ve a «Conexión» y pulsa «Comprobar conexión». Después vuelve aquí para guardar.')
            return
        if not self._destino_actual():
            messagebox.showwarning('Falta completar la configuración', AVISO_DESTINO_PENDIENTE)
            return
        config = {
            'access': {
                'path': self.var_access_path.get(),
                'driver': '{Microsoft Access Driver (*.mdb, *.accdb)}',
            },
            'mysql': self._conexion_mysql(),
            'koha_branch_mapping': branch_mapping,
            'framework_koha_csv': self.ruta_framework,
            'edicion_dewey': self.ediciones_dewey[self.edicion_dewey.get()],
            'item_status_mapping': status_mapping,
            'item_type_bib': self.entry_item_type_bib.get(),
            'item_type_item': self.entry_item_type_item.get(),
            'homebranch': self.entry_homebranch.get(),
            'holdingbranch': self.entry_holdingbranch.get(),
        }
        try:
            if not self.auth_service:
                raise AvisoUsuario('Inicia sesión para guardar la configuración.')
            with self.auth_service.guardar_conexion_coleccion(self.session_token, self.numero_coleccion.get()) as coleccion:
                config['colecciones_conexion'] = {
                    **self.cargar_config().get('colecciones_conexion', {}), self.usuario_nombre: coleccion,
                }
                perfil = self.auth_service.get_profile(self.session_token)
                guardar_ajustes(self.config_path, config, perfil)
            if self._administra_destino():
                self._mysql_guardado = dict(config['mysql'])
            self.config = config
            self._configuracion_confirmada = True
            messagebox.showinfo('Configuración guardada',
                'Se guardó la configuración. Ahora el ejecutor puede iniciar sesión y comprobar la conexión.'
                if self._administra_destino() else 'Se guardó la preparación. Los registros se guardarán en el mismo lugar.')
            self.log('Configuracion guardada.')
            self._actualizar_panel()
        except Exception as e:
            messagebox.showerror('Error', mensaje_error(e, 'No se pudo guardar la configuración. Comprueba que puedas guardar archivos en esta carpeta e inténtalo de nuevo.'))

    def _parsear_json_texto(self, texto: str, default: Any) -> Any:
        """Interpreta el JSON introducido en el formulario de equivalencias."""
        texto = texto.strip()
        if not texto:
            return default
        try:
            return json.loads(texto)
        except json.JSONDecodeError as exc:
            raise ValueError(f'JSON no válido en el mapeo: {exc.msg} (línea {exc.lineno}).') from exc

    @staticmethod
    def _validar_mapeo_runtime(mapeo, nombre):
        """Comprueba la estructura de las equivalencias antes de aplicarlas."""
        if (not isinstance(mapeo, dict)
                or any(not isinstance(origen, str) or not origen.strip()
                       or not isinstance(destino, str) or not destino.strip()
                       for origen, destino in mapeo.items())):
            raise ValueError(
                f'El mapeo de {nombre} debe ser un objeto JSON con claves y valores de texto no vacíos.'
            )

    def log(self, mensaje: str):
        if threading.current_thread() is not threading.main_thread():
            self._eventos_ui.put((self.log, (mensaje,)))
            return
        self._registro_log.append(mensaje)

    def _publicar_ui(self, funcion, *args):
        """Envía una actualización a la cola que consume el hilo de Tkinter."""
        self._eventos_ui.put((funcion, args))

    def _procesar_eventos_ui(self):
        """Ejecuta en Tkinter las actualizaciones publicadas por las tareas de fondo."""
        if self._cerrando:
            return
        for _ in range(100):
            try:
                funcion, args = self._eventos_ui.get_nowait()
            except Empty:
                break
            try:
                funcion(*args)
            except Exception as exc:
                self.log('[ERROR] No se pudo actualizar la vista del lote: ' + str(exc))
        self._after_ui = self.root.after(100, self._procesar_eventos_ui)

    @staticmethod
    def _firma_access(path):
        """Identifica la versión del respaldo seleccionado para las verificaciones."""
        try:
            datos = os.stat(path)
            return (os.path.normcase(os.path.abspath(path)), datos.st_size, datos.st_mtime_ns)
        except OSError:
            return None

    def _administra_destino(self):
        """Consulta si el perfil puede modificar el destino MySQL."""
        return tiene_permiso(self.perfil_usuario, 'administrar_destino_mysql')

    def _destino_actual(self):
        """Resuelve el destino válido desde el formulario autorizado o la configuración guardada."""
        try:
            if self._administra_destino():
                if not hasattr(self, 'entry_db'):
                    return {}
                return {'host': self.entry_host.get().strip(), 'port': validar_puerto(self.entry_port.get() or 3306),
                        'database': self.entry_db.get().strip()}
            mysql = getattr(self, '_mysql_guardado', {})
            if mysql.get('credencial_invalida') or not all(
                    isinstance(mysql.get(k), str) and mysql[k].strip() for k in ('host', 'user', 'database')):
                return {}
            return {'host': mysql['host'].strip(), 'port': validar_puerto(mysql.get('port', 3306)),
                    'database': mysql['database'].strip()}
        except ValueError:
            return {}

    def _conexion_mysql(self, coleccion_id=None):
        """Arma los parámetros de conexión para la colección autorizada."""
        destino = self._destino_actual()
        if not destino:
            raise ValueError(AVISO_DESTINO_PENDIENTE)
        if self._administra_destino():
            usuario, clave = self.entry_user.get().strip(), self.entry_pass.get()
        else:
            usuario = self._mysql_guardado['user']
            clave = self._mysql_guardado.get('password', '')
        config = {**destino, 'user': usuario, 'password': clave, 'charset': 'utf8mb4'}
        if coleccion_id is not None:
            config['coleccion_id'] = coleccion_id
        return config

    def _politica_lote(self, lote, demostracion=False):
        """Combina permisos, destino y estado para decidir las acciones disponibles."""
        firma = self._firma_access(self.var_access_path.get().strip()) if hasattr(self, 'var_access_path') else None
        validado = bool(lote and firma and self._validacion_access == firma
                        and os.path.normcase(os.path.abspath(lote.fuente)) == firma[0])
        destino = self._destino_actual()
        politica = acciones_lote(lote, ocupado=self.migracion_en_curso, fuente_validada=validado,
                                 destino_coincide=bool(lote and destino and lote.destino == destino), demostracion=demostracion,
                                 lote_activo_id=self._lote_actual_id, detencion_solicitada=self._detencion_solicitada.is_set())
        puede_revisar = tiene_permiso(self.perfil_usuario, 'revision_muestra')
        politica['resumen'] = bool(politica['resumen'] and tiene_permiso(self.perfil_usuario, 'exportar_historial')
                                   and self.historial_lotes.constancia_disponible(lote))
        politica['revision'] = politica['revision'] and puede_revisar
        politica['confirmar_revision'] = bool(
            politica['confirmar_revision'] and politica['revision']
        )
        politica['aviso_destino_revision'] = ''
        if (lote and lote.correctos and puede_revisar and not demostracion
                and not self.migracion_en_curso and lote.destino != destino):
            base = lote.destino.get('database')
            host = lote.destino.get('host')
            puerto = lote.destino.get('port')
            if base and host and puerto:
                if (self._administra_destino() and host == destino.get('host') and puerto == destino.get('port')
                        and not getattr(self, '_exportando', False)):
                    politica['revision'] = True
                    politica['aviso_destino_revision'] = f'La revisión abrirá la base {base} en {host}:{puerto}.'
                else:
                    politica['aviso_destino_revision'] = (
                        f'Este lote está en {host}:{puerto}. Pide al administrador que configure el acceso para revisarlo.'
                    )
            else:
                politica['aviso_destino_revision'] = 'El historial de este lote no indica dónde se guardaron sus fichas.'
        politica['nueva_migracion'] = not self.migracion_en_curso and tiene_permiso(
            self.perfil_usuario, 'iniciar_nueva_migracion',
        )
        politica['incidencias'] = bool(
            politica['incidencias']
            and tiene_permiso(self.perfil_usuario, 'ver_incidencias')
        )
        politica['proponer_correccion'] = bool(
            politica['revision']
            and tiene_permiso(self.perfil_usuario, 'proponer_correccion')
        )
        politica['aprobar_correccion'] = bool(
            politica['revision']
            and tiene_permiso(self.perfil_usuario, 'aprobar_correccion')
        )
        politica['registrar_observacion'] = bool(
            politica['revision']
            and tiene_permiso(self.perfil_usuario, 'registrar_observacion')
        )
        politica['reprocesar'] = bool(
            politica.get('reprocesar')
            and tiene_permiso(self.perfil_usuario, 'reprocesar_lote')
            and (self._administra_destino() or (destino and lote.destino == destino))
        )
        politica['exportar'] = bool(
            politica['exportar']
            and tiene_permiso(self.perfil_usuario, 'aprobar_exportacion')
        )
        politica['exportar_historial'] = tiene_permiso(
            self.perfil_usuario, 'exportar_historial',
        )
        politica['iniciar'] = bool(
            politica['iniciar']
            and tiene_permiso(self.perfil_usuario, 'iniciar_conversion')
        )
        politica['detener'] = bool(
            politica['detener']
            and tiene_permiso(self.perfil_usuario, 'detener_conversion')
        )
        if self.historial_lotes.solo_lectura:
            politica['iniciar'] = False
        return politica

    def _actualizar_panel(self):
        """Sincroniza el panel con el historial y el progreso de la migración."""
        if not hasattr(self, 'panel_lotes') or not hasattr(self, 'btn_ejecutar'):
            return
        self.panel_lotes.actualizar()
        lote = self.historial_lotes.obtener(self._lote_actual_id, resumen=True)
        politica = self._politica_lote(lote)
        access_validado = bool(
            self._validacion_access
            and self._validacion_access == self._firma_access(
                self.var_access_path.get().strip(),
            )
        )
        conexiones_listas = access_validado and self._mysql_validado
        preparado = conexiones_listas
        activo = self.migracion_en_curso or self._preparando_lote
        paso_actual = (
            2 if self._lote_resultado_id else 1 if activo else 0
        )
        self._actualizar_flujo_migracion(paso_actual)
        mostrar_inicio = bool(
            self._pagina_autorizada(self.frame_migracion)
            and not activo and not self._lote_resultado_id
        )
        inicio_disponible = bool(
            mostrar_inicio and not self.historial_lotes.solo_lectura
            and tiene_permiso(self.perfil_usuario, 'iniciar_conversion')
            and preparado
            and (lote is None or politica['iniciar'])
        )
        if mostrar_inicio:
            self.btn_ejecutar.pack(side='right', padx=(ESPACIO_S, 0))
        else:
            self.btn_ejecutar.pack_forget()
        self.btn_ejecutar.configure(
            state='normal' if inicio_disponible else 'disabled',
        )
        mostrar_conexion = False
        if activo:
            color_estado = TEXTO_PRIMARIO
            fondo_estado = PRIMARIO_SUAVE
        elif self._lote_resultado_id:
            colores_estado = (
                COLORES_ESTADO_LOTE.get(lote.estado) if lote else None
            )
            color_estado = (
                colores_estado['texto'] if colores_estado else TEXTO_PRIMARIO
            )
            fondo_estado = (
                colores_estado['fondo'] if colores_estado else PRIMARIO_SUAVE
            )
        elif self.historial_lotes.solo_lectura:
            self.lbl_estado.configure(text='El historial está en solo lectura.')
            color_estado, fondo_estado = ADVERTENCIA, ADVERTENCIA_SUAVE
        elif not access_validado:
            self.lbl_estado.configure(
                text='Valida el archivo de origen para continuar.',
            )
            color_estado, fondo_estado = TEXTO_PRIMARIO, PRIMARIO_SUAVE
            mostrar_conexion = True
        elif not self._mysql_validado:
            self.lbl_estado.configure(
                text='Valida la conexión de destino para continuar.',
            )
            color_estado, fondo_estado = TEXTO_PRIMARIO, PRIMARIO_SUAVE
            mostrar_conexion = True
        elif not tiene_permiso(self.perfil_usuario, 'iniciar_conversion'):
            self.lbl_estado.configure(text='No tienes permiso para iniciar.')
            color_estado, fondo_estado = ADVERTENCIA, ADVERTENCIA_SUAVE
        elif inicio_disponible:
            self.lbl_estado.configure(text='Listo para iniciar.')
            color_estado, fondo_estado = EXITO, EXITO_SUAVE
        else:
            self.lbl_estado.configure(text='Inicio no disponible para este lote.')
            color_estado, fondo_estado = ADVERTENCIA, ADVERTENCIA_SUAVE

        if mostrar_conexion and self._pagina_autorizada(self.frame_conexion):
            self.btn_revisar_conexion.grid()
        else:
            self.btn_revisar_conexion.grid_remove()
        self.marco_estado_progreso.configure(background=fondo_estado)
        self.lbl_estado.configure(
            background=fondo_estado, foreground=color_estado,
        )
        colorear_icono(
            self.icono_estado_migracion, color_estado, fondo=fondo_estado,
        )
        preparando = self._preparando_lote and tiene_permiso(self.perfil_usuario, 'detener_conversion')
        deteniendo = preparando and self._detencion_solicitada.is_set()
        if activo and tiene_permiso(self.perfil_usuario, 'detener_conversion'):
            self.btn_detener.pack(side='right', padx=(ESPACIO_S, 0))
        else:
            self.btn_detener.pack_forget()
        self.btn_detener.configure(
            state='normal' if politica['detener'] or (preparando and not deteniendo) else 'disabled',
            text='Deteniendo…' if politica['detencion_solicitada'] or deteniendo else 'Detener',
        )
        self._actualizar_navegacion_secuencial()

    def _solicitar_detencion(self, identificador=None):
        """Solicita que la migración se detenga al llegar a un punto seguro."""
        if not self._requiere_permiso('detener_conversion'):
            return
        if self._preparando_lote and identificador is None:
            self._detencion_solicitada.set()
            self.lbl_estado.configure(text='Deteniendo…')
            self._actualizar_panel()
            return
        identificador = identificador or self._lote_actual_id
        lote = self.historial_lotes.obtener(identificador, resumen=True)
        if not self._politica_lote(lote)['detener']:
            return
        self._detencion_solicitada.set()
        self.log(f'Lote {identificador}: detención solicitada por el usuario.')
        self.lbl_estado.configure(text='Detención solicitada; termina el paso actual…')
        self._actualizar_panel()

    def _iniciar_desde_panel(self, identificador):
        """Abre la ejecución del lote seleccionado."""
        lote = self._obtener_lote_visible(identificador, resumen=True)
        if not self._politica_lote(lote)['iniciar']:
            messagebox.showwarning('Acción no disponible', 'Valida el respaldo seleccionado antes de iniciar ese lote.')
            return
        self._lote_actual_id = identificador
        self._iniciar_migracion()

    def _limpiar_estado_migracion(self):
        """Reinicia los controles y contadores de la ejecución anterior."""
        self._detencion_solicitada.clear()
        self.progress['value'] = 0
        self.lbl_porcentaje.configure(text='0 %')
        self.lbl_estado.configure(text='Listo para iniciar.')
        self._actualizar_estadisticas_migracion(0, 0, 0, 0, 0)
        self.lbl_resultado_migracion.configure(text='')
        self.acciones_fin_migracion.grid_remove()
        for boton in (
            self.btn_verificar_lote, self.btn_volver_inicio,
            self.btn_otra_migracion, self.btn_detener,
        ):
            boton.pack_forget()
        self.btn_ejecutar.configure(
            text='Iniciar migración', style='Primary.TButton',
        )

    def _actualizar_estadisticas_migracion(
        self, guardadas, omitidas, errores, correcciones, ejemplares,
    ):
        valores = {
            'guardadas': guardadas,
            'omitidas': omitidas,
            'errores': errores,
            'correcciones': correcciones,
            'ejemplares': ejemplares,
        }
        for clave, valor in valores.items():
            texto = '—' if valor is None else f'{valor:,}'
            self.estadisticas_migracion[clave].configure(text=texto)

    def _preparar_nueva_migracion(self):
        """Inicializa el formulario para recibir una migración nueva."""
        self._lote_reprocesar_id = None
        self._lote_actual_id = None
        self._lote_resultado_id = None
        self._configuracion_confirmada = False
        self._limpiar_estado_migracion()
        self._actualizar_panel()
        self._navegar(self.frame_conexion)

    def _preparar_otra_migracion(self):
        """Vuelve a la preparación para iniciar otro lote."""
        if not self._requiere_permiso('iniciar_nueva_migracion'):
            return
        if self.migracion_en_curso or self._preparando_lote:
            return
        if self.historial_lotes.solo_lectura:
            messagebox.showerror(
                'Historial no disponible',
                'Resuelve el problema del historial antes de preparar otra migración.',
            )
            return
        self._lote_reprocesar_id = None
        self._lote_actual_id = None
        self._lote_resultado_id = None
        self._limpiar_estado_migracion()
        self._actualizar_panel()
        self._navegar(self.frame_migracion)

    def _reprocesar_desde_panel(self, identificador):
        """Comprueba colección, destino y origen antes de preparar el reproceso."""
        if not self._requiere_permiso('reprocesar_lote'):
            return
        lote = self._obtener_lote_visible(identificador, resumen=True)
        if lote and not self._administra_destino() and lote.destino != self._destino_actual():
            messagebox.showwarning('Destino diferente', 'Pide a Administración que configure el destino original del lote.')
            return
        if not self._politica_lote(lote).get('reprocesar'):
            messagebox.showwarning(
                'Reprocesamiento no disponible',
                'Solo se pueden reprocesar lotes finalizados, detenidos o con incidencias.',
            )
            return
        if not lote.destino:
            messagebox.showerror(
                'Destino no registrado',
                'No se sabe dónde se guardaron las fichas de este lote. Pide ayuda al administrador antes de volver a migrarlo.',
            )
            return
        if not os.path.isfile(lote.fuente):
            messagebox.showerror(
                'Archivo no disponible',
                'No se encontró el archivo usado por este lote. Selecciona o restaura el archivo original.',
            )
            return
        if not messagebox.askyesno(
            'Reprocesar lote',
            f'Se creará un nuevo intento a partir de {identificador}. '
            'Las fichas guardadas se conservarán; se volverán '
            'a revisar las fichas y se completarán los registros o ejemplares faltantes. '
            'Deberás comprobar el respaldo y la conexión antes de iniciar. ¿Continuar?',
        ):
            return

        self._lote_reprocesar_id = lote.id
        self._lote_actual_id = None
        self._lote_resultado_id = None
        self._limpiar_estado_migracion()
        self.var_access_path.set(lote.fuente)
        self.var_limite.set(
            str(lote.total_objetivo)
            if lote.total_objetivo < lote.total_recibidos else '0'
        )
        self.var_saltar_existentes.set(True)
        if self._administra_destino():
            self.entry_host.set(lote.destino['host'])
            self.entry_port.set(str(lote.destino['port']))
            self.entry_db.set(lote.destino['database'])
        self._validacion_access = None
        self._total_access = None
        self._mysql_validado = False
        self._configuracion_confirmada = False
        self._actualizar_info_access()
        self._navegar(self.frame_conexion)

    def cerrar(self):
        """Cierra la aplicación y atiende las tareas activas."""
        if self._exportando:
            messagebox.showinfo('Exportación en curso', 'Espera a que termine la escritura del archivo.')
            return
        if self.migracion_en_curso:
            messagebox.showwarning('Migración en curso', 'Pulsa Detener migración y espera a que termine la operación en curso antes de cerrar.')
            return
        self._cerrando = True
        self.root.after_cancel(self._after_ui)
        self.root.destroy()

    def _sesion_valida(self) -> bool:
        """Comprueba si la sesión de la ventana todavía está activa."""
        if not hasattr(self, 'auth_service') or self.auth_service is None:
            return True
        try:
            self.auth_service.require_authenticated(self.session_token)
            return True
        except PermissionError as error:
            messagebox.showerror('Sesión cerrada', str(error))
            return False

    def _cerrar_sesion(self):
        """Invalida la sesión y devuelve el control al inicio de sesión."""
        if self.migracion_en_curso or self._exportando:
            self.cerrar()
            return
        if self.auth_service is not None:
            self.auth_service.logout(self.session_token)
        if self.on_logout is not None:
            self.on_logout()
        else:
            self.cerrar()

    def _crear_pestana_usuarios(self):
        """Construye el registro de cuentas y la asignación de colecciones."""
        f = area_desplazable(self.frame_usuarios)
        f.configure(padding=(ESPACIO_L, ESPACIO_M, ESPACIO_L, ESPACIO_XL))
        self._encabezado_pagina(
            f, 'Gestión de usuarios', icono='users',
        )
        pestanas = ttk.Notebook(f, style='Revision.TNotebook')
        pestanas.pack(fill='both', expand=True)
        cuentas = ttk.Frame(pestanas, style='App.TFrame')
        bibliotecas = ttk.Frame(pestanas, style='App.TFrame')
        pestanas.add(cuentas, text='Nueva cuenta')
        pestanas.add(bibliotecas, text='Colecciones y asignaciones')
        contenido = ttk.Frame(cuentas, style='App.TFrame')
        contenido.pack(fill='x', anchor='n')
        contenido.columnconfigure((0, 1), weight=1, uniform='usuario_columnas')

        credenciales = seccion_tarjeta(contenido, 'Credenciales')
        credenciales.grid(
            row=0, column=0, sticky='nsew', padx=(0, ESPACIO_S),
        )
        credenciales.columnconfigure((0, 1), weight=1, uniform='campos_usuario')

        def etiqueta_campo(parent, texto, nombre_icono, fila, columna, columna_fin=None):
            grupo = ttk.Frame(parent, style='Tarjeta.TFrame')
            grupo.grid(
                row=fila, column=columna,
                columnspan=1 if columna_fin is None else columna_fin,
                sticky='w', pady=(0, ESPACIO_XS),
            )
            crear_icono(
                grupo, nombre_icono, color=TEXTO_SECUNDARIO,
                size=16, fondo=SUPERFICIE,
            ).pack(side='left', padx=(0, ESPACIO_XS))
            ttk.Label(grupo, text=texto, style='Field.TLabel').pack(side='left')

        etiqueta_campo(credenciales, 'Nombre de usuario', 'user', 0, 0, 2)
        var_usuario = tk.StringVar()
        entrada_usuario = ttk.Entry(credenciales, textvariable=var_usuario)
        entrada_usuario.grid(
            row=1, column=0, columnspan=2, sticky='ew',
            pady=(0, ESPACIO_M),
        )

        etiqueta_campo(credenciales, 'Contraseña', 'lock', 2, 0)
        etiqueta_campo(credenciales, 'Confirmar contraseña', 'check', 2, 1)
        var_contrasena = tk.StringVar()
        var_confirmacion = tk.StringVar()
        entrada_contrasena = ttk.Entry(
            credenciales, textvariable=var_contrasena, show='*',
        )
        entrada_contrasena.grid(
            row=3, column=0, sticky='ew', padx=(0, ESPACIO_S),
            pady=(0, ESPACIO_S),
        )
        entrada_confirmacion = ttk.Entry(
            credenciales, textvariable=var_confirmacion, show='*',
        )
        entrada_confirmacion.grid(
            row=3, column=1, sticky='ew', pady=(0, ESPACIO_S),
        )

        mostrar_contrasena = tk.BooleanVar(value=False)

        def alternar_visibilidad():
            mascara = '' if mostrar_contrasena.get() else '*'
            entrada_contrasena.configure(show=mascara)
            entrada_confirmacion.configure(show=mascara)

        ttk.Checkbutton(
            credenciales, text='Mostrar contraseña',
            variable=mostrar_contrasena, command=alternar_visibilidad,
        ).grid(row=4, column=0, columnspan=2, sticky='w')

        etiqueta_campo(credenciales, 'Número de colección', 'database', 5, 0)
        numero_nueva = tk.StringVar()
        coleccion_nueva = ttk.Combobox(credenciales, textvariable=numero_nueva, state='readonly')
        coleccion_nueva.grid(row=6, column=0, columnspan=2, sticky='ew')
        colecciones = {}

        perfil = seccion_tarjeta(contenido, 'Perfil de acceso')
        perfil.grid(row=0, column=1, sticky='nsew', padx=(ESPACIO_S, 0))
        perfil.columnconfigure((0, 1), weight=1, uniform='perfiles_usuario')
        ttk.Label(
            perfil, text='Selecciona los permisos para esta cuenta.',
            style='CardHint.TLabel',
        ).grid(row=0, column=0, columnspan=2, sticky='w',
               pady=(0, ESPACIO_S))
        perfiles = (
            ('Ejecucion', 'Ejecución', 'play', 'Migra y reprocesa registros.'),
            ('Revision', 'Revisión', 'eye', 'Revisa fichas y propone correcciones.'),
            ('Aprobacion', 'Aprobación', 'check', 'Aprueba correcciones y exporta fichas.'),
            ('Administracion', 'Administración', 'settings', 'Gestiona usuarios y permisos.'),
        )
        var_perfil = tk.StringVar(value='Ejecucion')
        tarjetas_perfil = {}
        for indice, (valor, titulo, nombre_icono, descripcion) in enumerate(perfiles):
            fondo = SUPERFICIE_ALT
            tarjeta_perfil = tk.Frame(
                perfil, background=fondo, padx=ESPACIO_S, pady=ESPACIO_S,
                highlightthickness=1, highlightbackground=BORDE,
                highlightcolor=PRIMARIO,
            )
            fila, columna = divmod(indice, 2)
            tarjeta_perfil.grid(
                row=fila + 1, column=columna, sticky='ew',
                padx=(0 if columna == 0 else ESPACIO_XS, ESPACIO_XS),
                pady=(0, ESPACIO_XS),
            )
            tarjeta_perfil.columnconfigure(1, weight=1)
            icono_perfil = crear_icono(
                tarjeta_perfil, nombre_icono,
                color=TEXTO_SECUNDARIO, size=20, fondo=fondo,
            )
            icono_perfil.grid(
                row=0, column=0, rowspan=2, sticky='w',
                padx=(0, ESPACIO_S),
            )
            selector_perfil = tk.Radiobutton(
                tarjeta_perfil, text=titulo, variable=var_perfil,
                value=valor, background=fondo, foreground=TEXTO,
                activebackground=fondo, activeforeground=TEXTO_PRIMARIO,
                selectcolor=PRIMARIO_SUAVE, font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'),
                highlightthickness=0, borderwidth=0, padx=0, pady=0,
            )
            selector_perfil.grid(row=0, column=1, sticky='w')
            detalle_perfil = tk.Label(
                tarjeta_perfil, text=descripcion, background=fondo,
                foreground=TEXTO_MUTADO, font=(FUENTE, TAM_CUERPO),
                anchor='w', justify='left', wraplength=210,
            )
            detalle_perfil.grid(
                row=1, column=1, sticky='w', pady=(ESPACIO_XS, 0),
            )
            tarjetas_perfil[valor] = (
                tarjeta_perfil, icono_perfil, selector_perfil, detalle_perfil,
            )

            def elegir_perfil(_evento, valor_perfil=valor):
                var_perfil.set(valor_perfil)

            for control in (tarjeta_perfil, icono_perfil, detalle_perfil):
                control.bind('<Button-1>', elegir_perfil)

        def actualizar_tarjetas_perfil(*_args):
            seleccionado = var_perfil.get()
            for valor, (marco, icono, selector, detalle) in tarjetas_perfil.items():
                activo = valor == seleccionado
                fondo = PRIMARIO_SUAVE if activo else SUPERFICIE_ALT
                borde = PRIMARIO if activo else BORDE
                color = TEXTO_PRIMARIO if activo else TEXTO_SECUNDARIO
                marco.configure(background=fondo, highlightbackground=borde)
                selector.configure(
                    background=fondo, activebackground=fondo,
                    foreground=color,
                )
                detalle.configure(background=fondo)
                colorear_icono(icono, PRIMARIO if activo else TEXTO_SECUNDARIO,
                               fondo=fondo)

        var_perfil.trace_add('write', actualizar_tarjetas_perfil)
        actualizar_tarjetas_perfil()
        self.var_perfil_nuevo_usuario = var_perfil
        self.tarjetas_perfil_usuario = tarjetas_perfil

        self.marco_estado_usuario = tk.Frame(
            cuentas, background=SUPERFICIE_ALT,
            padx=ESPACIO_M, pady=ESPACIO_S,
        )
        self.marco_estado_usuario.pack(fill='x', pady=(ESPACIO_M, 0))
        self.icono_estado_usuario = crear_icono(
            self.marco_estado_usuario, 'activity',
            color=TEXTO_MUTADO, size=18, fondo=SUPERFICIE_ALT,
        )
        self.icono_estado_usuario.pack(side='left', padx=(0, ESPACIO_S))
        self.lbl_usuario_estado = tk.Label(
            self.marco_estado_usuario,
            text='Completa los datos para crear la cuenta.',
            background=SUPERFICIE_ALT, foreground=TEXTO_MUTADO,
            font=(FUENTE, TAM_CAMPO_ETIQUETA, 'bold'), anchor='w',
        )
        self.lbl_usuario_estado.pack(side='left', fill='x', expand=True)

        def registrar():
            """Valida el formulario y registra una cuenta con su perfil."""
            try:
                self.auth_service.require_admin(self.session_token)
                usuario = entrada_usuario.get().strip()
                contrasena = entrada_contrasena.get()
                confirmacion = entrada_confirmacion.get()
                perfil = var_perfil.get()
                if not usuario or not contrasena or not confirmacion:
                    raise AvisoUsuario('Completa todos los campos para crear la cuenta.')
                if contrasena != confirmacion:
                    raise AvisoUsuario('Las contraseñas no coinciden. Escríbelas de nuevo.')
                if numero_nueva.get() not in colecciones:
                    raise AvisoUsuario('Selecciona una colección para la cuenta.')
                self.auth_service.create_user(usuario, contrasena, perfil, coleccion_id=colecciones[numero_nueva.get()])
            except sqlite3.IntegrityError:
                messagebox.showerror('Registro rechazado', 'Ese usuario ya existe.', parent=self.root)
                entrada_usuario.focus_set()
                return
            except (PermissionError, ValueError) as error:
                messagebox.showerror('Registro rechazado', mensaje_error(error, 'No se pudo crear la cuenta. Revisa el nombre, la contraseña y el perfil elegido.'), parent=self.root)
                return
            entrada_usuario.delete(0, tk.END)
            entrada_contrasena.delete(0, tk.END)
            entrada_confirmacion.delete(0, tk.END)
            mostrar_contrasena.set(False)
            alternar_visibilidad()
            nombre_perfil = next(
                (nombre for valor, nombre, _, _ in perfiles if valor == perfil),
                perfil,
            )
            self.marco_estado_usuario.configure(background=EXITO_SUAVE)
            colorear_icono(
                self.icono_estado_usuario, EXITO, fondo=EXITO_SUAVE,
            )
            self.lbl_usuario_estado.configure(
                text=f'Cuenta creada: {usuario} · perfil {nombre_perfil}.',
                background=EXITO_SUAVE, foreground=EXITO,
            )
            self.log(f'[OK] Usuario {usuario} creado con perfil {perfil}.')
            actualizar_listas()

        acciones = ttk.Frame(cuentas, style='App.TFrame')
        acciones.pack(fill='x', pady=(ESPACIO_M, 0))
        botones = ttk.Frame(acciones, style='App.TFrame')
        botones.pack(side='right')
        ttk.Button(
            botones, text='Limpiar', style='Quiet.TButton',
            command=lambda: (
                entrada_usuario.delete(0, tk.END),
                entrada_contrasena.delete(0, tk.END),
                entrada_confirmacion.delete(0, tk.END),
                mostrar_contrasena.set(False),
                alternar_visibilidad(),
            ),
        ).pack(side='right', padx=(ESPACIO_S, 0))
        boton_crear = ttk.Button(
            botones, text='Crear cuenta', style='Primary.TButton',
            command=registrar, state='disabled',
        )
        boton_crear.pack(side='right')
        crear_icono(
            botones, 'plus', color=TEXTO_INVERSO, size=16, fondo=PRIMARIO,
        ).pack(side='right', padx=(0, ESPACIO_XS))

        def actualizar_estado_formulario(*_args):
            usuario = var_usuario.get().strip()
            contrasena = var_contrasena.get()
            confirmacion = var_confirmacion.get()
            if not usuario or not contrasena or not confirmacion:
                texto = 'Completa los datos para crear la cuenta.'
                color, fondo = TEXTO_MUTADO, SUPERFICIE_ALT
                disponible = False
            elif contrasena != confirmacion:
                texto = 'Las contraseñas no coinciden.'
                color, fondo = ERROR, ERROR_SUAVE
                disponible = False
            elif numero_nueva.get() not in colecciones:
                texto = 'Selecciona una colección para la cuenta.'
                color, fondo = TEXTO_MUTADO, SUPERFICIE_ALT
                disponible = False
            else:
                texto = 'Datos completos. Cuenta lista para crear.'
                color, fondo = EXITO, EXITO_SUAVE
                disponible = True
            boton_crear.configure(state='normal' if disponible else 'disabled')
            self.marco_estado_usuario.configure(background=fondo)
            self.lbl_usuario_estado.configure(
                text=texto, background=fondo, foreground=color,
            )
            colorear_icono(self.icono_estado_usuario, color, fondo=fondo)

        for variable in (var_usuario, var_contrasena, var_confirmacion, numero_nueva):
            variable.trace_add('write', actualizar_estado_formulario)
        self.btn_crear_usuario = boton_crear
        self.entry_nueva_contrasena = entrada_contrasena
        self.entry_confirmacion_contrasena = entrada_confirmacion
        entrada_usuario.bind('<Return>', lambda _evento: entrada_contrasena.focus_set())
        entrada_contrasena.bind('<Return>', lambda _evento: entrada_confirmacion.focus_set())
        entrada_confirmacion.bind('<Return>', lambda _evento: registrar())
        self.entry_nuevo_usuario = entrada_usuario

        catalogo = seccion_tarjeta(bibliotecas, 'COLECCIONES REGISTRADAS')
        catalogo.pack(fill='x', pady=(ESPACIO_S, ESPACIO_M))
        seleccion = ttk.Combobox(catalogo, state='readonly', width=20)
        seleccion.pack(side='left', padx=ESPACIO_S)
        asignaciones = seccion_tarjeta(bibliotecas, 'COLECCIÓN POR USUARIO')
        asignaciones.pack(fill='both', expand=True)
        tabla = ttk.Treeview(asignaciones, columns=('cuenta', 'perfil', 'numero'), show='headings',
                             selectmode='browse', style='Lotes.Treeview')
        for col, titulo in zip(tabla['columns'], ('Usuario', 'Perfil', 'Número de colección')):
            tabla.heading(col, text=titulo)
        barra = ttk.Frame(asignaciones, style='Tarjeta.TFrame')
        barra.pack(side='bottom', fill='x', pady=ESPACIO_S)
        scroll = ttk.Scrollbar(asignaciones, command=tabla.yview)
        scroll.pack(side='right', fill='y')
        tabla.configure(yscrollcommand=scroll.set)
        tabla.pack(fill='both', expand=True)
        ttk.Label(barra, text='Número de colección', style='Field.TLabel').pack(side='left')
        asignada = ttk.Combobox(barra, state='readonly', width=20)
        asignada.pack(side='left', padx=ESPACIO_S)

        def actualizar_listas():
            """Recarga los usuarios y las colecciones del panel de administración."""
            filas = self.auth_service.listar_colecciones(self.session_token)
            colecciones.clear()
            colecciones.update((fila['numero'], fila['id']) for fila in filas)
            for combo in (seleccion, asignada, coleccion_nueva):
                combo.configure(values=list(colecciones))
                if combo.get() not in colecciones:
                    combo.set(next(iter(colecciones), ''))
            tabla.delete(*tabla.get_children())
            for fila in self.auth_service.usuarios_colecciones(self.session_token):
                tabla.insert('', 'end', values=(fila['username'], fila['role'], fila['numero'] or 'Sin asignar'))

        def editar_coleccion(nueva):
            """Solicita el número y guarda el alta o la edición de la colección."""
            clave = None if nueva else colecciones.get(seleccion.get())
            if not nueva and not clave:
                return
            numero = simpledialog.askstring('Nueva colección' if nueva else 'Editar colección',
                                            'Número de colección', initialvalue='' if nueva else seleccion.get(),
                                            parent=self.root)
            if numero is None:
                return
            try:
                guardada = self.auth_service.guardar_coleccion(self.session_token, numero, clave)
                actualizar_listas()
                seleccion.set(next(n for n, clave in colecciones.items() if clave == guardada))
                self._cargar_coleccion()
            except (PermissionError, ValueError, sqlite3.Error) as exc:
                messagebox.showerror('Colecciones', mensaje_error(exc, 'No se pudo guardar la colección.'), parent=self.root)

        def asignar():
            """Asocia la cuenta seleccionada con su colección."""
            if not tabla.selection() or asignada.get() not in colecciones:
                messagebox.showwarning('Asignar colección', 'Selecciona un usuario y una colección.', parent=self.root)
                return
            usuario = tabla.item(tabla.selection()[0], 'values')[0]
            try:
                self.auth_service.asignar_coleccion(self.session_token, usuario, colecciones[asignada.get()])
                actualizar_listas()
                if usuario == self.usuario_nombre:
                    self._cargar_coleccion()
            except (PermissionError, ValueError, sqlite3.Error) as exc:
                messagebox.showerror('Asignar colección', mensaje_error(exc, 'No se pudo guardar la asignación.'), parent=self.root)

        ttk.Button(catalogo, text='Crear colección', command=lambda: editar_coleccion(True),
                   style='Primary.TButton').pack(side='left', padx=ESPACIO_S)
        ttk.Button(catalogo, text='Editar número', command=lambda: editar_coleccion(False),
                   style='Secondary.TButton').pack(side='left')
        ttk.Button(barra, text='Asignar colección', command=asignar, style='Primary.TButton').pack(side='left')
        self._actualizar_listas_usuarios = actualizar_listas

    def _seleccionar_access(self):
        """Solicita una copia de Access para la migración."""
        path = filedialog.askopenfilename(
            title='Seleccionar archivo del catálogo',
            filetypes=[('Archivos del catálogo', '*.mdb *.accdb'), ('Todos los archivos', '*.*')],
        )
        if path:
            self.var_access_path.set(path)

    def _actualizar_info_access(self):
        """Actualiza la información visible del archivo origen seleccionado."""
        path = self.var_access_path.get().strip()
        self._validacion_access = None
        self._total_access = None
        self._actualizar_panel()
        if not path:
            self.lbl_info_access.config(
                text='Selecciona un archivo .mdb o .accdb.',
            )
            self._establecer_estado_conexion(
                self.marco_estado_access, self.icono_estado_access,
                self.lbl_conteo_access,
                'Selecciona un archivo para validar el origen.',
                'pendiente',
            )
            self.btn_revisar_access.configure(state='disabled')
            return

        nombre = os.path.basename(path)
        if self._validando_access:
            self.btn_revisar_access.configure(state='disabled')
        else:
            self.btn_revisar_access.configure(state='normal')
        if os.path.isfile(path):
            try:
                tamano = os.path.getsize(path)
            except OSError:
                detalle_tamano = 'no disponible'
            else:
                unidades = ('B', 'KB', 'MB', 'GB', 'TB')
                valor = float(tamano)
                unidad = unidades[0]
                for unidad in unidades:
                    if valor < 1024 or unidad == unidades[-1]:
                        break
                    valor /= 1024
                detalle_tamano = f'{valor:.2f} {unidad}'
            self.lbl_info_access.config(
                text=f'{nombre} · {detalle_tamano} · solo lectura.',
            )
            self._establecer_estado_conexion(
                self.marco_estado_access, self.icono_estado_access,
                self.lbl_conteo_access, 'Pendiente de revisión.',
                'pendiente',
            )
        else:
            self.lbl_info_access.config(
                text=f'No se encuentra {nombre}. Revisa la ruta.',
            )
            self._establecer_estado_conexion(
                self.marco_estado_access, self.icono_estado_access,
                self.lbl_conteo_access, 'No se encontró el archivo.',
                'error',
            )

    def _validar_archivo_access(self, path: str) -> List[str]:
        """Comprueba que el respaldo seleccionado pueda usarse como origen."""
        reader = AccessReader(path)
        try:
            return reader.validar_archivo()
        finally:
            reader.close()

    def _probar_access(self):
        """Inicia la comprobación de Access en una tarea de fondo."""
        if not self._sesion_valida():
            return
            
        try:
            requerir_permiso(self.perfil_usuario, "validar_access")
        except AccesoDenegado as e:
            messagebox.showerror('Acceso Restringido', str(e))
            self.log(f'[BLOQUEO SEGURIDAD] {e}')
            return
            
        path = self.var_access_path.get().strip()
        if self.migracion_en_curso:
            messagebox.showwarning('Migración en curso', 'Espera a que termine el lote activo.')
            return
        if not path:
            messagebox.showwarning('Falta el archivo', 'Selecciona primero el archivo del catálogo.')
            return
        if self._validando_access:
            return
        try:
            coleccion = self._coleccion_validada()
        except ValueError as exc:
            messagebox.showwarning('Número de colección', str(exc))
            return
        self._validando_access = True
        self.btn_revisar_access.configure(state='disabled')
        self._establecer_estado_conexion(
            self.marco_estado_access, self.icono_estado_access,
            self.lbl_conteo_access, 'Revisando archivo…',
            'comprobando',
        )
        reproceso = self._lote_reprocesar_id
        try:
            threading.Thread(
                target=self._validar_access_en_segundo_plano,
                args=(path, reproceso, coleccion), daemon=True,
            ).start()
        except RuntimeError as exc:
            self._terminar_validacion_access(path, coleccion['id'], None, 0, None, str(exc))

    def _leer_origen_validado(self, path):
        """Verifica el respaldo y devuelve su firma y conteo de fichas."""
        firma = self._firma_access(path)
        errores = self._validar_archivo_access(path)
        if errores:
            raise ValueError('\n'.join(errores))
        lector = AccessReader(path)
        try:
            lector.validar_relaciones()
            total = lector.contar_fichas()
        finally:
            lector.close()
        if not firma or firma != self._firma_access(path):
            raise ValueError('El respaldo cambió durante la validación.')
        return firma, total

    def _origen_reproceso(self, identificador, firma, total):
        """Comprueba que el respaldo validado coincida con el del lote original."""
        origen = self._obtener_lote_visible(identificador, resumen=True)
        if (origen is None or os.path.normcase(os.path.abspath(origen.fuente)) != firma[0]
                or origen.total_recibidos != total):
            raise ValueError('El respaldo no coincide con el lote que se desea reprocesar.')
        return origen

    def _validar_access_en_segundo_plano(self, path, reproceso, coleccion):
        """Revisa el origen fuera del hilo de la interfaz."""
        try:
            firma, total = self._leer_origen_validado(path)
            if reproceso:
                lote = self._origen_reproceso(reproceso, firma, total)
            else:
                lote = self.historial_lotes.recibir(path, total, incremental=True, coleccion=coleccion)
            self._publicar_ui(self._terminar_validacion_access, path, coleccion['id'], firma, total, lote.id, None)
        except Exception as exc:
            self._publicar_ui(self._terminar_validacion_access, path, coleccion['id'], None, 0, None, str(exc))

    def _terminar_validacion_access(self, path, coleccion_id, firma, total, identificador, error):
        """Aplica el resultado si la fuente y la colección siguen seleccionadas."""
        self._validando_access = False
        self.btn_revisar_access.configure(
            state='normal' if self.var_access_path.get().strip() else 'disabled',
        )
        if (self.var_access_path.get().strip() != path
                or coleccion_id != self._opciones_coleccion.get(self.numero_coleccion.get())):
            self._actualizar_info_access()
            return
        if error:
            self._establecer_estado_conexion(
                self.marco_estado_access, self.icono_estado_access,
                self.lbl_conteo_access,
                'No se pudo validar. Revisa el archivo.',
                'error',
            )
            self.log('[ERROR] Archivo de origen: ' + error)
            messagebox.showerror('No se pudo revisar el archivo', mensaje_error(error, 'Comprueba que el archivo esté disponible y que sea una copia válida del catálogo. Si continúa el problema, pide ayuda al administrador.'))
            return
        self._validacion_access = firma
        self._total_access = total
        self._lote_actual_id = identificador
        self.panel_lotes.seleccionar_real(identificador)
        self._establecer_estado_conexion(
            self.marco_estado_access, self.icono_estado_access,
            self.lbl_conteo_access,
            f'Archivo válido · {total:,} fichas.',
            'correcto',
        )
        self.log(f'[OK] Archivo revisado. Se encontraron {total:,} fichas.')
        self._actualizar_panel()

    def _probar_mysql(self):
        """Comprueba el destino autorizado para la colección actual."""
        if (not self._requiere_permiso('validar_mysql') or self._validando_mysql
                or self.migracion_en_curso):
            return
        destino = self._destino_actual()
        if not self._administra_destino() and not destino:
            messagebox.showwarning('Falta completar la configuración', AVISO_DESTINO_PENDIENTE)
            return
        if not destino.get('host') or not destino.get('database') or not 1 <= destino['port'] <= 65535:
            self._establecer_estado_conexion(
                self.marco_estado_mysql, self.icono_estado_mysql,
                self.lbl_conteo_mysql,
                'Revisa servidor, puerto y base de datos.',
                'error',
            )
            messagebox.showerror('Destino no válido', 'Revisa los datos de conexión del catálogo de destino en la pestaña Conexión.')
            return
        config = self._conexion_mysql()
        try:
            config['coleccion_id'] = self._coleccion_validada()['id']
        except ValueError as exc:
            messagebox.showwarning('Número de colección', str(exc))
            return
        self._mysql_validado = self._configuracion_confirmada = False
        self._iniciar_validacion_mysql(config)

    def _iniciar_validacion_mysql(self, config, crear=False):
        """Lanza la comprobación del destino y actualiza el estado del formulario."""
        if not self._requiere_permiso('validar_mysql'):
            return
        if crear and not self._requiere_permiso('administrar_destino_mysql'):
            return
        if config != self._conexion_mysql(self._coleccion_validada()['id']):
            raise PermissionError('El destino no coincide con el autorizado.')
        self._validando_mysql = True
        self.btn_comprobar_mysql.configure(state='disabled')
        self._establecer_estado_conexion(
            self.marco_estado_mysql, self.icono_estado_mysql,
            self.lbl_conteo_mysql, 'Comprobando destino…',
            'comprobando',
        )
        self._actualizar_panel()
        try:
            threading.Thread(
                target=self._validar_mysql_en_segundo_plano,
                args=(config, crear), daemon=True,
            ).start()
        except RuntimeError as exc:
            self._terminar_validacion_mysql(config, None, str(exc), False)

    def _validar_mysql_en_segundo_plano(self, config, crear):
        """Consulta el destino fuera de Tkinter y controla la creación autorizada."""
        writer = MySQLWriter(config)
        try:
            requerir_permiso(self.perfil_usuario, 'validar_mysql')
            if not self._administra_destino() and config != self._conexion_mysql(
                    (self._coleccion_sesion() or {}).get('id')):
                raise PermissionError('El destino no coincide con el autorizado.')
            if crear:
                requerir_permiso(self.perfil_usuario, 'administrar_destino_mysql')
                writer.ensure_database()
            writer.connect()
            writer.crear_tablas()
            stats = writer.obtener_estadisticas()
            self._publicar_ui(self._terminar_validacion_mysql, config, stats, None, False)
        except Exception as exc:
            falta_base = not crear and bool(exc.args) and exc.args[0] == 1049
            mensaje = self._error_mysql_sin_secreto(exc, config['password'])
            self._publicar_ui(self._terminar_validacion_mysql, config, None, mensaje, falta_base)
        finally:
            writer.close()

    def _terminar_validacion_mysql(self, config, stats, mensaje, falta_base):
        """Presenta el resultado de la conexión y las estadísticas del catálogo."""
        self._validando_mysql = False
        self.btn_comprobar_mysql.configure(state='normal')
        destino = self._destino_actual()
        if (not destino or config != self._conexion_mysql(self._opciones_coleccion.get(self.numero_coleccion.get()))):
            self._establecer_estado_conexion(
                self.marco_estado_mysql, self.icono_estado_mysql,
                self.lbl_conteo_mysql,
                'Los datos cambiaron. Vuelve a comprobar.',
                'pendiente',
            )
            return
        if falta_base and self._administra_destino() and messagebox.askyesno(
            'No se encontró el catálogo de destino', '¿Quieres crearlo ahora?',
        ):
            self._iniciar_validacion_mysql(config, crear=True)
            return
        if mensaje or falta_base:
            self._mysql_validado = False
            aviso = ('No se pudo conectar. Revisa los datos de acceso.' if self._administra_destino()
                     else 'No se pudo conectar. Pide a Administración que revise el destino.')
            self._establecer_estado_conexion(
                self.marco_estado_mysql, self.icono_estado_mysql,
                self.lbl_conteo_mysql, aviso,
                'error',
            )
            self.log('[ERROR] No se pudo comprobar el destino: ' + (mensaje or aviso))
            if not self._administra_destino():
                messagebox.showerror('No se pudo conectar', aviso)
            elif not falta_base:
                messagebox.showerror('No se pudo conectar', mensaje_error(mensaje, 'Comprueba los datos de acceso y que el equipo de destino esté disponible.'))
        else:
            self._mysql_validado = True
            self._establecer_estado_conexion(
                self.marco_estado_mysql, self.icono_estado_mysql,
                self.lbl_conteo_mysql,
                f'Conexión comprobada · {stats["total_registros"]:,} registros.',
                'correcto',
            )
            self.log('[OK] Conexión comprobada.')
        self._actualizar_panel()

    @staticmethod
    def _validar_cantidad_fichas(valor, total):
        """El cero selecciona todo el archivo. Nunca recorta una cantidad excesiva."""
        texto = str(valor).strip()
        try:
            if not texto.isdecimal():
                raise ValueError
            cantidad = int(texto)
        except ValueError:
            raise AvisoUsuario('Escribe un número entero mayor o igual a 0. Usa 0 para migrar todas las fichas.') from None
        if total == 0:
            raise AvisoUsuario('El archivo no contiene fichas para migrar.')
        if total is not None and cantidad > total:
            if total == 1:
                raise AvisoUsuario('El archivo contiene una sola ficha. Escribe 1 o 0 para migrarla.')
            raise AvisoUsuario(
                f'El archivo contiene {total:,} fichas. Escribe una cantidad entre 1 y {total:,} '
                'o escribe 0 para migrarlas todas.'
            )
        return cantidad

    def _iniciar_migracion(self):
        """Verifica los requisitos y prepara los datos de entrada del lote."""
        if not self._sesion_valida():
            return
            
        try:
            requerir_permiso(self.perfil_usuario, "iniciar_conversion")
        except AccesoDenegado as e:
            messagebox.showerror('Acceso Restringido', str(e))
            self.log(f'[BLOQUEO SEGURIDAD] {e}')
            return
            
        if self.migracion_en_curso:
            messagebox.showwarning('Atención', 'Ya hay una migración en curso. Espera a que termine antes de iniciar otra.')
            return
        if self.historial_lotes.solo_lectura:
            messagebox.showerror('Historial no disponible', 'Resuelve el problema del historial antes de iniciar otra migración.')
            return

        path_access = self.var_access_path.get().strip()
        if not path_access or not os.path.exists(path_access):
            messagebox.showerror('Archivo no válido', 'Selecciona un archivo válido del catálogo.')
            return

        if self._validando_access or self._validando_mysql:
            messagebox.showinfo('Validación en curso', 'Espera a que termine la validación de la conexión.')
            return
        firma_access = self._firma_access(path_access)
        if not firma_access or self._validacion_access != firma_access:
            messagebox.showwarning(
                'Revisa el archivo',
                'Valida el archivo seleccionado en la sección Conexión antes de iniciar.',
            )
            self._navegar(self.frame_conexion)
            return
        if not self._mysql_validado:
            messagebox.showwarning(
                'Comprueba la conexión',
                'Comprueba la conexión al catálogo en la sección Conexión antes de iniciar.',
            )
            self._navegar(self.frame_conexion)
            return
        destino = self._destino_actual()
        if not destino.get('host') or not destino.get('database') or not 1 <= destino['port'] <= 65535:
            messagebox.showerror('Destino no válido', 'Revisa los datos del destino en Conexión.'
                                 if self._administra_destino() else 'Pide a Administración que revise la conexión.')
            return
        try:
            limite = self._validar_cantidad_fichas(self.var_limite.get(), self._total_access)
        except AvisoUsuario as exc:
            messagebox.showerror('Cantidad no válida', str(exc))
            return
        try:
            coleccion = self._coleccion_validada()
        except ValueError as exc:
            messagebox.showwarning('Número de colección', str(exc))
            self._navegar(self.frame_conexion)
            return
        config_mysql = self._conexion_mysql(coleccion['id'])
        saltar = self.var_saltar_existentes.get()

        try:
            branch_mapping = self._parsear_json_texto(
                self.txt_mapeo.get('1.0', tk.END), {})
            status_mapping = self._parsear_json_texto(
                self.txt_status.get('1.0', tk.END),
                MarcConverter.mapping_defaults(),
            )
            self._validar_mapeo_runtime(branch_mapping, 'sucursales')
            self._validar_mapeo_runtime(status_mapping, 'estados')
            self._configuracion_confirmada = True
            self.framework_migracion = self._framework_actual()
            conversor = MarcConverter(
                edicion_dewey=self.ediciones_dewey[self.edicion_dewey.get()],
                item_type_bib=self.entry_item_type_bib.get(),
                item_type_item=self.entry_item_type_item.get(),
                homebranch=self.entry_homebranch.get(),
                holdingbranch=self.entry_holdingbranch.get(),
            )
            huella_mapeo = conversor.mapping_fingerprint(branch_mapping, status_mapping)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Revisa las equivalencias', mensaje_error(exc, 'Revisa las equivalencias de bibliotecas y estados. Cada valor debe tener una opción de destino.'))
            return
        alcance = (
            'todas las fichas del respaldo'
            if limite == 0 else f'hasta {limite:,} fichas'
        )
        existentes = (
            'Se omitirán las fichas que ya estén guardadas.'
            if saltar else (
                'Se actualizará el MARC y se agregarán ejemplares faltantes sin eliminar los anteriores. '
                'Las fichas con correcciones aprobadas quedarán protegidas.'
            )
        )
        if not messagebox.askyesno(
            'Confirma la migración',
            f'Colección {coleccion["numero"]}. Se procesarán {alcance}. {existentes}\n'
            'Puedes cancelar para cambiar la cantidad antes de iniciar. ¿Continuar?',
        ):
            return
        self.marc_converter = conversor
        self.migracion_en_curso = self._preparando_lote = True
        self._lote_actual_id = None
        self._lote_resultado_id = None
        self._limpiar_estado_migracion()
        self.btn_ejecutar.pack_forget()
        self.lbl_estado.config(text='Revisando el archivo…')
        self._actualizar_panel()
        self._navegar(self.frame_migracion)

        try:
            hilo = threading.Thread(
                target=self._preparar_y_ejecutar,
                args=(path_access, config_mysql, limite, saltar, branch_mapping, status_mapping,
                      self._lote_reprocesar_id, self._usuario_actual(), destino, huella_mapeo, coleccion),
                daemon=True,
            )
            hilo.start()
        except RuntimeError as exc:
            self._fallo_preparacion(str(exc))

    def _preparar_y_ejecutar(self, path, config, limite, saltar, sucursales, estados,
                            reproceso, usuario, destino, huella, coleccion):
        """Revalida los datos de la sesión y arranca la ejecución del lote."""
        try:
            requerir_permiso(self.perfil_usuario, 'iniciar_conversion')
            vigente = self.auth_service.coleccion_conexion(self.session_token, numero=coleccion['numero'])
            if vigente != coleccion or config.get('coleccion_id') != vigente['id']:
                raise AvisoUsuario('La colección cambió. Vuelve a comprobar la conexión.')
            if not self._administra_destino() and (
                    config != self._conexion_mysql(vigente['id']) or destino != self._destino_actual()):
                raise PermissionError('El destino no coincide con el autorizado.')
            firma, total = self._leer_origen_validado(path)
            if self._detencion_solicitada.is_set():
                self._publicar_ui(self._fallo_preparacion, None)
                return
            # Repetir la comprobación con el conteo actual antes de crear el lote.
            try:
                limite = self._validar_cantidad_fichas(limite, total)
            except AvisoUsuario as exc:
                self._publicar_ui(self._fallo_preparacion, exc)
                return
            huella_fuente = huella_respaldo(path)
            if self._firma_access(path) != firma:
                raise ValueError('El archivo cambió mientras se verificaba su contenido.')
            if reproceso:
                origen = self._origen_reproceso(reproceso, firma, total)
                if origen.huella_respaldo and origen.huella_respaldo != huella_fuente:
                    raise ValueError('El contenido del respaldo cambió. Usa la copia original o crea otro lote.')
                if origen.destino != destino:
                    raise ValueError('El destino debe coincidir con el usado en el lote original.')
                lote = self.historial_lotes.recibir_reprocesamiento(reproceso, total, incremental=True, coleccion=coleccion)
                limite = lote.total_objetivo
                saltar = True
            else:
                lote = self.historial_lotes.recibir(path, total, incremental=True, coleccion=coleccion)
            objetivo = limite or total
            self.historial_lotes.actualizar(
                lote.id, estado='en_proceso', etapa='conexion', total_objetivo=objetivo,
                destino=destino, usuario=usuario, iniciado_en=ahora(), omitir_existentes=saltar,
                version_mapeo=self.marc_converter.mapping_version, huella_mapeo=huella,
                huella_respaldo=huella_fuente,
                evento='Archivo revisado. Conectando con el lugar de destino.',
            )
        except Exception as exc:
            self._publicar_ui(self._fallo_preparacion, self._error_mysql_sin_secreto(exc, config.get('password')))
            return
        self._publicar_ui(self._lote_preparado, lote.id, firma)
        self._ejecutar_migracion(path, config, objetivo, saltar, sucursales, estados, lote.id, firma=firma)

    def _lote_preparado(self, identificador, firma):
        """Publica el identificador del lote que acaba de prepararse."""
        self._preparando_lote = False
        self._validacion_access = firma
        self._lote_reprocesar_id = None
        self._lote_actual_id = identificador
        self.panel_lotes.seleccionar_real(identificador)
        self._mostrar_avance_lote(identificador)

    def _fallo_preparacion(self, mensaje):
        """Devuelve la pantalla a un estado recuperable tras un error inicial."""
        self._finalizar_migracion()
        if mensaje:
            self.lbl_estado.config(text='No se pudo preparar la migración.')
            self.log('[ERROR] Preparación: ' + str(mensaje))
            messagebox.showerror('No se pudo preparar el lote', mensaje_error(mensaje, 'No se pudo iniciar la migración. Revisa el respaldo y la conexión antes de volver a intentarlo.'))
        else:
            self.lbl_estado.config(text='Preparación detenida.')

    def _ejecutar_migracion(self, path_access, config_mysql, limite, saltar,
                            branch_mapping, status_mapping, lote_id, *, firma=None):
        """Lee fichas en bloques, convierte cada ficha y registra su resultado."""
        reader = writer = bloques = None
        cont_ok = cont_err = cont_omitidos = cont_ejemplares = bloqueos_marc = 0
        filas_nuevas = []
        incidencias = deque(maxlen=100)
        prioritarias = deque(maxlen=100)
        con_advertencias = 0
        ultimo_avance = monotonic()

        def guardar_avance(**extra):
            """Persiste resultados acumulados y publica el avance en la interfaz."""
            self.historial_lotes.actualizar(
                lote_id, filas=filas_nuevas, correctos=cont_ok, errores=cont_err,
                omitidos=cont_omitidos, ejemplares=cont_ejemplares,
                bloqueos_marc=bloqueos_marc,
                incidencias=(list(prioritarias) + list(reversed(incidencias)))[:100], **extra,
            )
            filas_nuevas.clear()
            self._publicar_ui(self._mostrar_avance_lote, lote_id)

        def comprobar_detencion():
            """Interrumpe la ejecución entre fichas cuando se solicita la detención."""
            if self._detencion_solicitada.is_set():
                raise _DetencionSolicitada()

        try:
            comprobar_detencion()
            reader = AccessReader(path_access)
            writer = MySQLWriter(config_mysql)
            writer.connect()
            comprobar_detencion()
            writer.crear_tablas()
            comprobar_detencion()
            guardar_avance(etapa='lectura', evento='Destino conectado. Leyendo fichas del respaldo.')
            lote = self.historial_lotes.obtener(lote_id, resumen=True)
            if ((firma and self._firma_access(path_access) != firma)
                    or (firma is None and reader.contar_fichas() != lote.total_recibidos)):
                raise ValueError('El respaldo cambió después de validarlo. Vuelve a validarlo.')
            comprobar_detencion()
            codigos_repetidos = reader.codigos_adquisicion_repetidos()
            comprobar_detencion()
            bloques = iter(reader.iterar_bloques(limite or None))
            posicion = 0
            for fichas in bloques:
                comprobar_detencion()
                ids = []
                for ficha in fichas:
                    try:
                        ids.append(int(ficha['Ficha_No']))
                    except (KeyError, TypeError, ValueError):
                        continue
                ejemplares_por_ficha = reader.leer_ejemplares_por_ficha(ids)
                comprobar_detencion()
                if not posicion:
                    guardar_avance(etapa='conversion', evento='Convirtiendo y guardando fichas con sus ejemplares.')

                for ficha in fichas:
                    comprobar_detencion()
                    posicion += 1
                    id_ficha = None
                    referencia = f'Fila {posicion}'
                    estado_ficha = 'Rechazada'
                    motivos = []
                    try:
                        id_ficha = int(ficha['Ficha_No'])
                        if not 0 <= id_ficha <= 4294967295:
                            id_ficha = None
                            raise ValueError('El número de ficha está fuera del rango permitido.')
                        referencia = f'Ficha {id_ficha}'
                        ejemplares = ejemplares_por_ficha.get(id_ficha, [])
                        existe = writer.registrar_existe(id_ficha)
                        if existe and saltar and not lote.lote_origen:
                            estado_ficha = 'Omitida'
                            motivos.append('La ficha ya existe en el destino.')
                            cont_omitidos += 1
                        else:
                            for ejemplar in ejemplares:
                                numero = ejemplar.get('NumAdqui')
                                codigo = str(numero).strip() if numero is not None else ''
                                if codigo.casefold() in codigos_repetidos:
                                    raise ValueError(f'El código de barras está repetido en el archivo: {codigo}.')

                            with writer.transaccion_ficha():
                                cambio_marc = False
                                if existe and saltar:
                                    calidad = []
                                    if ejemplares:
                                        origen = self.marc_converter.ficha_a_record(
                                            ficha, ejemplares, branch_mapping=branch_mapping,
                                            status_mapping=status_mapping)
                                        if len(origen.get_fields('952')) != len(ejemplares):
                                            raise ValueError('La conversión no conserva todos los ejemplares en 952.')
                                        cambio_marc, calidad = writer.completar_campos_952(
                                            id_ficha, origen, self.marc_converter,
                                            getattr(self, 'framework_migracion', {}))
                                    agregados, sucursales = writer.insertar_ejemplares_faltantes(
                                        id_ficha, ejemplares, branch_mapping,
                                        signatura=ficha.get('Clasificacion'), verificar_origen=True,
                                    )
                                    avisos = [
                                        ('Biblioteca', f'No se encontró una sucursal de destino para la biblioteca {codigo!r}.', False)
                                        for codigo in sorted(set(sucursales))
                                    ]
                                    avisos.extend((i.campo, i.texto(), i.gravedad == ERROR_MARC)
                                                  for i in calidad)
                                else:
                                    agregados, avisos = self._convertir_y_guardar_ficha(
                                        writer, ficha, id_ficha, ejemplares,
                                        branch_mapping, status_mapping,
                                        actualizar_existente=existe,
                                    )
                            cont_ejemplares += agregados
                            bloqueada = any(bloquea for _, _, bloquea in avisos)
                            for campo, mensaje, bloquea in avisos:
                                motivos.append(f'{campo}: {mensaje}')
                                muestra = prioritarias if bloquea else incidencias
                                muestra.append({
                                    'referencia': referencia + ' · ' + campo, 'mensaje': mensaje,
                                })
                            if existe and saltar and not cambio_marc:
                                cont_omitidos += 1
                                estado_ficha = 'Omitida'
                                motivos.append(f'Ficha existente. Ejemplares agregados: {agregados}.')
                            else:
                                cont_ok += 1
                                bloqueos_marc += bloqueada
                                if avisos and not bloqueada:
                                    con_advertencias += 1
                                estado_ficha = 'Convertida'
                                if existe:
                                    motivos.append(
                                        'Ficha actualizada. Ejemplares faltantes '
                                        f'agregados: {agregados}.'
                                    )
                    except (OperationalError, InterfaceError, ProgrammingError):
                        # Una caída de MySQL puede dejar incierto el resultado de COMMIT.
                        # El operador debe verificar el destino antes de reintentar.
                        raise
                    except Exception as exc:
                        cont_err += 1
                        mensaje = self._error_mysql_sin_secreto(exc, config_mysql.get('password'))
                        motivos.append(mensaje)
                        prioritarias.append({'referencia': referencia, 'mensaje': mensaje})
                        self.log(f'[ERROR] Lote {lote_id}, {referencia}: {mensaje}')
                        try:
                            writer.insertar_log('ERROR', mensaje, id_ficha=id_ficha)
                        except Exception:
                            pass
                    filas_nuevas.append({
                        'id': id_ficha, 'referencia': referencia, 'titulo': str(ficha.get('Titulo') or ''),
                        'estado': estado_ficha, 'motivos': motivos,
                    })
                    # Guarda por tamaño o tiempo para mantener el avance visible en lotes lentos.
                    if len(filas_nuevas) >= 250 or monotonic() - ultimo_avance >= 0.7:
                        guardar_avance()
                        ultimo_avance = monotonic()

            if posicion != lote.total_objetivo:
                raise ValueError('El número de fichas leídas no coincide con el alcance del lote.')
            if firma and self._firma_access(path_access) != firma:
                raise ValueError('El respaldo cambió durante la ejecución. Revisa el lote antes de continuar.')
            tiene_incidencias = bool(prioritarias or incidencias)
            estado = 'con_incidencias' if tiene_incidencias else 'concluido'
            guardar_avance(
                estado=estado, etapa='revision' if tiene_incidencias else 'finalizado',
                evento=f'Ejecución terminada. Convertidas: {cont_ok}. Omitidas: {cont_omitidos}. '
                       f'Rechazadas: {cont_err}. Fichas guardadas con errores por corregir: {bloqueos_marc}.',
            )
            self.log(f'Lote {lote_id} finalizado. Convertidas: {cont_ok}, omitidas: {cont_omitidos}, '
                     f'rechazadas: {cont_err}, fichas con errores por corregir: {bloqueos_marc}.')
            self._publicar_ui(self._finalizar_migracion)
            titulo = 'Migración terminada: hay avisos para revisar' if tiene_incidencias else 'Migración terminada'
            if cont_err or bloqueos_marc:
                titulo = 'Lote con fichas por corregir'
            self._publicar_ui(messagebox.showwarning if cont_err or bloqueos_marc else messagebox.showinfo, titulo,
                f'Fichas guardadas: {cont_ok:,}\n'
                f'De las guardadas, necesitan correcciones: {bloqueos_marc:,}\n'
                f'De las guardadas, tienen avisos para revisar: {con_advertencias:,}\n'
                f'Fichas que ya estaban guardadas: {cont_omitidos:,}\n'
                f'Fichas que no se pudieron migrar: {cont_err:,}\nEjemplares: {cont_ejemplares:,}\n\n'
                'Pulsa «Verificar lote» para revisar los resultados o «Volver al inicio» para continuar.')
        except _DetencionSolicitada:
            try:
                lote = self.historial_lotes.obtener(lote_id, resumen=True)
                pendientes = lote.total_objetivo - cont_ok - cont_omitidos - cont_err
                guardar_avance(estado='detenido', evento=f'Detenido por el usuario. Pendientes: {pendientes}.')
                self._publicar_ui(self._finalizar_migracion)
                self._publicar_ui(messagebox.showinfo, 'Migración detenida',
                    f'Se conservó el avance. Pendientes: {pendientes}.')
            except (OSError, ValueError) as exc:
                self._publicar_ui(self._finalizar_migracion)
                self._publicar_ui(messagebox.showerror, 'No se pudo guardar la detención', mensaje_error(exc, 'No se pudo confirmar el último avance. Revisa el lote y el espacio disponible antes de volver a intentarlo.'))
        except Exception as exc:
            mensaje = self._error_mysql_sin_secreto(exc, config_mysql.get('password'))
            prioritarias.append({'referencia': 'Ejecución', 'mensaje': mensaje})
            try:
                guardar_avance(estado='con_incidencias', evento='Ejecución interrumpida. Revisa las incidencias.')
            except (OSError, ValueError, sqlite3.Error) as error_historial:
                self.log('[ERROR] No se pudo guardar el último avance del lote: ' + str(error_historial))
            self.log(f'[ERROR FATAL] Lote {lote_id}: {mensaje}')
            self._publicar_ui(self._finalizar_migracion)
            self._publicar_ui(messagebox.showerror, 'Error en migración', mensaje_error(mensaje, 'La migración se interrumpió. Pulsa «Verificar lote» para revisar el avance y las fichas pendientes antes de volver a intentarlo.'))
        finally:
            for recurso in (bloques, reader, writer):
                if recurso is not None:
                    try:
                        recurso.close()
                    except Exception:
                        pass

    def _convertir_y_guardar_ficha(self, writer, ficha, id_ficha, ejemplares,
                                  branch_mapping, status_mapping,
                                  actualizar_existente=False):
        """Convierte y guarda la ficha dentro de la transacción abierta por el llamador."""
        incidencias = []
        record = self.marc_converter.ficha_a_record(
            ficha, ejemplares, branch_mapping=branch_mapping, status_mapping=status_mapping,
            incidencias=incidencias,
        )
        perfil = getattr(self, 'framework_migracion', {})
        try:
            xml = self.marc_converter.record_a_marcxml(record)
            iso = self.marc_converter.record_a_iso2709(record)
        except (ValueError, UnicodeError, OverflowError) as exc:
            if actualizar_existente:
                raise ValueError(
                    'No se actualizó la ficha existente porque los datos nuevos '
                    f'no se pudieron convertir: {exc}'
                ) from exc
            # El original de Access sigue intacto. Se pueden editar incluso campos
            # cuyo tamaño o texto impide representar la ficha en ISO2709 o XML.
            id_registro = writer.insertar_borrador(id_ficha, record.as_json())
            calidad = validar_ficha(record, perfil)
            calidad.append(Incidencia(ERROR_MARC, 'Preparación de la ficha', f'Borrador disponible para corregir: {exc}'))
        else:
            _, calidad = inspeccionar_copias(xml, iso, perfil)
            if actualizar_existente:
                id_registro = writer.actualizar_registro_marc(
                    id_ficha, str(id_ficha), xml, iso,
                )
            else:
                id_registro = writer.insertar_registro_marc(
                    id_ficha, str(id_ficha), xml, iso,
                )
        avisos = [(item['referencia'], item['mensaje'], False) for item in incidencias]
        explicadas = {item['codigo'] for item in incidencias if item.get('codigo')}
        for i in calidad:
            bloquea = i.gravedad == ERROR_MARC
            if bloquea or i.codigo not in explicadas:
                campo = i.campo + ('$' + i.subcampo if i.subcampo else '')
                avisos.append((campo, i.texto(), bloquea))
        if actualizar_existente:
            agregados, sucursales = writer.insertar_ejemplares_faltantes(
                id_ficha, ejemplares, branch_mapping,
                signatura=ficha.get('Clasificacion'), verificar_origen=True,
            )
            avisos.extend(
                (
                    'Biblioteca',
                    f'No se encontró una sucursal de destino para la biblioteca {codigo!r}.',
                    False,
                )
                for codigo in sorted(set(sucursales))
            )
            return agregados, avisos
        for ejemplar in ejemplares:
            biblioteca = ejemplar.get('Biblioteca')
            codigo = str(biblioteca).strip() if biblioteca is not None else ''
            sucursal = branch_mapping.get(codigo) if codigo else None
            if not sucursal and not any(campo in ('952$a', '952$b') for campo, _, _ in avisos):
                mensaje = (f'No se encontró una sucursal de destino para la biblioteca {codigo!r}.'
                           if codigo else 'La ficha no indica una biblioteca.')
                avisos.append(('Biblioteca', mensaje, False))
            writer.insertar_ejemplar(
                id_registro, id_ficha, ejemplar, sucursal, signatura=ficha.get('Clasificacion'),
            )
        return len(ejemplares), avisos

    def _mostrar_avance_lote(self, identificador):
        """Actualiza los indicadores desde el resumen persistido del lote."""
        lote = self.historial_lotes.obtener(identificador, resumen=True)
        if lote is None:
            return
        animar_valor(self.progress, lote.progreso)
        estado = {'con_incidencias': 'Con incidencias', 'concluido': 'Concluido', 'detenido': 'Detenido'}.get(
            lote.estado, ETAPAS[lote.etapa],
        )
        if lote.estado == 'en_proceso' and self._detencion_solicitada.is_set():
            estado = 'Deteniendo tras el paso actual…'
        self.lbl_estado.config(text=f'{lote.id}: {lote.procesados}/{lote.total_objetivo} · {estado}')
        self.lbl_porcentaje.configure(text=f'{lote.progreso:g} %')
        self._actualizar_estadisticas_migracion(
            lote.correctos, lote.omitidos, lote.errores,
            lote.bloqueos_marc, lote.ejemplares,
        )
        self._actualizar_panel()

    def _finalizar_migracion(self):
        """Presenta el resultado del lote y devuelve el control a la interfaz."""
        self.migracion_en_curso = self._preparando_lote = False
        self._lote_resultado_id = self._lote_actual_id
        self._actualizar_panel()
        lote = self.historial_lotes.obtener(self._lote_resultado_id, resumen=True)
        if lote is None:
            self.acciones_fin_migracion.grid_remove()
            self.btn_verificar_lote.pack_forget()
            self.btn_volver_inicio.pack_forget()
            self.btn_otra_migracion.pack_forget()
            return
        self.progress['value'] = lote.progreso
        self.lbl_porcentaje.configure(text=f'{lote.progreso:g} %')
        self.lbl_estado.configure(
            text=f'{lote.id} · {ESTADOS.get(lote.estado, "Finalizada")}',
        )
        self._actualizar_estadisticas_migracion(
            lote.correctos, lote.omitidos, lote.errores,
            lote.bloqueos_marc, lote.ejemplares,
        )
        if lote.estado == 'concluido':
            mensaje = 'Migración completada. Verifica el lote o inicia otra.'
        elif lote.estado == 'detenido':
            mensaje = 'Migración detenida. Verifica el avance guardado.'
        else:
            mensaje = 'Quedaron pendientes. Verifica el lote.'
        self.lbl_resultado_migracion.configure(text=mensaje)
        self.acciones_fin_migracion.grid()
        self.btn_ejecutar.pack_forget()
        self.btn_detener.pack_forget()
        self.btn_verificar_lote.pack(side='left', padx=(0, ESPACIO_S))
        self.btn_volver_inicio.pack(side='left', padx=(0, ESPACIO_S))
        if (not self.historial_lotes.solo_lectura
                and tiene_permiso(self.perfil_usuario, 'iniciar_nueva_migracion')):
            self.btn_otra_migracion.pack(side='right')
        else:
            self.btn_otra_migracion.pack_forget()

    def _verificar_lote_finalizado(self):
        """Abre la comprobación de resultados del lote terminado."""
        if not self._sesion_valida() or self.migracion_en_curso or not self._lote_resultado_id:
            return
        self.panel_lotes.seleccionar_real(self._lote_resultado_id)
        self.panel_lotes._mostrar_detalle('resumen')
        self._navegar(self.panel_lotes)

    def _volver_inicio_migracion(self):
        if not self._sesion_valida() or self.migracion_en_curso:
            return
        self.panel_lotes._mostrar_pagina_historial('lista')
        self.panel_lotes._mostrar_vista('resumen')
        self._navegar(self.panel_lotes)

    def _exportar_marcxml(self, lote_id=None):
        """Valida el acceso al lote y coordina la exportación en una tarea de fondo."""
        if not self._sesion_valida():
            return
            
        try:
            requerir_permiso(self.perfil_usuario, "aprobar_exportacion")
        except AccesoDenegado as e:
            messagebox.showerror('Acceso Restringido', str(e))
            self.log(f'[BLOQUEO SEGURIDAD] {e}')
            return
            
        lote = self._obtener_lote_visible(lote_id or self._lote_actual_id, resumen=True)
        if getattr(self, '_exportando', False):
            messagebox.showinfo('Exportación en curso', 'Espera a que termine la exportación actual.')
            return
        if not self._politica_lote(lote)['exportar']:
            messagebox.showwarning(
                'Descarga no disponible',
                'El lote debe estar terminado y revisado. Comprueba también que esté seleccionado el catálogo donde se guardaron las fichas.',
            )
            return
        path = filedialog.asksaveasfilename(
            title='Exportar fichas validadas del lote', initialfile=lote.id, defaultextension='.xml',
            filetypes=[('Registros completos (XML)', '*.xml'), ('Archivo de registros (MRC)', '*.mrc'),
                       ('Archivo parcial con lista de fichas excluidas (ZIP)', '*.zip')],
        )
        if not path:
            return
        try:
            perfil = self._framework_actual()
            writer = self._writer_revision(lote)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Exportación no disponible', mensaje_error(exc, 'No se pudo preparar la exportación. Revisa la conexión y las reglas del catálogo antes de volver a intentarlo.'))
            return
        self._exportando = True
        self.log(f'Validando fichas de {lote.id} para exportación…')

        def reintentar():
            # Los diálogos y el acceso a StringVar pertenecen al hilo de Tk.
            if not self._sesion_valida() or not self._politica_lote(
                    self.historial_lotes.obtener(lote.id, resumen=True))['exportar']:
                self._fin_exportacion(False, 'Revisa la sesión y el destino del lote.')
                return
            clave = self._pedir_clave_destino(writer)
            if clave is None:
                self._exportando = False
                self._actualizar_panel()
                return
            writer.config['password'] = clave
            self.entry_pass.set(clave)
            iniciar()

        def trabajar():
            try:
                completo, resultados = self.historial_lotes.preparar_exportacion(lote.id)
                if (completo.destino != lote.destino or completo.revision_confirmada_en != lote.revision_confirmada_en
                        or completo.revision_confirmada_por != lote.revision_confirmada_por):
                    raise ValueError('La revisión del lote cambió. Comprueba la ficha antes de exportar.')
                try:
                    writer.connect()
                except OperationalError as exc:
                    if exc.args[:1] != (1045,) or not self._administra_destino():
                        raise
                    self._publicar_ui(reintentar)
                    return
                total, avisos, excluidas = exportar_lote(path, completo, writer, perfil, resultados=resultados)
                mensaje = (f'{total:,} fichas exportadas · {avisos:,} con advertencias · '
                           f'{excluidas:,} con errores excluidas · {completo.omitidos:,} ya existentes.')
                try:
                    self.historial_lotes.actualizar(lote.id, evento=mensaje)
                except (OSError, ValueError) as exc:
                    self.log(f'[ERROR] No se pudo actualizar el historial de exportación: {exc}')
                    mensaje += '\nEl archivo se guardó, pero no se pudo actualizar el historial. Comprueba el archivo antes de repetir la exportación.'
                self._publicar_ui(self._fin_exportacion, True, mensaje + '\n' + path)
            except Exception as exc:
                self._publicar_ui(self._fin_exportacion, False,
                                  self._error_mysql_sin_secreto(exc, writer.config.get('password')))
            finally:
                writer.close()
        def iniciar():
            try:
                threading.Thread(target=trabajar, daemon=True).start()
            except RuntimeError as exc:
                self._fin_exportacion(False, str(exc))

        iniciar()

    def _fin_exportacion(self, exito, mensaje):
        """Restaura los controles y muestra el resultado de la exportación."""
        self._exportando = False
        self._actualizar_panel()
        if exito:
            messagebox.showinfo('Exportación terminada', mensaje)
        else:
            messagebox.showerror('Exportación no completada', mensaje_error(mensaje, 'No se pudo terminar la exportación. Revisa las fichas pendientes, la conexión y la carpeta de destino antes de volver a intentarlo.'))

    def _pedir_clave_destino(self, writer):
        """Solicita una credencial de destino solo al perfil autorizado."""
        if not self._requiere_permiso('administrar_destino_mysql'):
            return None
        return simpledialog.askstring(
            'Acceso al destino',
            f'No se pudo acceder con el usuario {writer.config["user"]}. '
            f'Escribe la contraseña para {writer.config["database"]}.',
            show='*', parent=self.root,
        )

    def _conectar_para_revision(self, writer):
        """Abre el catálogo de revisión y atiende los fallos de autenticación."""
        clave = None
        while True:
            try:
                writer.connect()
                if clave is not None:
                    self.entry_pass.set(clave)
                return True
            except OperationalError as exc:
                if exc.args[:1] != (1045,) or not self._administra_destino():
                    raise
                clave = self._pedir_clave_destino(writer)
                if clave is None:
                    return False
                writer.config['password'] = clave

    def _abrir_revision(self, writer):
        """Configura el acceso y las reglas de validación para revisar."""
        if not self._conectar_para_revision(writer):
            raise ValueError('Se canceló el acceso al destino.')

    def _obtener_registros_revision(self, lote_id, inicio, cantidad):
        """Recupera una página de fichas junto con sus motivos de migración."""
        if not self._sesion_valida():
            raise PermissionError('La sesión ya no es válida. Inicia sesión nuevamente.')
        try:
            requerir_permiso(self.perfil_usuario, 'revision_muestra')
        except AccesoDenegado as exc:
            raise PermissionError(str(exc)) from exc

        lote = self._obtener_lote_visible(lote_id, resumen=True)
        if lote is None:
            raise ValueError('No se encontró el lote seleccionado.')
        if not self._politica_lote(lote)['revision']:
            raise ValueError(
                'Para revisar estas fichas, el destino debe ser el mismo donde se guardaron.'
            )
        if (type(inicio) is not int or type(cantidad) is not int
                or inicio < 0 or cantidad < 1 or cantidad > 100):
            raise ValueError('El rango de registros solicitado no es válido.')

        config = self._conexion_mysql(lote.coleccion_id)
        if self._administra_destino():
            config.update(lote.destino)
        elif lote.destino != self._destino_actual():
            raise PermissionError('El lote pertenece a un destino diferente del autorizado.')
        writer = MySQLWriter(config)
        try:
            if not self._conectar_para_revision(writer):
                return None
            pagina = self.historial_lotes.pagina_convertidas(lote.id, inicio, cantidad)
            motivos = {f['id']: f['motivos'] for f in pagina}
            registros = writer.obtener_registros_revision(list(motivos))
            for registro in registros:
                registro['motivos_migracion'] = motivos[registro['id_ficha_acceso']]
            if inicio == 0:
                self.historial_lotes.actualizar(lote.id, evento='Se consultó la revisión de fichas del lote.')
            if self._administra_destino() and self._destino_actual().get('database') != lote.destino['database']:
                self.entry_db.set(lote.destino['database'])
            return registros
        except Exception as exc:
            raise RuntimeError(self._error_mysql_sin_secreto(exc, config['password'])) from exc
        finally:
            writer.close()

    def _usuario_actual(self):
        if self.auth_service is None:
            return 'sesion-local'
        return self.auth_service.get_username(self.session_token)

    def _writer_revision(self, lote):
        """Prepara el acceso al destino del lote y carga el framework."""
        writer = MySQLWriter(self._conexion_mysql(getattr(lote, 'coleccion_id', None)))
        writer.framework = self._framework_actual()
        return writer

    def _validar_lote_revision(self, lote_id, permiso, *, resumen=True):
        """Comprueba permiso, visibilidad y destino para una función de revisión."""
        if not self._sesion_valida():
            raise PermissionError('La sesión ya no es válida. Inicia sesión nuevamente.')
        try:
            requerir_permiso(self.perfil_usuario, permiso)
        except AccesoDenegado as exc:
            raise PermissionError(str(exc)) from exc
        lote = self._obtener_lote_visible(lote_id, resumen=resumen)
        if lote is None:
            raise ValueError('No se encontró el lote solicitado.')
        if not lote.destino or lote.destino != self._destino_actual():
            raise ValueError(
                'El destino debe coincidir con el usado en el lote.'
            )
        return lote

    def _confirmar_revision_lote(self, lote_id):
        """Guarda la evidencia de revisión y genera la constancia cuando corresponde."""
        lote = self._validar_lote_revision(lote_id, 'revision_muestra', resumen=False)
        if (lote.estado not in ('concluido', 'con_incidencias')
                or lote.pendientes or not lote.correctos):
            raise ValueError('Solo puedes confirmar la revisión de un lote terminado.')
        usuario = self._usuario_actual()
        if not usuario:
            raise PermissionError('No se pudo identificar a la persona que confirma la revisión.')
        writer = self._writer_revision(lote)
        fichas = {}
        try:
            writer.connect()
            comprobar_propuestas_resueltas(writer.iniciar_confirmacion(lote_id))
            for inicio in range(0, lote.correctos, 100):
                ids = lote.fichas_correctas[inicio:inicio + 100]
                registros = writer.obtener_registros_revision(ids)
                for registro in registros:
                    issues = incidencias_revision(registro, writer.framework)
                    fichas[str(registro['id_ficha_acceso'])] = {
                        'estado': estado_ficha(issues), 'incidencias': [i.texto() for i in issues],
                    }
            if len(fichas) != lote.correctos:
                raise AvisoUsuario('Faltan fichas en el destino. Comprueba el catálogo antes de confirmar.')
            correcciones, notas = writer.auditoria_revision(lote_id)
            revision = {'fichas': fichas, 'correcciones': correcciones, 'observaciones': notas}
            for fila in (*correcciones, *notas):
                for campo in ('fecha', 'fecha_creacion', 'fecha_decision'):
                    if fila.get(campo):
                        fila[campo] = str(fila[campo])
            archivo, evidencia = self.historial_lotes.obtener_informe(lote.id) if lote.revision_confirmada_en else (None, None)
            if evidencia != revision:
                archivo, evidencia = self.historial_lotes.confirmar_revision(lote.id, usuario, revision)
            if not self.historial_lotes.constancia_disponible(archivo):
                try:
                    pdf = BytesIO()
                    generar_pdf(pdf, archivo, evidencia)
                    self.historial_lotes.archivar_constancia(archivo, pdf.getvalue())
                except Exception as exc:
                    raise AvisoUsuario('La revisión quedó confirmada, pero la constancia no está disponible. '
                                       'Pulsa “Confirmar revisión” para reintentar su generación.') from exc
        finally:
            writer.close()

    @staticmethod
    def _error_mysql_sin_secreto(error, password):
        """Retira la contraseña del texto técnico de un fallo de conexión."""
        mensaje = str(error)
        return mensaje.replace(password, '***') if password else mensaje

    def _proponer_correccion(self, lote_id, id_ficha, marcxml, iso2709,
                             huella_original):
        """Valida la ficha y registra una propuesta sin cambiar aún el registro vigente."""
        lote = self._validar_lote_revision(lote_id, 'proponer_correccion')
        # La ficha debe pertenecer al lote; su huella detecta vistas desactualizadas.
        if type(id_ficha) is not int or self.historial_lotes.posicion_convertida(lote.id, id_ficha) is None:
            raise ValueError('La ficha no pertenece a los registros correctos de este lote.')
        writer = self._writer_revision(lote)
        try:
            self._abrir_revision(writer)
            registro = writer.obtener_registros_revision([id_ficha])
            if not registro:
                raise ValueError('No se encontró la ficha en el destino.')
            if registro[0]['huella_revision'] != huella_original:
                raise AvisoUsuario(
                    'El registro cambió desde que se abrió para edición. '
                    'Actualiza la revisión y vuelve a proponer la corrección.'
                )
            propuesta_id = writer.proponer_correccion(
                lote_id, id_ficha, marcxml, iso2709, huella_original,
                self._usuario_actual(), antes_de_confirmar=lambda: self.historial_lotes.invalidar_constancia(lote.id),
            )
            self.historial_lotes.actualizar(
                lote.id,
                evento=f'Corrección de ficha {id_ficha} propuesta; pendiente de aprobación.',
            )
            return propuesta_id
        except Exception as exc:
            password = writer.config.get('password')
            raise RuntimeError(
                self._error_mysql_sin_secreto(exc, password),
            ) from exc
        finally:
            writer.close()

    def _contar_propuestas_lote(self, lote_id):
        """Consulta las decisiones pendientes del lote autorizado."""
        lote = self._validar_lote_revision(lote_id, 'revision_muestra', resumen=True)
        writer = self._writer_revision(lote)
        try:
            writer.connect()
            return writer.contar_propuestas_pendientes(lote_id)
        finally:
            writer.close()

    def _listar_correcciones_pendientes(self, lote_id):
        """Presenta las propuestas y las decisiones permitidas al usuario."""
        lote = self._validar_lote_revision(lote_id, 'aprobar_correccion')
        writer = self._writer_revision(lote)
        try:
            self._abrir_revision(writer)
            propuestas = writer.listar_correcciones_pendientes(lote_id)
            usuario = self._usuario_actual()
            for propuesta in propuestas:
                for accion, aprobar in (('aprobar', True), ('rechazar', False)):
                    motivo = motivo_bloqueo_correccion(
                        self.perfil_usuario, usuario, propuesta['propuesto_por'], aprobar,
                    )
                    propuesta[f'puede_{accion}'] = not motivo
                    propuesta[f'motivo_{accion}'] = motivo
            return propuestas
        except Exception as exc:
            password = writer.config.get('password')
            raise RuntimeError(
                self._error_mysql_sin_secreto(exc, password),
            ) from exc
        finally:
            writer.close()

    def _resolver_correccion(self, lote_id, propuesta_id, aprobar):
        """Aplica la decisión autorizada e invalida la confirmación cuando corresponde."""
        permiso = 'aprobar_correccion' if aprobar else 'rechazar_correccion'
        lote = self._validar_lote_revision(lote_id, permiso)
        if type(propuesta_id) is not int or type(aprobar) is not bool:
            raise ValueError('La decisión sobre la propuesta no es válida.')
        writer = self._writer_revision(lote)
        try:
            self._abrir_revision(writer)
            usuario = self._usuario_actual()
            def invalidar_confirmacion():
                self.historial_lotes.invalidar_constancia(lote.id)

            estado = writer.resolver_correccion(
                propuesta_id, lote_id, usuario, aprobar,
                perfil_actual=self.perfil_usuario, antes_de_aplicar=invalidar_confirmacion,
            )
            self.historial_lotes.actualizar(lote.id, evento=f'Corrección MARC #{propuesta_id} {estado.lower()} por {usuario}.')
            return estado
        except Exception as exc:
            password = writer.config.get('password')
            raise RuntimeError(
                self._error_mysql_sin_secreto(exc, password),
            ) from exc
        finally:
            writer.close()

    def _validar_ficha_observacion(self, lote, id_ficha):
        """Verifica que la ficha pertenezca al lote antes de acceder a sus notas."""
        # Vincula cada nota al conjunto de fichas correctas registrado para el lote.
        if type(id_ficha) is not int or self.historial_lotes.posicion_convertida(lote.id, id_ficha) is None:
            raise ValueError('La ficha no pertenece a los registros correctos de este lote.')

    def _listar_observaciones_revision(self, lote_id, id_ficha):
        """Consulta las observaciones de la ficha en un lote autorizado."""
        lote = self._validar_lote_revision(lote_id, 'registrar_observacion')
        self._validar_ficha_observacion(lote, id_ficha)
        writer = self._writer_revision(lote)
        try:
            self._abrir_revision(writer)
            writer.crear_tablas()
            return writer.listar_observaciones_revision(lote_id, id_ficha)
        except Exception as exc:
            password = writer.config.get('password')
            raise RuntimeError(
                self._error_mysql_sin_secreto(exc, password),
            ) from exc
        finally:
            writer.close()

    def _registrar_observacion_revision(self, lote_id, id_ficha, observacion):
        """Guarda una observación con la identidad de la sesión actual."""
        lote = self._validar_lote_revision(lote_id, 'registrar_observacion')
        self._validar_ficha_observacion(lote, id_ficha)
        writer = self._writer_revision(lote)
        try:
            self._abrir_revision(writer)
            writer.crear_tablas()
            observacion_id = writer.registrar_observacion_revision(
                lote_id, id_ficha, self._usuario_actual(), observacion,
            )
            self.historial_lotes.actualizar(
                lote.id,
                evento=f'Observación #{observacion_id} registrada para ficha {id_ficha}.',
            )
            return observacion_id
        except Exception as exc:
            password = writer.config.get('password')
            raise RuntimeError(
                self._error_mysql_sin_secreto(exc, password),
            ) from exc
        finally:
            writer.close()
