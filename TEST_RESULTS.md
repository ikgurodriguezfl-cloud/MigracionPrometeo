# Resultados de pruebas de NexoMARC

Ensayo del 12 de diciembre de 2026 sobre Windows con Python 3.12, pyodbc 5.5.0, PyMARC 5.4.1, PyMySQL 1.2.4 y bcrypt 5.1.0. Se utilizaron dependencias temporales.

## Suite automatizada

```powershell
python -B -m unittest discover
```

Tras integrar Manuales y pulicion pasaron las 174 pruebas en 24,505 segundos, sin fallos ni omisiones. PROMETEO_ACCESS_PRUEBA apuntó a una copia temporal del MDB institucional. Sin esa variable se omite la prueba de cinco fichas. Durante los ensayos Tkinter emitió avisos ThemeChanged al destruir ventanas de prueba.

En MySQL temporal se repitió una ficha y su código de barras en dos colecciones. El reproceso de una conservó intacta la otra. En un ensayo separado se creó el esquema de pulicion (69121e7) con datos ficticios y se abrió con la versión integrada. Se conservaron la ficha, el ejemplar y las filas de importación y detalle de Koha sin asignarlos a una colección nueva. Los ensayos de volumen se realizaron antes de la fusión.

Las pruebas de permisos verifican que solo Administración pueda configurar el destino MySQL. Cubren el paso de conexión de Ejecución, intentos de cambiar el destino mediante lotes de otra base, protección de la contraseña con DPAPI, conservación del destino al guardar la preparación y bloqueo de conexiones sin configurar. La prueba de volumen descrita más adelante se realizó antes de este cambio de permisos.

La verificación adicional de Access confirmó 465.107 fichas, 17.564 ejemplares y un código de adquisición repetido tras normalizar espacios. Se comprobó la estructura y la integridad de las relaciones. La huella SHA-256 del respaldo original coincide con la de la copia después de las pruebas.

## Historial de gran volumen

En una base SQLite temporal se guardaron 465.107 filas sintéticas en grupos de 250 en 33,78 segundos. Tras reabrir el historial se comprobó la posición y la página del último registro en 0,047 segundos. La lectura ordenada de todas las filas tardó 1,42 segundos. La base ocupó 151.212.032 bytes. Estos tiempos corresponden al historial local y varían con el equipo y los textos de las incidencias. No estiman la duración de la conversión MARC ni la escritura en MySQL.

La exportación incremental se probó con un ZIP que cruzó el límite de 100 fichas por consulta y conservó los motivos de exclusión. Un historial truncado dejó intacta la exportación anterior. También se verificó la lectura de lotes sin detalle histórico.

Los casos nuevos cubren contraseñas y guardado atómico, identificación del respaldo, relaciones inválidas, caída de MySQL durante un lote, protección de correcciones aprobadas, consistencia de ejemplares, cancelación del acceso durante la exportación y validación de respuestas de Koha.

## Integración con motores reales

```powershell
python -B verificar_integracion.py
```

El ensayo independiente pasó con Microsoft Access ODBC y un servidor MySQL 8.0 temporal. Se emplearon una ficha y dos ejemplares ficticios. Se comprobó la creación repetida de tablas, la reversión de una transacción tras un código duplicado, la recuperación de un ejemplar, la conservación del título revisado y un segundo reproceso sin duplicados. Los archivos XML y MRC se volvieron a leer para comprobar título y códigos de barras. La primera prueba detectó la falta de edición Dewey. Se indicó edición completa en el ejemplo y se conservó la validación de la aplicación.

Se verificaron el modo estricto de MySQL y la protección de una corrección aprobada después de completar los ejemplares. Se registró una respuesta simulada de Koha. Para la recuperación consulta [la guía de implantación](ADMIN_SETUP.md).

## Ensayo del catálogo completo

El 12 de diciembre de 2026 se ejecutó `ensayo_catalogo.py` en Windows sobre una copia del MDB institucional. Se usaron las equivalencias locales, las reglas MARC del proyecto y MySQL 8.0 temporal. El script dividió el catálogo en seis rangos no solapados, con seis procesos, un historial SQLite por rango y una sola base de destino. Ejecutó el motor de migración y la exportación parcial ZIP directamente, sin intervención de la interfaz. La duración de 18 minutos y 55,4 segundos incluye la verificación y la limpieza. No es una estimación del tiempo de la interfaz.

| Comprobación | Resultado |
| --- | ---: |
| Fichas de origen | 465.107 |
| Guardadas en MySQL | 465.105 |
| Rechazadas antes del guardado | 2 |
| Guardadas con bloqueo MARC | 47 |
| Exportadas y releídas en XML | 465.058 |
| Exportadas con al menos una advertencia del validador MARC | 414.167 |
| Ejemplares de origen | 17.564 |
| Ejemplares guardados en MySQL | 17.561 |
| Campos 952 en XML | 17.559 |

La unión de los 001 exportados y las exclusiones coincidió con los identificadores de origen sin repeticiones. Se cotejaron ficha y código de adquisición de los ejemplares guardados con los de Access. Las dos fichas rechazadas por código repetido representan tres ejemplares. Otros dos corresponden a una ficha bloqueada en 008. Las 47 fichas con bloqueo se distribuyeron entre 29 sin 245$a, 11 con un valor incompatible en 008/38 y 7 con caracteres de control incompatibles con XML. La huella SHA-256 del original permaneció intacta.

El ensayo no importó datos en Koha ni utilizó el framework institucional. Hay diez ejemplares exportados de biblioteca 0 sin equivalencia confirmada. La aceptación de códigos de sucursal, tipos de material y registros con advertencias se debe comprobar en el Koha de pruebas antes del corte. Los XML y las bases temporales se eliminaron al terminar. Los resultados e identificadores locales se conservan en `ensayo_local/`, excluido del control de versiones.
