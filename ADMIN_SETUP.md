# Implantación de NexoMARC en Windows

## Preparación

1. Cierra la aplicación antes de actualizar. Conserva una copia protegida de config.json, auth.db y la carpeta %LOCALAPPDATA%\PrometeoMigrator con sus archivos JSON y SQLite. Respalda MySQL y comprueba que se pueda restaurar en un entorno separado. Guarda una copia inalterada de Access.
2. Usa un equipo y perfil de Windows designados para la migración. El historial se almacena por perfil y las cuentas en auth.db junto al programa. Dos equipos con el mismo MySQL no comparten automáticamente usuarios ni historial. Evita ejecutar dos instancias sobre el mismo historial.
3. Instala Python con Tkinter y el controlador Microsoft Access Driver (*.mdb, *.accdb) de la misma arquitectura. El ensayo se realizó con Python 3.12 y MySQL 8.0. Desde la carpeta del proyecto ejecuta en PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover
```

4. En una instalación nueva crea el administrador con el siguiente comando. En una instalación existente este comando cambia la clave del administrador. No es parte del arranque habitual.

```powershell
.\.venv\Scripts\python.exe auth_setup.py
.\.venv\Scripts\python.exe main.py
```

5. Si se usa PROMETEO_ADMIN_PASSWORD, solo se toma en cuenta al iniciar con una base de usuarios vacía. Retira esa variable después de la configuración inicial. Usa cuentas personales para operar, revisar y aprobar. Restringe el acceso de Windows a los archivos del programa y de respaldo.
6. Configura una base MySQL intermedia exclusiva para este catálogo. Nunca uses el esquema de producción de Koha como destino. Usa una cuenta dedicada con permisos de creación de tablas y de lectura y escritura en esa base. La creación de la base también requiere permiso de creación. Las tablas deben usar InnoDB.

   Si ya hay datos, prueba primero con una copia restaurada. Al conectarse, el programa puede modificar las tablas e índices para admitir colecciones. La actualización requiere permisos de ALTER TABLE. Los registros anteriores conservan un identificador de colección vacío. Antes de repetir una carga, comprueba con Administración qué registros deben pertenecer a cada colección para evitar duplicarlos. Crear una colección nueva no incorpora los registros anteriores.

   Desde Administración, crea las colecciones y asigna los usuarios correspondientes. Comprueba la colección activa antes de migrar o revisar.
7. Entra con el perfil Administración. En Conexión, valida la copia de Access, configura MySQL y pulsa «Comprobar conexión». En Preparación, pulsa «Guardar configuración». Los demás perfiles usarán el destino guardado al iniciar sesión. Si un lote pertenece a otra base, Administración debe confirmar el destino adecuado antes de que los otros perfiles lo usen.
8. Confirma con catalogación las sucursales, estados, tipos de material, edición Dewey y framework de Koha. Conserva los archivos de mapeo y reglas junto con el respaldo de la versión usada.

## Perfiles de usuario

| Perfil | Funciones principales |
| --- | --- |
| Ejecucion | Elegir y validar Access, comprobar el destino asignado, guardar la preparación, migrar, detener y reprocesar lotes del mismo destino |
| Revision | Revisar fichas, observar y proponer correcciones |
| Aprobacion | Revisar, decidir sobre propuestas y exportar. No puede aprobar sus propias propuestas |
| Administracion | Configurar el destino MySQL y sus credenciales, gestionar usuarios y ejecutar todas las operaciones, incluida la aprobación propia |

El archivo local config.json queda fuera de Git. Respalda la configuración antes de actualizar. Al guardar como administrador, Windows protege la credencial mediante DPAPI para el perfil de Windows actual. La aplicación también admite PROMETEO_MYSQL_PASSWORD cuando se proporciona desde el entorno. Si usas esa variable, mantenla disponible en cada inicio. En otro perfil o equipo vuelve a configurar el destino con Administración. Si se publicó una clave real en Git, cámbiala.

Estos permisos controlan las operaciones dentro de NexoMARC. Limita también el acceso a los archivos de configuración y credenciales en Windows. El cifrado de usuario no aísla entre sí a personas que ejecutan programas bajo la misma cuenta de Windows.

## Ensayo previo

- Para probar en Windows con un Access ficticio y un MySQL 8.0 temporal ejecuta `python verificar_integracion.py` desde el entorno virtual. Usa la instalación estándar de MySQL Server 8.0, un puerto local libre y archivos temporales. No usa config.json ni el servicio MySQL en ejecución.
- Para validar las primeras cinco fichas de una copia real, establece PROMETEO_ACCESS_PRUEBA con su ruta y ejecuta `python -m unittest -v test_nuevos_campos`. La prueba solo lee Access.
- Ejecuta un lote piloto representativo de la biblioteca sobre una base intermedia de ensayo. Incluye títulos con acentos, varios ejemplares, códigos de barras con ceros iniciales y diferentes sucursales. Comprueba los conteos y contrasta los campos 001, 008, 082, 245, 942 y 952 con el original.
- Tras la revisión, exporta XML y MRC. El ZIP parcial excluye fichas con errores. Conserva exclusiones.csv y resuelve cada exclusión. Un reproceso puede contener solo las fichas nuevas o modificadas. Evita importar dos veces el mismo 001.
- Importa primero en un Koha de pruebas. Comprueba el resultado con búsquedas, ejemplares, códigos de barras y sucursales. El módulo de conciliación requiere la lista exacta de fichas enviadas. Su prueba usa datos simulados y no hay un flujo de carga de respuestas conectado en la interfaz.
- Antes del corte definitivo comprueba que se puede restaurar la copia anterior, acuerda el período sin cambios en el catálogo y conserva los informes del piloto. Detén el despliegue si quedan discrepancias sin explicar entre Access, los archivos y Koha.

## Recuperación

- Si falla MySQL, revisa las últimas fichas confirmadas en el destino y el historial. Un corte durante la confirmación puede dejar una escritura completada sin acuse local. No repitas una importación en Koha sin cotejar los identificadores.
- Reprocesa con la misma copia y el mismo destino. Los lotes nuevos conservan el SHA-256 del archivo. En lotes antiguos solo se puede comprobar ruta y conteo, por lo que se debe verificar la copia manualmente.
- Si el archivo cambió, usa un lote nuevo. Cuando existan discrepancias de inventario, revisa las fichas indicadas. La actualización general protege las correcciones aprobadas. Los cambios en campos 952 requieren revisar otra vez la ficha antes de exportarla.
- Si el historial queda en modo de consulta, conserva los archivos originales y revisa espacio, permisos y respaldos. Para revertir, cierra NexoMARC y restaura conjuntamente la versión anterior, su configuración, auth.db, el historial y la base intermedia del mismo corte. Los cambios ya importados en Koha requieren el procedimiento de recuperación propio de Koha.
