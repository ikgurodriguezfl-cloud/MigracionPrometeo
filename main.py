"""Punto de entrada de la aplicación NexoMARC."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tkinter as tk
from auth import AuthenticationService
from login_screen import LoginScreen
from gui_app import MigracionApp


def crear_ventana():
    """Identifica NexoMARC en Windows y comparte el icono con los diálogos."""
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('NexoMARC.Escritorio')
    root = tk.Tk()
    if sys.platform == 'win32':
        icono = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'NexoMARC.ico')
        try:
            root.iconbitmap(default=icono)
            root.iconbitmap(icono)
        except tk.TclError:
            # Una instalación sin el recurso debe permitir iniciar sesión.
            import logging
            logging.warning('No se pudo cargar el icono de NexoMARC.')
    return root


def main():
    """Prepara la autenticación e inicia el ciclo de eventos de Tkinter."""
    root = crear_ventana()
    auth_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'auth.db')
    auth_service = AuthenticationService(auth_path)
    admin_password = os.environ.get('PROMETEO_ADMIN_PASSWORD')
    if admin_password and not auth_service.has_users():
        auth_service.ensure_admin(admin_password)

    def mostrar_login():
        """Reconstruye la pantalla de entrada al iniciar o cerrar una sesión."""
        # Limpiar todos los widgets de la ventana actual
        for widget in root.winfo_children():
            widget.destroy()

        root.title('NexoMARC | Inicio de sesión')
        LoginScreen(root, auth_service=auth_service, on_login_success=ir_a_principal)

    def ir_a_principal(session_token):
        """Abre el panel principal después de verificar el token de sesión."""
        auth_service.require_authenticated(session_token)
        # El atajo del login no debe reiniciar la aplicación al usar el panel.
        root.unbind('<Return>')
        # Limpiar todos los widgets de la ventana actual
        for widget in root.winfo_children():
            widget.destroy()

        # La aplicación principal define su geometría según la resolución disponible.
        root.title('NexoMARC | Migración Access a MARC21 (Koha)')

        # Cargar la aplicacion principal
        app = MigracionApp(
            root,
            auth_service=auth_service,
            session_token=session_token,
            on_logout=mostrar_login,
        )
        root.protocol('WM_DELETE_WINDOW', app.cerrar)

    # Mostrar pantalla de inicio de sesion
    mostrar_login()

    root.mainloop()


if __name__ == '__main__':
    main()
