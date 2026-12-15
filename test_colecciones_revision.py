import json
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

from pypdf import PdfReader
from auth import AuthenticationService
from gui_app import MigracionApp
from lotes import HistorialLotes, Lote
from panel_lotes import escribir_reporte_lote
from test_revision_marc import copias, ficha


def widgets(padre):
    for hijo in padre.winfo_children():
        yield hijo
        yield from widgets(hijo)


def pulsar(padre, texto):
    next(w for w in widgets(padre) if isinstance(w, ttk.Button) and w.cget('text') == texto).invoke()


class ColeccionesRevisionTests(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.base = Path(temporal.name)
        with closing(sqlite3.connect(self.base / 'auth.db')) as db, db:
            db.execute('CREATE TABLE users(username TEXT PRIMARY KEY,password_hash TEXT,role TEXT)')
            db.execute("INSERT INTO users VALUES ('anterior','hash anterior','user')")
        self.auth = AuthenticationService(self.base / 'auth.db')
        self.auth.BCRYPT_ROUNDS = 4
        self.auth.ensure_admin('prueba')
        self.admin = self.auth.authenticate('admin', 'prueba')
        self.clave = self.auth.guardar_coleccion(self.admin, '014')
        self.historial = HistorialLotes(self.base / 'lotes.json')

    def aplicacion(self, token=None):
        root = tk.Tk()
        root.withdraw()
        app = MigracionApp(root, self.historial, self.auth, token or self.admin)
        self.addCleanup(app.cerrar)
        app.config_path = str(self.base / 'config.json')
        return app

    def test_pantallas_pequenas_permiten_alcanzar_el_final(self):
        from login_screen import LoginScreen
        from ui_kit import abrir_selector_contraste

        def comprobar(raiz, pagina):
            raiz.update()
            visor = next(w for w in widgets(pagina)
                         if isinstance(w, tk.Canvas) and w.cget('scrollregion'))
            marco = visor.winfo_children()[0]
            visor.xview_moveto(1)
            visor.yview_moveto(1)
            raiz.update()
            self.assertLessEqual(marco.winfo_width(), visor.canvasx(visor.winfo_width()) + 1)
            self.assertLessEqual(marco.winfo_height(), visor.canvasy(visor.winfo_height()) + 1)
            for boton in widgets(pagina):
                if isinstance(boton, ttk.Button) and boton.winfo_ismapped():
                    self.assertGreaterEqual(boton.winfo_width(), boton.winfo_reqwidth() - 1)
                    self.assertGreaterEqual(boton.winfo_height(), boton.winfo_reqheight() - 1)

        login = tk.Tk()
        try:
            login.attributes('-alpha', 0)
            LoginScreen(login, self.auth, lambda *_: None)
            login.geometry('800x480')
            comprobar(login, login)
        finally:
            login.destroy()
        app = self.aplicacion()
        raiz = app.root
        raiz.attributes('-alpha', 0)
        raiz.deiconify()
        raiz.geometry('800x480')
        for pagina in (*app.paginas, app.panel_lotes, app.frame_conexion):
            app._nav_items[pagina].invoke()
            raiz.update()
            self.assertIs(app.pagina_actual, pagina)
            self.assertEqual(app.page_container.grid_slaves(), [pagina])
            visor = pagina.visor_contenido
            self.assertTrue(visor.winfo_ismapped())
            self.assertEqual(visor.xview()[0], 0)
            self.assertEqual(visor.yview()[0], 0)
            comprobar(raiz, pagina)
        raiz.geometry('1366x680')
        raiz.update()
        visor = app.frame_conexion.visor_contenido
        self.assertTrue(app.btn_revisar_access.winfo_ismapped())
        self.assertGreaterEqual(visor.winfo_width(), visor.master.winfo_width() - 30)
        self.assertGreaterEqual(visor.winfo_height(), visor.master.winfo_height() - 30)
        abrir_selector_contraste(raiz)
        dialogo = next(w for w in raiz.winfo_children() if isinstance(w, tk.Toplevel))
        dialogo.geometry('420x300')
        comprobar(raiz, dialogo)
        dialogo.destroy()

    def test_rueda_en_revision_alcanza_ultima_ficha_y_fin_de_pagina(self):
        app = self.aplicacion()
        raiz = app.root
        raiz.attributes('-alpha', 0)
        raiz.deiconify()
        raiz.geometry('900x500')
        raiz.update()
        panel = app.panel_lotes
        visor = panel.visor_contenido

        def rueda(control, delta=-120, veces=1):
            for _ in range(veces):
                control.event_generate('<MouseWheel>', delta=delta, x=2, y=2)
            raiz.update()

        for control in (app.nav_container, panel.resumen, visor):
            visor.yview_moveto(0)
            rueda(control)
            self.assertGreater(visor.yview()[0], 0)

        lote = Lote('PRUEBA', 'muestra.mdb', 50, 50, correctos=50, estado='concluido')
        panel.lote_actual = Mock(return_value=lote)
        panel.politica = Mock(return_value={'revision': True})
        panel.revisar = Mock(return_value=[
            dict(copias(ficha(), i), id_control=str(i), estado='Convertida', ejemplares=[])
            for i in range(1, 51)
        ])
        with patch.object(raiz, 'winfo_viewable', return_value=False):
            panel._revisar()
        raiz.update()
        pagina = panel._historial_paginas['revision']
        lista = next(w for w in widgets(pagina)
                     if isinstance(w, ttk.Treeview) and 'ficha' in w['columns'])
        filtro = next(w for w in widgets(pagina) if isinstance(w, ttk.Combobox))
        seleccion = filtro.get()
        rueda(filtro)
        self.assertEqual(filtro.get(), seleccion)
        self.assertGreater(visor.yview()[0], 0)
        visor.yview_moveto(0)
        rueda(lista)
        self.assertGreater(lista.yview()[0], 0)
        self.assertEqual(visor.yview()[0], 0)
        rueda(lista, veces=40)
        self.assertEqual(lista.yview()[1], 1)
        self.assertEqual(visor.yview()[1], 1)
        self.assertTrue(lista.bbox(lista.get_children()[-1]))
        ultimo = next(w for w in widgets(pagina)
                      if isinstance(w, ttk.Button) and 'Ir a ficha' in w['text'])
        self.assertTrue(ultimo.winfo_ismapped())
        self.assertLessEqual(ultimo.winfo_rooty() + ultimo.winfo_height(),
                             visor.winfo_rooty() + visor.winfo_height())
        rueda(lista, 120, 40)
        self.assertEqual(lista.yview()[0], 0)
        self.assertEqual(visor.yview()[0], 0)

    def test_administracion_usuarios_anteriores_y_configuracion_por_sesion(self):
        with self.assertRaisesRegex(ValueError, 'ya está registrado'):
            self.auth.guardar_coleccion(self.admin, '14')
        self.auth.create_user('ana', 'prueba', coleccion_id=self.clave)
        ana = self.auth.authenticate('ana', 'prueba')
        with self.assertRaises(PermissionError):
            self.auth.guardar_coleccion(ana, '10')
        with self.assertRaises(PermissionError):
            self.auth.asignar_coleccion(ana, 'anterior', self.clave)
        app = self.aplicacion()
        self.assertEqual(str(app.selector_coleccion['state']), 'readonly')
        self.assertEqual(app.selector_coleccion['values'], ('14',))
        app._navegar(app.frame_usuarios)
        with patch('gui_app.simpledialog.askstring', return_value='33'):
            pulsar(app.frame_usuarios, 'Crear colección')
        tabla = next(w for w in widgets(app.frame_usuarios) if isinstance(w, ttk.Treeview))
        usuario = next(i for i in tabla.get_children() if tabla.item(i, 'values')[0] == 'anterior')
        tabla.selection_set(usuario)
        pulsar(app.frame_usuarios, 'Asignar colección')
        self.assertEqual(next(u['numero'] for u in self.auth.usuarios_colecciones(self.admin)
                              if u['username'] == 'anterior'), '14')
        app._navegar(app.frame_conexion)
        self.assertEqual(app.selector_coleccion['values'], ('14', '33'))
        app.selector_coleccion.current(1)
        app._navegar(app.frame_usuarios)
        app._navegar(app.frame_conexion)
        self.assertEqual(app.selector_coleccion.get(), '33')
        app._mysql_validado = True
        with patch('gui_app.messagebox.showinfo'):
            app._guardar_config()
        config = json.loads(Path(app.config_path).read_text('utf8'))
        self.assertEqual(config['colecciones_conexion']['admin']['numero'], '33')
        reiniciada = AuthenticationService(self.base / 'auth.db')
        token = reiniciada.authenticate('admin', 'prueba')
        with patch.object(MigracionApp, 'cargar_config', return_value=config):
            root = tk.Tk()
            root.withdraw()
            nueva = MigracionApp(root, self.historial, reiniciada, token)
            self.addCleanup(nueva.cerrar)
            self.assertEqual(nueva.numero_coleccion.get(), '33')
            operadora = self.aplicacion(ana)
            self.assertEqual(operadora.selector_coleccion['values'], ('14',))
            self.assertEqual(operadora.numero_coleccion.get(), '14')
        with self.assertRaisesRegex(ValueError, 'coincidir'):
            self.auth.coleccion_conexion(ana, numero='33')
        self.auth.guardar_coleccion(self.admin, '19', self.clave)
        self.assertEqual(self.auth.coleccion_conexion(ana)['numero'], '19')
        self.auth.asignar_coleccion(self.admin, 'ana', config['colecciones_conexion']['admin']['id'])
        self.assertEqual(self.auth.coleccion_conexion(ana)['numero'], '33')
        operadora._navegar(operadora.frame_conexion)
        self.assertEqual(operadora.selector_coleccion['values'], ('33',))
        self.auth.asignar_coleccion(self.admin, 'admin', self.clave)
        app._navegar(app.frame_conexion)
        self.assertEqual(app.selector_coleccion['values'], ('19',))

    def test_constancia_resume_500_fichas_y_el_informe_html_conserva_el_detalle(self):
        filas = [dict(id=i, estado='Convertida', referencia=f'Ficha {i}', titulo=f'Título de prueba {i}',
                      motivos=['Aviso inicial']) for i in range(1, 501)]
        lote = Lote('LOTE-500', 'copia.mdb', 500, 500, correctos=500, estado='concluido', numero_coleccion='33',
                    resultados=filas, revision_confirmada_por='ana', revision_confirmada_en='2026-11-30T12:00:00+00:00')
        fichas = {str(i): {'estado': 'Con advertencias', 'incidencias': ['Falta ISBN', f'Otro motivo {i}']}
                  for i in range(1, 501)}
        revision = {'fichas': fichas, 'correcciones': [], 'observaciones': []}
        ruta = self.base / 'imprimible.pdf'
        escribir_reporte_lote(ruta, lote, revision=revision)
        pdf = PdfReader(ruta)
        self.assertEqual(len(pdf.pages), 1)
        impreso = pdf.pages[0].extract_text()
        self.assertEqual(pdf.metadata.title, 'CONSTANCIA DE MIGRACIÓN DE REGISTROS BIBLIOGRÁFICOS')
        self.assertIn('Con advertencias bibliográficas: 500', impreso)
        self.assertIn('LOTE-500', impreso)
        self.assertNotIn('Título de prueba 500', impreso)
        ruta_html = self.base / 'detalle.html'
        escribir_reporte_lote(ruta_html, lote, revision=revision)
        anexo = ruta_html.read_text('utf-8')
        self.assertEqual(anexo.count('<article>'), 500)
        self.assertIn('Título de prueba 500', anexo)
        self.assertIn('Otro motivo 500', anexo)

    def test_estado_final_distingue_avisos_de_migracion_y_revision(self):
        from informe_revision import estado_final, VERSION_CONSTANCIA
        app = self.aplicacion()
        coleccion = self.auth.coleccion_conexion(self.admin, numero='14')
        lote = self.historial.recibir('muestra.mdb', 1, coleccion=coleccion, incremental=True)
        fila = dict(id=1, estado='Convertida', referencia='Ficha 1', titulo='Prueba', motivos=['Aviso'])
        self.historial.actualizar(lote.id, estado='con_incidencias', etapa='revision', correctos=1,
                                  filas=[fila], destino=app._destino_actual(),
                                  incidencias=[dict(referencia='Ficha 1 · 008', mensaje='Aviso')])
        revision = dict(fichas={'1': dict(estado='Válida', incidencias=[])},
                        correcciones=[], observaciones=[])
        lote, _ = self.historial.confirmar_revision(lote.id, 'revisora', revision)
        self.historial.archivar_constancia(lote, b'PDF anterior')
        with patch('informe_revision.carpeta_descargas', return_value=self.base):
            ruta = app._descargar_constancia(lote.id)
        pdf = PdfReader(ruta)
        self.assertEqual(pdf.metadata.subject, VERSION_CONSTANCIA)
        self.assertIn(VERSION_CONSTANCIA.encode(), ruta.read_bytes())
        texto = pdf.pages[0].extract_text()
        self.assertIn('Concluido', texto)
        self.assertIn('Válidas: 1', texto)
        self.assertNotIn('Con incidencias', texto)
        self.assertEqual(self.historial.leer_constancia(lote), b'PDF anterior')
        self.assertEqual(lote.estado, 'con_incidencias')
        for estado, esperado in [('Con errores', 'Con incidencias'), ('Con advertencias', 'Con advertencias')]:
            revision['fichas']['1']['estado'] = estado
            self.assertEqual(estado_final(lote, revision), esperado)
        revision['fichas']['1']['estado'] = 'Válida'
        lote.total_objetivo = lote.total_recibidos = 2
        self.assertEqual(estado_final(lote, revision), 'Con incidencias')
        lote.errores = 1
        self.assertEqual(estado_final(lote, revision), 'Con incidencias')

    def test_informe_congelado_sobrevive_renumeracion_y_cambio_de_asignacion(self):
        coleccion = self.auth.coleccion_conexion(self.admin, numero='14')
        for incremental in (False, True):
            with self.subTest(incremental=incremental):
                lote = self.historial.recibir('fuente.mdb', 1, incremental=incremental, coleccion=coleccion)
                fila = dict(id=8, estado='Convertida', referencia='Ficha 8', titulo='Árbol', motivos=[])
                detalle = {'filas': [fila]} if incremental else {'resultados': [fila], 'fichas_correctas': [8]}
                self.historial.actualizar(lote.id, estado='concluido', etapa='finalizado', correctos=1, **detalle)
                revision = {'fichas': {'8': {'estado': 'Válida', 'incidencias': []}}, 'correcciones': [], 'observaciones': []}
                self.historial.confirmar_revision(lote.id, 'revisora', revision)
                self.auth.guardar_coleccion(self.admin, '55', self.clave)
                self.historial.actualizar(lote.id, evento='Evento posterior')
                guardado, datos = HistorialLotes(self.historial.ruta).obtener_informe(lote.id)
                self.assertEqual(guardado.numero_coleccion, '14')
                self.assertEqual(guardado.revision_confirmada_por, 'revisora')
                self.assertNotIn('Evento posterior', str(guardado.actividad))
                self.assertEqual(datos, revision)
                pdf = self.base / 'informe.pdf'
                escribir_reporte_lote(pdf, guardado, revision=datos)
                self.assertTrue(pdf.read_bytes().startswith(b'%PDF-'))

    def test_confirmacion_emite_constancia_y_restringe_la_descarga_por_coleccion(self):
        app = self.aplicacion()
        coleccion = self.auth.coleccion_conexion(self.admin, numero='14')
        lote = self.historial.recibir('origen.mdb', 1, coleccion=coleccion)
        self.historial.actualizar(lote.id, estado='concluido', etapa='finalizado', correctos=1,
                                  fichas_correctas=[1], destino=app._destino_actual())
        writer = Mock(framework={}, auditoria_revision=Mock(return_value=([], [])))
        writer.obtener_registros_revision.return_value = [copias(ficha(), 1)]
        with patch.object(app, '_writer_revision', return_value=writer):
            writer.iniciar_confirmacion.return_value = 1
            with self.assertRaisesRegex(ValueError, 'propuesta de cambio pendiente'):
                app._confirmar_revision_lote(lote.id)
            self.assertFalse(self.historial.obtener(lote.id).revision_confirmada_en)
            writer.iniciar_confirmacion.return_value = 0
            app._confirmar_revision_lote(lote.id)
        guardado = self.historial.obtener(lote.id)
        self.assertTrue(app._politica_lote(guardado)['resumen'])
        with patch('informe_revision.carpeta_descargas', return_value=self.base):
            descarga = app._descargar_constancia(lote.id)
        self.assertEqual(descarga.read_bytes(), HistorialLotes(self.historial.ruta).leer_constancia(guardado))
        self.assertIn('LOTE-', PdfReader(descarga).pages[0].extract_text())
        otra = self.auth.guardar_coleccion(self.admin, '33')
        self.auth.create_user('revisora', 'prueba', 'Revision', coleccion_id=otra)
        revisora = self.aplicacion(self.auth.authenticate('revisora', 'prueba'))
        self.assertEqual(revisora._lotes_visibles(), [])
        with self.assertRaisesRegex(ValueError, 'otra colección'):
            revisora._descargar_constancia(lote.id)
        self.historial.invalidar_constancia(lote.id)
        self.assertFalse(self.historial.constancia_disponible(guardado))

    def test_filtro_global_aprobaciones_consecutivas_y_lista_vacia(self):
        app = self.aplicacion()
        panel = app.panel_lotes
        lote = Lote('LOTE-QA', 'copia.mdb', 52, 52, correctos=52)
        panel.lote_actual = Mock(return_value=lote)
        panel.politica = Mock(return_value={'revision': True, 'aprobar_correccion': True, 'proponer_correccion': True})
        buena = copias(ficha(), 1)
        filas = [dict(buena, id_ficha_acceso=i) for i in range(1, 53)]
        for n in (51, 52):
            mala = ficha(n)
            mala.remove_fields('245', '020')
            filas[n-1] = copias(mala, n)
        filas[0]['duplicado'] = True
        panel.revisar = lambda lote_id, inicio, cantidad: filas[inicio:inicio+cantidad]
        propuestas = [
            dict(id=n, id_ficha_acceso=n, fecha_creacion='2026-01-01', propuesto_por='ana',
                 marca_marcxml_actual=filas[n-1]['marca_marcxml'], marca_iso2709_actual=filas[n-1]['marca_iso2709'],
                 marca_marcxml_propuesta=buena['marca_marcxml'], marca_iso2709_propuesta=buena['marca_iso2709'],
                 puede_aprobar=True, puede_rechazar=True) for n in (51,52)]
        panel.listar_propuestas = Mock(return_value=propuestas)
        def resolver(lote_id, propuesta, aprobar):
            filas[propuesta-1] = dict(buena, id_ficha_acceso=propuesta)
        panel.resolver_propuesta = Mock(side_effect=resolver)
        panel._revisar()
        revision = panel._historial_paginas['revision']
        combo = next(w for w in widgets(revision) if isinstance(w, ttk.Combobox))
        tabla = next(w for w in widgets(revision) if isinstance(w, ttk.Treeview) and w['columns'] == ('ficha','estado'))
        def filtrar(filtro):
            combo.set(filtro)
            combo.event_generate('<<ComboboxSelected>>')
            app.root.after(12, app.root.quit)
            app.root.mainloop()
        filtrar('Fichas con advertencias')
        self.assertEqual(tabla.get_children(), ('1',))
        filtrar('Fichas válidas')
        self.assertEqual(len(tabla.get_children()), 49)
        filtrar('Fichas con errores')
        self.assertEqual(tabla.get_children(), ('51','52'))
        pulsar(revision, 'Revisar propuestas')
        pantalla = panel._historial_paginas['propuestas']
        with patch('panel_lotes.messagebox.askyesno', return_value=True):
            for n in (51,52):
                pulsar(pantalla, 'Aprobar y aplicar')
                panel.resolver_propuesta.assert_called_with(lote.id, n, True)
                self.assertEqual(panel._historial_pagina_actual, 'propuestas')
                self.assertIs(pantalla, panel._historial_paginas['propuestas'])
        pulsar(pantalla, 'Volver a revisión')
        app.root.after(12, app.root.quit)
        app.root.mainloop()
        self.assertEqual(tabla.get_children(), ())
        self.assertEqual(panel.resolver_propuesta.call_count, 2)
        filtrar('Todas las fichas')
        pulsar(revision, 'Siguiente →')
        self.assertEqual(tabla.item('51', 'values'), ('51', 'Válida'))
