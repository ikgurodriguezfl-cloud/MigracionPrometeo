"""Configuración local y protección del destino MySQL por perfil de Windows."""
import base64
import ctypes
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from permissions import requerir_permiso, tiene_permiso


class _Blob(ctypes.Structure):
    _fields_ = [('longitud', ctypes.c_uint32), ('datos', ctypes.c_void_p)]


def _proteger_windows(datos, contexto, *, descifrar=False):
    """DPAPI de usuario. El contexto vincula la clave al destino que se autorizó."""
    entrada = ctypes.create_string_buffer(datos)
    entropia = ctypes.create_string_buffer(contexto)
    origen = _Blob(len(datos), ctypes.addressof(entrada))
    extra = _Blob(len(contexto), ctypes.addressof(entropia))
    salida = _Blob()
    api = ctypes.WinDLL('crypt32', use_last_error=True)
    operar = api.CryptUnprotectData if descifrar else api.CryptProtectData
    if not operar(ctypes.byref(origen), None, ctypes.byref(extra), None, None,
                  1, ctypes.byref(salida)):
        raise OSError('Windows no pudo procesar la credencial del destino.')
    try:
        return ctypes.string_at(salida.datos, salida.longitud)
    finally:
        ctypes.memset(salida.datos, 0, salida.longitud)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(salida.datos))


def _contexto(mysql):
    """Vincula la credencial protegida con los datos de su destino."""
    return json.dumps([mysql.get(k) for k in ('host', 'port', 'user', 'database')]).encode()


def validar_puerto(valor):
    """Normaliza el puerto y rechaza números fuera del intervalo válido."""
    try:
        puerto = int(str(valor).strip())
        if 1 <= puerto <= 65535:
            return puerto
    except ValueError:
        pass
    raise ValueError('El puerto de MySQL debe estar entre 1 y 65535.')


def _leer_archivo(ruta):
    """Lee la estructura JSON y descarta contraseñas guardadas en texto plano."""
    try:
        datos = json.loads(Path(ruta).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        datos = {}
    if not isinstance(datos, dict) or any(
        not isinstance(datos.get(k, {}), dict)
        for k in ('mysql', 'access', 'koha_branch_mapping', 'item_status_mapping')
    ):
        raise ValueError('Estructura incorrecta en config.json.')
    mysql = datos.setdefault('mysql', {})
    validar_puerto(mysql.get('port', 3306))
    mysql.pop('password', None)
    return datos


def leer_configuracion(ruta):
    """Abre la configuración y recupera la credencial de Windows o del entorno."""
    datos = _leer_archivo(ruta)
    mysql = datos['mysql']
    if 'credencial_windows' in mysql:
        try:
            cifrado = base64.b64decode(mysql.pop('credencial_windows'), validate=True)
            mysql['password'] = _proteger_windows(
                cifrado, _contexto(mysql), descifrar=True).decode('utf-8')
        except (OSError, ValueError, TypeError, AttributeError):
            # No enviar la clave de entorno a un destino modificado o de otro equipo.
            mysql['password'] = ''
            mysql['credencial_invalida'] = True
    else:
        mysql['password'] = os.environ.get('PROMETEO_MYSQL_PASSWORD', '')
    return datos


def guardar_ajustes(ruta, datos, perfil):
    """Aplica los permisos del perfil antes de persistir el destino y la preparación."""
    requerir_permiso(perfil, 'editar_configuracion')
    if tiene_permiso(perfil, 'administrar_destino_mysql'):
        mysql = dict(datos['mysql'])
        mysql['port'] = validar_puerto(mysql.get('port', 3306))
        if not all(isinstance(mysql.get(k), str) and mysql[k].strip()
                   for k in ('host', 'user', 'database')):
            raise ValueError('Indica servidor, usuario y base de datos.')
        clave = mysql.pop('password', '')
        mysql.pop('credencial_invalida', None)
        mysql.pop('credencial_windows', None)
        if clave != os.environ.get('PROMETEO_MYSQL_PASSWORD'):
            mysql['credencial_windows'] = base64.b64encode(
                _proteger_windows(clave.encode('utf-8'), _contexto(mysql))).decode('ascii')
    else:
        # No tomar el destino de los controles, del lote ni de una copia de sesión obsoleta.
        mysql = _leer_archivo(ruta)['mysql']
    guardar_configuracion(ruta, dict(datos, mysql=mysql))


def guardar_configuracion(ruta, datos):
    """Reemplaza el JSON de forma atómica y excluye la contraseña en texto plano."""
    ruta = Path(ruta)
    copia = dict(datos, mysql=dict(datos['mysql']))
    copia['mysql'].pop('password', None)
    copia['mysql']['port'] = validar_puerto(copia['mysql'].get('port', 3306))
    temporal = NamedTemporaryFile(mode='w', encoding='utf-8', dir=ruta.parent, delete=False)
    try:
        with temporal:
            json.dump(copia, temporal, ensure_ascii=False, indent=2, allow_nan=False)
            temporal.flush()
            os.fsync(temporal.fileno())
        os.replace(temporal.name, ruta)
    finally:
        Path(temporal.name).unlink(missing_ok=True)
