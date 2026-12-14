import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

import bcrypt

from auth import AuthenticationService
from permissions import MATRIZ_PERMISOS, tiene_permiso


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / 'auth.db'
        self.service = AuthenticationService(str(self.database_path))
        # Se añade el rol de 'Administracion' al usuario por defecto
        self.service.create_user('admin', 'correcta-123', 'Administracion')

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_credenciales_validas_crean_una_sesion(self):
        token = self.service.authenticate('admin', 'correcta-123')
        self.assertIsNotNone(token)
        self.assertTrue(self.service.is_authenticated(token))

    def test_credenciales_invalidas_no_crean_una_sesion(self):
        self.assertIsNone(self.service.authenticate('admin', 'incorrecta'))
        self.assertIsNone(self.service.authenticate('desconocido', 'correcta-123'))

    def test_contrasena_se_guarda_como_bcrypt_coste_12_sin_texto_plano(self):
        connection = sqlite3.connect(self.database_path)
        try:
            stored_hash = connection.execute(
                'SELECT password_hash FROM users WHERE username = ?', ('admin',)
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertTrue(stored_hash.startswith('$2b$12$'))
        self.assertGreaterEqual(int(stored_hash.split('$')[2]), 12)
        self.assertNotIn('correcta-123', stored_hash)
        self.assertNotEqual(
            hashlib.sha256(b'correcta-123').hexdigest(), stored_hash
        )
        self.assertTrue(bcrypt.checkpw(b'correcta-123', stored_hash.encode('ascii')))

    def test_cerrar_sesion_revoca_la_sesion_y_bloquea_acciones_protegidas(self):
        token = self.service.authenticate('admin', 'correcta-123')
        self.service.require_authenticated(token)
        self.service.logout(token)
        self.assertFalse(self.service.is_authenticated(token))
        with self.assertRaises(PermissionError):
            self.service.require_authenticated(token)

    def test_solo_admin_puede_crear_usuarios(self):
        self.service.ensure_admin('admin-compartido')
        # Se especifica el rol al crear un usuario nuevo en la prueba
        self.service.create_user('usuario', 'usuario-123', 'Ejecucion')
        admin_token = self.service.authenticate('admin', 'admin-compartido')
        user_token = self.service.authenticate('usuario', 'usuario-123')

        self.service.require_admin(admin_token)
        with self.assertRaises(PermissionError):
            self.service.require_admin(user_token)

    def test_obtener_perfil_devuelve_rol_asignado(self):
        # Nueva prueba para validar que el token recupera el rol exacto de la base de datos
        self.service.create_user('revisor_test', 'clave-123', 'Revision')
        token = self.service.authenticate('revisor_test', 'clave-123')
        perfil = self.service.get_profile(token)
        self.assertEqual(perfil, 'Revision')
        self.assertEqual(self.service.get_username(token), 'revisor_test')

    def test_roles_anteriores_se_mapean_a_perfiles_de_minimo_privilegio(self):
        self.service.create_user('usuario_anterior', 'clave-123', 'user')
        token = self.service.authenticate('usuario_anterior', 'clave-123')

        self.assertEqual(self.service.get_profile(token), 'Ejecucion')

        token_admin = self.service.authenticate('admin', 'correcta-123')
        self.assertEqual(self.service.get_profile(token_admin), 'Administracion')

    def test_perfiles_separan_ejecucion_revision_y_aprobacion(self):
        migracion = {
            'iniciar_nueva_migracion', 'validar_access', 'validar_mysql',
            'editar_configuracion', 'iniciar_conversion', 'detener_conversion',
            'reprocesar_lote',
        }
        revision = {
            'revision_muestra', 'registrar_observacion', 'proponer_correccion',
        }
        aprobacion = {
            'aprobar_correccion', 'rechazar_correccion', 'aprobar_exportacion',
        }

        for operacion in migracion:
            with self.subTest(operacion=operacion):
                self.assertTrue(tiene_permiso('Ejecucion', operacion))
                self.assertTrue(tiene_permiso('Administracion', operacion))
                self.assertFalse(tiene_permiso('Revision', operacion))
                self.assertFalse(tiene_permiso('Aprobacion', operacion))

        for operacion in revision:
            with self.subTest(operacion=operacion):
                self.assertFalse(tiene_permiso('Ejecucion', operacion))
                for perfil in ('Revision', 'Aprobacion', 'Administracion'):
                    self.assertTrue(tiene_permiso(perfil, operacion))

        for operacion in aprobacion:
            with self.subTest(operacion=operacion):
                for perfil in ('Ejecucion', 'Revision'):
                    self.assertFalse(tiene_permiso(perfil, operacion))
                for perfil in ('Aprobacion', 'Administracion'):
                    self.assertTrue(tiene_permiso(perfil, operacion))

    def test_administracion_agrega_gestion_de_usuarios_y_aprobacion_propia(self):
        for operacion in ('gestionar_usuarios', 'aprobar_correccion_propia'):
            with self.subTest(operacion=operacion):
                for perfil in ('Ejecucion', 'Revision', 'Aprobacion'):
                    self.assertFalse(tiene_permiso(perfil, operacion))
                self.assertTrue(tiene_permiso('Administracion', operacion))

    def test_ejecucion_revision_y_aprobacion_pueden_ver_incidencias_y_reportes(self):
        for perfil in ('Ejecucion', 'Revision', 'Aprobacion', 'Administracion'):
            with self.subTest(perfil=perfil):
                self.assertTrue(tiene_permiso(perfil, 'ver_incidencias'))
                self.assertTrue(tiene_permiso(perfil, 'exportar_historial'))


if __name__ == '__main__':
    unittest.main()
