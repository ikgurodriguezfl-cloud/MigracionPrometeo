import json
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from pathlib import Path
from unittest.mock import patch

import ui_kit


class ContrasteTests(unittest.TestCase):
    def test_colores_de_texto_fondo_y_borde_cambian_con_su_funcion(self):
        perfiles = ui_kit.PALETAS_CONTRASTE
        tokens_fondo = (
            'FONDO', 'SUPERFICIE', 'SUPERFICIE_ALT',
            'FONDO_CAMPO_TEXTO', 'PRIMARIO', 'PRIMARIO_SUAVE',
        )
        tokens_texto = (
            'TEXTO', 'TEXTO_SECUNDARIO', 'TEXTO_MUTADO',
            'TEXTO_INVERSO', 'PRIMARIO', 'TEXTO_PRIMARIO',
            'TEXTO_PRIMARIO_HOVER', 'EXITO', 'ADVERTENCIA', 'ERROR',
        )
        for origen in perfiles.values():
            for destino in perfiles.values():
                mapas = ui_kit._mapa_colores(origen, destino)
                for token in tokens_fondo:
                    self.assertEqual(
                        mapas['background'].get(origen[token]),
                        destino[token],
                    )
                for token in tokens_texto:
                    token_destino = (
                        'TEXTO_PRIMARIO' if token == 'PRIMARIO'
                        else token
                    )
                    self.assertEqual(
                        mapas['foreground'].get(origen[token]),
                        destino[token_destino],
                    )

    def test_paletas_alternativas_mantienen_lectura_y_estados_legibles(self):
        normal = ui_kit.PALETAS_CONTRASTE['normal']
        self.assertEqual(normal['FONDO'], '#f7f5f2')
        self.assertEqual(normal['PRIMARIO'], '#6d0c2e')
        self.assertEqual(normal['FONDO_ESTADO_PENDIENTE'], '#e6eaf1')

        for nombre, paleta in ui_kit.PALETAS_CONTRASTE.items():
            with self.subTest(perfil=nombre):
                for superficie in ('FONDO', 'SUPERFICIE', 'FONDO_CAMPO_TEXTO'):
                    self.assertGreaterEqual(
                        ui_kit.contraste_ratio(paleta['TEXTO'], paleta[superficie]),
                        4.5,
                    )
                    self.assertGreaterEqual(
                        ui_kit.contraste_ratio(
                            paleta['TEXTO_SECUNDARIO'], paleta[superficie],
                        ),
                        4.5,
                    )
                if nombre != 'normal':
                    for estado in ('EXITO', 'ADVERTENCIA', 'ERROR', 'INFO'):
                        self.assertGreaterEqual(
                            ui_kit.contraste_ratio(
                                paleta[estado], paleta[f'{estado}_SUAVE'],
                            ),
                            4.5,
                        )
                    for fondo_boton in ('PRIMARIO', 'PRIMARIO_HOVER'):
                        self.assertGreaterEqual(
                            ui_kit.contraste_ratio(
                                paleta['TEXTO_INVERSO'], paleta[fondo_boton],
                            ),
                            4.5,
                        )
                    self.assertGreaterEqual(
                        ui_kit.contraste_ratio(
                            paleta['TEXTO_PRIMARIO'],
                            paleta['PRIMARIO_SUAVE'],
                        ),
                        4.5,
                    )
                for tono in ('ERROR_SOLIDO', 'ERROR_HOVER', 'ERROR_PRESIONADO'):
                    self.assertGreaterEqual(
                        ui_kit.contraste_ratio('#ffffff', paleta[tono]),
                        4.5,
                    )
                for texto in ('TEXTO_SOBRE_NOCHE',):
                    self.assertGreaterEqual(
                        ui_kit.contraste_ratio(paleta[texto], paleta['NOCHE']),
                        4.5,
                    )
                for texto in ('TEXTO_NAVEGACION', 'TEXTO_NAVEGACION_APAGADA'):
                    self.assertGreaterEqual(
                        ui_kit.contraste_ratio(
                            paleta[texto], paleta['BARRA_LATERAL'],
                        ),
                        4.5,
                    )
                self.assertGreaterEqual(
                    ui_kit.contraste_ratio(
                        paleta['TEXTO_DESHABILITADO_NOCHE'],
                        paleta['NOCHE_ALT'],
                    ),
                    4.5,
                )
                if nombre != 'normal':
                    for texto_estado in (
                        'TEXTO_PRIMARIO', 'EXITO', 'ADVERTENCIA', 'ERROR',
                        'TEXTO_ESTADO_PENDIENTE',
                    ):
                        self.assertGreaterEqual(
                            ui_kit.contraste_ratio(
                                paleta[texto_estado], paleta['FONDO_SELECCION'],
                            ),
                            4.5,
                        )

    def test_preferencia_de_contraste_se_guarda_en_archivo_separado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'preferencias.json'
            ui_kit.guardar_preferencia_contraste('suave', ruta)
            self.assertEqual(
                json.loads(ruta.read_text(encoding='utf-8')),
                {'contraste': 'suave'},
            )
            with patch.object(ui_kit, 'PREFERENCIAS_PATH', ruta):
                self.assertEqual(ui_kit._leer_perfil_guardado(), 'suave')

    def test_iconos_de_acceso_se_recolorean_con_el_perfil(self):
        raiz = tk.Tk()
        raiz.withdraw()
        perfil_original = ui_kit.PERFIL_CONTRASTE_ACTUAL
        try:
            ui_kit.instalar_estilos(raiz)
            iconos = [
                ui_kit.crear_icono(
                    raiz, nombre, color=ui_kit.PRIMARIO,
                    size=16, fondo=ui_kit.PRIMARIO_SUAVE,
                )
                for nombre in ('user', 'lock', 'eye', 'settings')
            ]
            for icono in iconos:
                icono.pack()
            ui_kit.aplicar_contraste(raiz, 'oscuro', guardar=False)
            for icono in iconos:
                self.assertEqual(
                    icono.cget('background'),
                    ui_kit.PALETAS_CONTRASTE['oscuro']['PRIMARIO_SUAVE'],
                )
                self.assertTrue(any(
                    ui_kit._normalizar_color(icono.itemcget(item, opcion))
                    == ui_kit.PALETAS_CONTRASTE['oscuro']['TEXTO_PRIMARIO']
                    for item in icono.find_all()
                    for opcion in ('fill', 'outline')
                ))
        finally:
            ui_kit.aplicar_contraste(raiz, perfil_original, guardar=False)
            raiz.destroy()

    def test_cambiar_contraste_actualiza_la_ventana_y_sus_estilos(self):
        raiz = tk.Tk()
        raiz.withdraw()
        perfil_original = ui_kit.PERFIL_CONTRASTE_ACTUAL
        try:
            raiz.configure(background=ui_kit.FONDO)
            estilo = ui_kit.instalar_estilos(raiz)
            ttk.Label(
                raiz, text='Ayuda', style='CardHint.TLabel',
            ).pack()
            ttk.Checkbutton(raiz, text='Opción').pack()
            ttk.Radiobutton(
                raiz, text='Alternativa', value='alternativa',
            ).pack()
            combo = ttk.Combobox(
                raiz, values=('Todos', 'En espera'), state='readonly',
            )
            combo.pack()
            etiqueta = tk.Label(
                raiz, text='Texto', background=ui_kit.SUPERFICIE,
                foreground=ui_kit.TEXTO_INVERSO,
            )
            etiqueta.pack()
            lienzo = tk.Canvas(
                raiz, background=ui_kit.FONDO, highlightthickness=0,
            )
            texto_lienzo = lienzo.create_text(
                10, 10, text='Texto', fill=ui_kit.PRIMARIO,
            )
            linea_lienzo = lienzo.create_line(
                0, 20, 20, 20, fill=ui_kit.PRIMARIO_HOVER,
            )
            rectangulo_lienzo = lienzo.create_rectangle(
                0, 25, 20, 45, fill=ui_kit.PRIMARIO_SUAVE,
                outline=ui_kit.PRIMARIO,
            )
            lienzo.pack()
            ttk.Button(raiz, text='Acción', style='Primary.TButton').pack()
            arbol = ttk.Treeview(raiz, style='Lotes.Treeview', columns=('estado',))
            arbol.tag_configure(
                'en_proceso',
                foreground=ui_kit.PRIMARIO,
                background=ui_kit.PRIMARIO_SUAVE,
            )
            arbol.insert('', 'end', values=('En proceso',), tags=('en_proceso',))
            arbol.pack()
            campo_combo_normal = estilo.lookup(
                'TCombobox', 'fieldbackground', ('readonly', 'focus'),
            )
            texto_combo_normal = estilo.lookup(
                'TCombobox', 'foreground', ('readonly', 'focus'),
            )
            indicadores_normal = {
                nombre: estilo.lookup(
                    nombre, 'indicatorbackground', ('selected',),
                )
                for nombre in ('TCheckbutton', 'TRadiobutton')
            }
            secuencia = (
                'suave', 'oscuro', 'alto', 'normal', 'oscuro',
                'suave', 'normal', 'alto', 'oscuro', 'normal',
            )
            for elegido in secuencia:
                paleta = ui_kit.PALETAS_CONTRASTE[elegido]
                ui_kit.aplicar_contraste(raiz, elegido, guardar=False)
                self.assertEqual(raiz.cget('background'), paleta['FONDO'])
                self.assertEqual(etiqueta.cget('background'), paleta['SUPERFICIE'])
                self.assertEqual(etiqueta.cget('foreground'), paleta['TEXTO_INVERSO'])
                self.assertEqual(
                    lienzo.itemcget(texto_lienzo, 'fill'),
                    paleta['TEXTO_PRIMARIO'],
                )
                self.assertEqual(
                    lienzo.itemcget(linea_lienzo, 'fill'),
                    paleta['TEXTO_PRIMARIO_HOVER'],
                )
                self.assertEqual(
                    lienzo.itemcget(rectangulo_lienzo, 'fill'),
                    paleta['PRIMARIO_SUAVE'],
                )
                self.assertEqual(
                    lienzo.itemcget(rectangulo_lienzo, 'outline'),
                    paleta['TEXTO_PRIMARIO'],
                )
                self.assertEqual(
                    estilo.lookup('CardHint.TLabel', 'foreground'),
                    paleta['TEXTO_MUTADO'],
                )
                self.assertEqual(
                    estilo.lookup('Primary.TButton', 'background'),
                    paleta['PRIMARIO'],
                )
                self.assertEqual(
                    estilo.lookup('CardHint.TLabel', 'background'),
                    paleta['SUPERFICIE'],
                )
                self.assertEqual(
                    estilo.lookup(
                        'TCombobox', 'fieldbackground', ('readonly', 'focus'),
                    ),
                    campo_combo_normal if elegido == 'normal'
                    else paleta['SUPERFICIE'],
                )
                self.assertEqual(
                    estilo.lookup(
                        'TCombobox', 'foreground', ('readonly', 'focus'),
                    ),
                    texto_combo_normal if elegido == 'normal'
                    else paleta['TEXTO'],
                )
                self.assertEqual(
                    estilo.lookup('TCombobox', 'fieldbackground', ('!disabled',)),
                    paleta['FONDO_CAMPO_TEXTO'],
                )
                self.assertEqual(
                    estilo.lookup('TCombobox', 'foreground', ('!disabled',)),
                    paleta['TEXTO'],
                )
                for nombre in ('TCheckbutton', 'TRadiobutton'):
                    self.assertEqual(
                        estilo.lookup(
                            nombre, 'indicatorbackground', ('selected',),
                        ),
                        indicadores_normal[nombre] if elegido == 'normal'
                        else paleta['TEXTO_PRIMARIO'],
                    )
                self.assertEqual(
                    str(arbol.tag_configure('en_proceso', 'foreground')),
                    paleta['TEXTO_PRIMARIO'],
                )
                self.assertEqual(
                    str(arbol.tag_configure('en_proceso', 'background')),
                    paleta['PRIMARIO_SUAVE'],
                )
                self.assertEqual(
                    estilo.lookup('Lotes.Treeview', 'background', ('selected',)),
                    paleta['FONDO_SELECCION'],
                )
                self.assertEqual(
                    estilo.lookup('Lotes.Treeview', 'foreground', ('selected',)),
                    paleta['TEXTO_SELECCION'],
                )
        finally:
            ui_kit.aplicar_contraste(raiz, perfil_original, guardar=False)
            raiz.destroy()

    def test_selector_muestra_las_cuatro_opciones(self):
        raiz = tk.Tk()
        raiz.withdraw()
        try:
            ui_kit.instalar_estilos(raiz)
            ui_kit.abrir_selector_contraste(raiz)
            raiz.update_idletasks()
            ventana = next(
                widget for widget in raiz.winfo_children()
                if isinstance(widget, tk.Toplevel)
            )
            radios = []
            pendientes = list(ventana.winfo_children())
            while pendientes:
                widget = pendientes.pop()
                if isinstance(widget, ttk.Radiobutton):
                    radios.append(widget.cget('text'))
                pendientes.extend(widget.winfo_children())
            self.assertEqual(
                set(radios),
                {detalle[0] for detalle in ui_kit.DESCRIPCIONES_CONTRASTE.values()},
            )
            ventana.destroy()
        finally:
            raiz.destroy()


    def test_selector_sigue_visible_y_adaptado_despues_de_aplicar(self):
        raiz = tk.Tk()
        raiz.withdraw()
        perfil_original = ui_kit.PERFIL_CONTRASTE_ACTUAL
        ventana = None
        try:
            ui_kit.instalar_estilos(raiz)
            ui_kit.abrir_selector_contraste(raiz)
            ventana = next(
                widget for widget in raiz.winfo_children()
                if isinstance(widget, tk.Toplevel)
            )
            pendientes = list(ventana.winfo_children())
            radios = {}
            boton_aplicar = None
            estado = None
            while pendientes:
                widget = pendientes.pop()
                if isinstance(widget, ttk.Radiobutton):
                    radios[widget.cget('value')] = widget
                elif isinstance(widget, ttk.Button) and widget.cget('text') == 'Aplicar':
                    boton_aplicar = widget
                elif isinstance(widget, ttk.Label) and widget.cget('style') == 'ContrasteEstado.TLabel':
                    estado = widget
                pendientes.extend(widget.winfo_children())
            self.assertEqual(set(radios), set(ui_kit.PALETAS_CONTRASTE))
            self.assertIsNotNone(boton_aplicar)
            self.assertIsNotNone(estado)

            estilo = ttk.Style(raiz)
            for perfil, paleta in ui_kit.PALETAS_CONTRASTE.items():
                radios[perfil].invoke()
                with patch.object(ui_kit, 'guardar_preferencia_contraste'):
                    boton_aplicar.invoke()
                self.assertTrue(ventana.winfo_exists())
                self.assertEqual(ventana.cget('background'), paleta['SUPERFICIE'])
                self.assertEqual(
                    estilo.lookup('ContrasteOpcionActiva.TFrame', 'background'),
                    paleta['PRIMARIO_SUAVE'],
                )
                self.assertEqual(
                    estilo.lookup(
                        'ContrasteOpcionActiva.TRadiobutton', 'foreground',
                    ),
                    paleta['TEXTO_PRIMARIO'],
                )
                self.assertEqual(
                    estilo.lookup(
                        'ContrasteOpcionActiva.TRadiobutton',
                        'indicatorbackground', ('selected',),
                    ),
                    paleta['TEXTO_PRIMARIO'],
                )
                self.assertEqual(
                    estado.cget('text'),
                    f"Vista activa: {ui_kit.DESCRIPCIONES_CONTRASTE[perfil][0]}",
                )
        finally:
            if ventana is not None and ventana.winfo_exists():
                ventana.destroy()
            ui_kit.aplicar_contraste(raiz, perfil_original, guardar=False)
            raiz.destroy()


if __name__ == '__main__':
    unittest.main()
