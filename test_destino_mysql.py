"""Permisos y persistencia del destino, sin usar el catálogo ni las cuentas reales."""
import json
from contextlib import nullcontext
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from pymysql.err import OperationalError

from configuracion import guardar_ajustes, leer_configuracion
from gui_app import MigracionApp
from lotes import HistorialLotes
from permissions import AccesoDenegado, tiene_permiso


class DestinoTests(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name) / 'config.json'
        self.historial = HistorialLotes(self.ruta.with_name('lotes.json'))
        self.mysql = dict(host='biblioteca', port=3307, user='catalogador',
                          password='reservada-ñ', database='catalogo', charset='utf8mb4')
        self.destino = {k: self.mysql[k] for k in ('host', 'port', 'database')}
        self.coleccion = dict(id='a' * 32, numero='17')
        self.conexion = dict(self.mysql, coleccion_id=self.coleccion['id'])

    def app(self, perfil, config=None):
        raiz = tk.Tk()
        raiz.withdraw()
        auth = Mock()
        auth.get_profile.return_value = perfil
        auth.get_username.return_value = 'usuario'
        auth.colecciones_disponibles_conexion.return_value = [self.coleccion]
        auth.coleccion_conexion.return_value = self.coleccion
        auth.guardar_conexion_coleccion.side_effect = lambda *_: nullcontext(self.coleccion)
        with patch.object(MigracionApp, 'cargar_config', return_value=(
                {'mysql': dict(self.mysql)} if config is None else config)):
            app = MigracionApp(raiz, self.historial, auth_service=auth, session_token='sesion')
        app.config_path = str(self.ruta)
        self.addCleanup(app.cerrar)
        return app

    def test_cantidad_de_fichas_respeta_el_total_del_archivo(self):
        validar = MigracionApp._validar_cantidad_fichas
        for cantidad in (0, 1, 999, 1000):
            self.assertEqual(validar(str(cantidad), 1000), cantidad)
        for valor in ('-1', '1.5', '', 'abc', '1001', '9' * 5000):
            with self.subTest(valor=valor[:10]), self.assertRaises(ValueError):
                validar(valor, 1000)
        with self.assertRaisesRegex(ValueError, 'una sola ficha'):
            validar(2, 1)
        with self.assertRaisesRegex(ValueError, 'no contiene fichas'):
            validar(0, 0)

    def test_exceso_de_fichas_se_detiene_antes_de_confirmar_y_de_crear_lote(self):
        app = self.app('Administracion')
        path = self.ruta.with_name('prueba.mdb')
        path.write_bytes(b'prueba')
        app.var_access_path.set(str(path))
        firma = app._firma_access(str(path))
        app._validacion_access = firma
        app._total_access = 1000
        app._mysql_validado = True
        app.var_limite.set('1001')
        with patch('gui_app.messagebox.showerror') as error, patch('gui_app.messagebox.askyesno') as confirmar:
            app._iniciar_migracion()
            confirmar.assert_not_called()
            self.assertIn('1,000 fichas', error.call_args.args[1])
        with patch.object(app, '_leer_origen_validado', return_value=(firma, 999)), \
                patch.object(self.historial, 'recibir') as recibir, \
                patch.object(app, '_publicar_ui') as publicar, \
                patch.object(app, '_ejecutar_migracion') as ejecutar:
            app._preparar_y_ejecutar(str(path), self.conexion, 1000, True, {}, {}, None,
                                     'usuario', self.destino, 'huella', self.coleccion)
            self.assertIn('999 fichas', str(publicar.call_args.args[1]))
            recibir.assert_not_called()
            ejecutar.assert_not_called()

    def test_ejecucion_elige_access_y_comprueba_solo_el_destino_guardado(self):
        app = self.app('Ejecucion')
        app.var_access_path.set('otro.mdb')
        self.assertEqual(app.var_access_path.get(), 'otro.mdb')
        for nombre in ('entry_user', 'entry_pass', 'entry_host', 'entry_port', 'entry_db',
                       'entry_pass_widget', 'chk_mostrar_password_mysql'):
            self.assertFalse(hasattr(app, nombre), nombre)
        app.config['mysql']['database'] = 'otra'
        app.entry_pass = Mock()
        app.entry_db = Mock()
        with patch.object(app, '_iniciar_validacion_mysql') as iniciar:
            app.btn_comprobar_mysql.invoke()
            iniciar.assert_called_once_with(self.conexion)
        app.entry_pass.get.assert_not_called()
        app.entry_db.get.assert_not_called()
        with patch('gui_app.messagebox.askyesno') as crear, patch('gui_app.messagebox.showerror'):
            app._terminar_validacion_mysql(self.conexion, None, 'Base ausente', True)
            crear.assert_not_called()
            self.assertFalse(app._mysql_validado)
        with patch('gui_app.MySQLWriter') as writer, patch.object(app, '_publicar_ui'):
            app._validar_mysql_en_segundo_plano(self.conexion, True)
            app._validar_mysql_en_segundo_plano(dict(self.conexion, host='ajeno'), False)
            writer.return_value.ensure_database.assert_not_called()
            writer.return_value.connect.assert_not_called()
        with patch.object(app, '_ejecutar_migracion') as ejecutar, patch.object(app, '_publicar_ui'):
            app._preparar_y_ejecutar('otro.mdb', dict(self.conexion, database='ajena'), 0,
                                     True, {}, {}, None, 'usuario', self.destino, 'huella', self.coleccion)
            ejecutar.assert_not_called()

    def test_no_admin_no_cambia_base_desde_lote_ni_pide_clave(self):
        lote = self.historial.recibir('fuente.mdb', 2)
        lote = self.historial.actualizar(lote.id, estado='detenido', etapa='conversion',
            correctos=1, fichas_correctas=[1], destino=dict(self.destino, database='ajena'))
        app = self.app('Revision')
        for perfil in ('Revision', 'Aprobacion', 'Ejecucion'):
            with self.subTest(perfil=perfil):
                app.perfil_usuario = perfil
                self.assertFalse(tiene_permiso(perfil, 'administrar_destino_mysql'))
                self.assertFalse(app._politica_lote(lote)['revision'])
                self.assertFalse(app._politica_lote(lote)['reprocesar'])
                with patch('gui_app.MySQLWriter') as writer:
                    with self.assertRaises((PermissionError, ValueError)):
                        app._obtener_registros_revision(lote.id, 0, 1)
                    writer.assert_not_called()
                writer = Mock()
                writer.connect.side_effect = OperationalError(1045, 'Acceso denegado')
                with patch('gui_app.simpledialog.askstring') as pedir, self.assertRaises(OperationalError):
                    app._conectar_para_revision(writer)
                pedir.assert_not_called()
                self.assertEqual(app._destino_actual(), self.destino)

    def test_falta_configuracion_no_recurre_a_root(self):
        app = self.app('Ejecucion', {})
        self.assertEqual(app._destino_actual(), {})
        with patch('gui_app.messagebox.showwarning'), patch.object(app, '_iniciar_validacion_mysql') as validar:
            app._probar_mysql()
            validar.assert_not_called()
        with self.assertRaises(ValueError):
            app._conexion_mysql()

    def test_solo_admin_puede_guardar_destino_y_ejecutor_conserva_el_mas_reciente(self):
        with patch.dict(os.environ, PROMETEO_MYSQL_PASSWORD=self.mysql['password']):
            guardar_ajustes(self.ruta, {'mysql': self.mysql}, 'Administracion')
            nueva = dict(self.mysql, database='nuevo')
            guardar_ajustes(self.ruta, {'mysql': nueva}, 'Administracion')
            datos = {'mysql': dict(self.mysql, password='cambiada'), 'access': {'path': 'otra.mdb'}}
            guardar_ajustes(self.ruta, datos, 'Ejecucion')
            guardada = leer_configuracion(self.ruta)
            self.assertEqual(guardada['mysql'], nueva)
            self.assertEqual(guardada['access'], datos['access'])
            for perfil in ('Revision', 'Aprobacion'):
                with self.assertRaises(AccesoDenegado):
                    guardar_ajustes(self.ruta, datos, perfil)

    @unittest.skipUnless(os.name == 'nt', 'DPAPI requiere Windows')
    def test_clave_admin_sobrevive_al_reinicio_sin_texto_plano(self):
        app = self.app('Administracion')
        app._mysql_validado = True
        with patch('gui_app.messagebox.showinfo'), patch('gui_app.messagebox.showerror') as error:
            app._guardar_config()
            error.assert_not_called()
        texto = self.ruta.read_text(encoding='utf-8')
        self.assertNotIn(self.mysql['password'], texto)
        self.assertNotIn('"password"', texto)
        self.assertEqual(leer_configuracion(self.ruta)['mysql'], self.mysql)
        ejecutor = self.app('Ejecucion', leer_configuracion(self.ruta))
        with patch('gui_app.messagebox.showinfo'), patch('gui_app.messagebox.showerror') as error:
            ejecutor.var_access_path.set('copia.mdb')
            ejecutor._guardar_config()
            error.assert_not_called()
        self.assertEqual(leer_configuracion(self.ruta)['mysql'], self.mysql)
        self.assertEqual(leer_configuracion(self.ruta)['access']['path'], 'copia.mdb')
        texto = self.ruta.read_text(encoding='utf-8')
        config = json.loads(texto)
        config['mysql']['host'] = 'otro'
        self.ruta.write_text(json.dumps(config), encoding='utf-8')
        alterada = leer_configuracion(self.ruta)['mysql']
        self.assertTrue(alterada['credencial_invalida'])
        self.assertFalse(alterada['password'])
