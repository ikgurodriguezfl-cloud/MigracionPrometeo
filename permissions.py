import logging

# El registro captura los eventos sin exponer secretos ni contraseñas
logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')

class AccesoDenegado(Exception):
    """Indica que el perfil no puede realizar la operación solicitada."""

    pass

MATRIZ_PERMISOS = {
    "iniciar_nueva_migracion": ["Ejecucion", "Administracion"],
    "validar_access": ["Ejecucion", "Administracion"],
    "validar_mysql": ["Ejecucion", "Administracion"],
    "administrar_destino_mysql": ["Administracion"],
    "editar_configuracion": ["Ejecucion", "Administracion"],
    "iniciar_conversion": ["Ejecucion", "Administracion"],
    "detener_conversion": ["Ejecucion", "Administracion"],
    "reprocesar_lote": ["Ejecucion", "Administracion"],
    # Puede rechazarse una propuesta propia; solo Administracion puede aprobar una propia.
    "revision_muestra": ["Revision", "Aprobacion", "Administracion"],
    "registrar_observacion": ["Revision", "Aprobacion", "Administracion"],
    "proponer_correccion": ["Revision", "Aprobacion", "Administracion"],
    "aprobar_correccion": ["Aprobacion", "Administracion"],
    "aprobar_correccion_propia": ["Administracion"],
    "rechazar_correccion": ["Aprobacion", "Administracion"],
    "aprobar_exportacion": ["Aprobacion", "Administracion"],
    "exportar_historial": ["Ejecucion", "Revision", "Aprobacion", "Administracion"],
    "ver_incidencias": ["Ejecucion", "Revision", "Aprobacion", "Administracion"],
    "ver_actividad": ["Ejecucion", "Aprobacion", "Administracion"],
    "gestionar_usuarios": ["Administracion"],
}


def requerir_permiso(perfil_actual: str, operacion: str):
    """Bloquea la operación cuando el perfil queda fuera de la matriz."""
    permitidos = MATRIZ_PERMISOS.get(operacion, [])
    
    if perfil_actual not in permitidos:
        logging.warning(f"Seguridad: Acción '{operacion}' denegada. Perfil evaluado: '{perfil_actual}'.")
        raise AccesoDenegado("Tu cuenta no tiene permiso para realizar esta acción. Pide ayuda al administrador.")
        
    logging.info(f"Seguridad: Operación '{operacion}' concedida al perfil '{perfil_actual}'.")
    return True


def tiene_permiso(perfil_actual: str, operacion: str) -> bool:
    """Consulta la autorización de una operación sin lanzar excepciones."""
    return perfil_actual in MATRIZ_PERMISOS.get(operacion, [])


def motivo_bloqueo_correccion(perfil, usuario, autor, aprobar):
    """La misma regla alimenta los botones y la decisión dentro de la transacción."""
    permiso = 'aprobar_correccion' if aprobar else 'rechazar_correccion'
    if not tiene_permiso(perfil, permiso):
        return 'Tu cuenta no tiene permiso para decidir sobre esta corrección.'
    if usuario == autor and aprobar:
        if tiene_permiso(perfil, 'aprobar_correccion_propia'):
            return ''
        return ('Solo el administrador puede aprobar sus propias correcciones. '
                'Pide a otra persona con permiso de aprobación que revise la tuya.')
    return ''
