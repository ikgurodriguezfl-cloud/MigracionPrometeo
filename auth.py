"""Autenticacion local y sesiones revocables para la aplicacion."""
import secrets
import sqlite3
from uuid import uuid4
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

import bcrypt
from avisos import AvisoUsuario


class AuthenticationService:
    """Gestiona usuarios con hashes bcrypt y tokens de sesion en memoria."""

    BCRYPT_ROUNDS = 12
    ADMIN_USERNAME = 'admin'

    def __init__(self, database_path: str):
        """Abre el almacén local de usuarios y prepara las sesiones en memoria."""
        self.database_path = Path(database_path)
        self._active_sessions = {}
        self._initialize_database()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Delimita una transacción SQLite y cierra la conexión al terminar."""
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize_database(self):
        """Crea las tablas locales y adapta instalaciones anteriores."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute(
                'CREATE TABLE IF NOT EXISTS colecciones (id TEXT PRIMARY KEY NOT NULL, '
                "numero TEXT NOT NULL UNIQUE CHECK(numero <> '' AND numero NOT GLOB '*[^0-9]*' "
                "AND (numero = '0' OR numero NOT LIKE '0%')))"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            columns = {
                row['name'] for row in connection.execute('PRAGMA table_info(users)')
            }
            if 'role' not in columns:
                connection.execute(
                    "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'"
                )

            if 'coleccion_id' not in columns:
                connection.execute('ALTER TABLE users ADD COLUMN coleccion_id TEXT REFERENCES colecciones(id)')

    @staticmethod
    def _numero(numero):
        """Normaliza y valida el número visible de la colección."""
        numero = str(numero).strip()
        if not numero.isascii() or not numero.isdecimal():
            raise AvisoUsuario('Escribe el número de colección usando solo dígitos.')
        return numero.lstrip('0') or '0'

    def guardar_coleccion(self, token, numero, coleccion_id=None):
        """Crea o cambia el número de una colección con permiso de administración."""
        self.require_admin(token)
        numero = self._numero(numero)
        try:
            with self._connect() as db:
                if coleccion_id is None:
                    coleccion_id = uuid4().hex
                    db.execute('INSERT INTO colecciones (id, numero) VALUES (?, ?)', (coleccion_id, numero))
                elif not db.execute('UPDATE colecciones SET numero=? WHERE id=?', (numero, coleccion_id)).rowcount:
                    raise AvisoUsuario('Selecciona una colección registrada.')
        except sqlite3.IntegrityError as exc:
            raise AvisoUsuario('Ese número de colección ya está registrado.') from exc
        return coleccion_id

    def listar_colecciones(self, token):
        """Devuelve el catálogo de colecciones para administración."""
        self.require_admin(token)
        with self._connect() as db:
            return [dict(row) for row in db.execute('SELECT id, numero FROM colecciones ORDER BY length(numero), numero')]

    def colecciones_disponibles_conexion(self, token):
        """Filtra las colecciones que la sesión puede seleccionar."""
        usuario = self.get_username(token)
        with self._connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT c.id, c.numero FROM colecciones c JOIN users u ON u.username=? '
                'WHERE c.id=u.coleccion_id OR (u.coleccion_id IS NULL AND ?) '
                'ORDER BY length(c.numero), c.numero', (usuario, self.is_admin(token)))]

    def usuarios_colecciones(self, token):
        """Lista los usuarios con el número de su colección asignada."""
        self.require_admin(token)
        with self._connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT u.username, u.role, c.numero FROM users u LEFT JOIN colecciones c ON c.id=u.coleccion_id '
                'ORDER BY u.username COLLATE NOCASE')]

    def asignar_coleccion(self, token, usuario, coleccion_id):
        """Actualiza la colección asignada a una cuenta."""
        self.require_admin(token)
        with self._connect() as db:
            if not db.execute('SELECT 1 FROM colecciones WHERE id=?', (coleccion_id,)).fetchone():
                raise AvisoUsuario('Selecciona una colección registrada.')
            if not db.execute('UPDATE users SET coleccion_id=? WHERE username=?', (coleccion_id, usuario)).rowcount:
                raise AvisoUsuario('Selecciona una cuenta registrada.')

    def coleccion_conexion(self, token, guardada=None, *, numero=None):
        """La asignación vigente prevalece sobre cualquier preferencia guardada."""
        with self._connect() as db:
            return self._resolver_coleccion(db, token, guardada, numero)

    @contextmanager
    def guardar_conexion_coleccion(self, token, numero):
        """Serializa el guardado de la configuración compartida y los cambios de asignación."""
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            yield self._resolver_coleccion(db, token, None, numero)

    def _resolver_coleccion(self, db, token, guardada, numero):
        """Da prioridad a la colección asignada y limita la selección libre al administrador."""
        usuario = self.get_username(token)
        asignada = db.execute('SELECT c.id, c.numero FROM users u JOIN colecciones c ON c.id=u.coleccion_id '
                              'WHERE u.username=?', (usuario,)).fetchone()
        if asignada:
            if numero is not None and asignada['numero'] != self._numero(numero):
                raise AvisoUsuario('El número debe coincidir con la colección asignada a tu cuenta.')
            return dict(asignada)
        if not self.is_admin(token):
            if numero is not None:
                raise AvisoUsuario('Pide al administrador que asigne una colección a tu cuenta.')
            return None
        if numero is None:
            fila = db.execute('SELECT id, numero FROM colecciones WHERE id=?', (guardada,)).fetchone()
            return dict(fila) if fila else None
        if not str(numero).strip():
            raise AvisoUsuario('Selecciona una colección en Conexión.')
        fila = db.execute('SELECT id, numero FROM colecciones WHERE numero=?', (self._numero(numero),)).fetchone()
        if not fila:
            raise AvisoUsuario('Registra primero esa colección en Usuarios.')
        return dict(fila)

    def create_user(self, username: str, password: str, role: str = 'Ejecucion', *, coleccion_id=None):
        """Valida el perfil y guarda una cuenta con su contraseña como hash bcrypt."""
        username = username.strip()
        # Se amplía la validación para aceptar los perfiles definidos en la matriz
        if not username or not password or role not in ('Ejecucion', 'Revision', 'Aprobacion', 'Administracion', 'admin', 'user'):
            raise ValueError('El usuario, la contrasena y un rol valido son obligatorios.')
        
        password_hash = bcrypt.hashpw(
            password.encode('utf-8'),
            bcrypt.gensalt(rounds=self.BCRYPT_ROUNDS),
        ).decode('ascii')
        
        with self._connect() as connection:
            connection.execute(
                'INSERT INTO users (username, password_hash, role, coleccion_id) VALUES (?, ?, ?, ?)',
                (username, password_hash, role, coleccion_id),
            )

    def get_profile(self, token: str) -> str:
        """Devuelve el perfil asociado al token de sesión actual."""
        self.require_authenticated(token)
        rol_actual = self._active_sessions[token].get('role', 'Ejecucion')
        return {
            'admin': 'Administracion',
            'user': 'Ejecucion',
        }.get(rol_actual, rol_actual)

    def get_username(self, token: str) -> str:
        """Identifica al titular de la sesión autenticada."""
        self.require_authenticated(token)
        return self._active_sessions[token]['username']

    def ensure_admin(self, password: str):
        """Crea o actualiza la cuenta admin compartida del entorno."""
        if not password:
            raise ValueError('Configure PROMETEO_ADMIN_PASSWORD para crear el administrador.')
        password_hash = bcrypt.hashpw(
            password.encode('utf-8'),
            bcrypt.gensalt(rounds=self.BCRYPT_ROUNDS),
        ).decode('ascii')
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')
                ON CONFLICT(username) DO UPDATE SET password_hash = excluded.password_hash,
                                                    role = 'admin'
                """,
                (self.ADMIN_USERNAME, password_hash),
            )

    def authenticate(self, username: str, password: str) -> Optional[str]:
        """Comprueba las credenciales y emite un token de sesión si son válidas."""
        with self._connect() as connection:
            row = connection.execute(
                'SELECT password_hash, role FROM users WHERE username = ?',
                (username.strip(),),
            ).fetchone()
        if row is None:
            return None
        try:
            valid = bcrypt.checkpw(
                password.encode('utf-8'), row['password_hash'].encode('ascii')
            )
        except (ValueError, UnicodeEncodeError):
            valid = False
        if not valid:
            return None
        token = secrets.token_urlsafe(32)
        self._active_sessions[token] = {
            'username': username.strip(),
            'role': row['role'],
        }
        return token

    def is_authenticated(self, token: str) -> bool:
        """Comprueba si el token sigue asociado a una sesión activa."""
        return bool(token and token in self._active_sessions)

    def require_authenticated(self, token: str):
        """Rechaza operaciones sin un token de sesión activo."""
        if not self.is_authenticated(token):
            raise PermissionError('La sesion no es valida o ha sido cerrada.')

    def is_admin(self, token: str) -> bool:
        """Comprueba si la sesión corresponde a Administración."""
        return bool(
            token
            and self._active_sessions.get(token, {}).get('role') in ('admin', 'Administracion')
        )

    def require_admin(self, token: str):
        """Restringe la operación al perfil de Administración."""
        self.require_authenticated(token)
        if not self.is_admin(token):
            raise PermissionError('Solo el administrador puede crear usuarios.')

    def logout(self, token: str):
        """Retira el token de la lista de sesiones activas."""
        self._active_sessions.pop(token, None)

    def has_users(self) -> bool:
        """Indica si el almacén local ya contiene cuentas."""
        with self._connect() as connection:
            row = connection.execute('SELECT 1 FROM users LIMIT 1').fetchone()
        return row is not None
