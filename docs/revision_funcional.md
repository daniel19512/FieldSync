# Revisión funcional de FieldSync

**7 de diciembre de 2026 · WSLg · posterior a la fase 6**

La revisión combinó acciones automatizadas sobre controles y diálogos reales de Tkinter y CustomTkinter, inspección visual de las capturas y consultas directas a SQLite y PostgreSQL. Las desconexiones se produjeron deteniendo el contenedor PostgreSQL de FieldSync. La inyección de un fallo transaccional se limitó a una SQLite de prueba.

## Estado inicial y aislamiento

`data/revision_manual.db` contenía dos técnicos activos (Carlos Martínez López. y Laura Gómez) y uno dado de baja (Andrés Rodríguez). Los equipos activos eran BOM-001, Bomba centrífuga, en Finca La Esperanza, Caldas, y MOT-001, Motor eléctrico, en Planta de procesamiento, zona 2. COM-001, Compresor industrial, figuraba dado de baja. Había cero inspecciones, cero fotografías, diez operaciones pendientes y cero conflictos. El contenedor de FieldSync estaba detenido. El punto final del nombre de Carlos corresponde al dato almacenado.

La copia A se obtuvo con `sqlite3.Connection.backup()` desde una conexión de solo lectura, compatible con WAL. B empezó con un archivo SQLite independiente y vacío. Los clientes usaron el socket Unix y un `search_path` con un único esquema de revisión. Se usaron archivos y un esquema independientes para la colisión de inventario. La comprobación de relaciones con padres dados de baja usó una copia adicional que permaneció sin conexión.

El modelo dispone de resultado técnico y de observaciones. En las tres inspecciones principales, diagnóstico y observaciones se escribieron juntos en el campo **Observaciones**, separados por un salto de línea.

## Matriz de resultados

| ID | Módulo | Escenario | Estado inicial | Acción | Resultado esperado | Resultado obtenido | Estado | Evidencia | Corrección |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| IN-01 | Datos de partida | Copia consistente | SQLite manual en WAL, servidor detenido | Abrir en solo lectura y ejecutar backup | Preservar original y reproducir datos y cola | 2 técnicos y 2 equipos activos, una baja de cada entidad, 0 visitas/fotos y 10 pendientes | Aprobada | Consultas SQLite y SHA-256 del original | — |
| IN-02 | Inspecciones | Formulario modal y selectores | A offline y sin visitas | Abrir, cancelar y cerrar por el gestor de ventanas | Campos visibles, modalidad y solo padres activos | Carlos y Laura, BOM-001 y MOT-001 disponibles, grab liberado en ambos cierres | Aprobada | [Formulario](../capturas/revision_funcional/03-formulario-inspeccion.png) | Se conservó BUG-001 |
| IN-03 | Inspecciones | Validaciones y borrador | A con 10 pendientes | Guardar con fecha vacía, imposible o texto, y cancelar un borrador | Informar el error y conservar los datos sin escribir | Los cuadros nativos informaron el formato esperado. Técnico, equipo y resultado son selectores cerrados con valor válido inicial. Cola en 10 | Aprobada | Diálogos reales y consultas SQLite | — |
| IN-04 | Inspecciones y resumen | Tres altas y estadísticas | A con 0 visitas | Crear tres visitas fechadas, abrir Resumen y entrar por Ver inspecciones | FK correctas, un registro por resultado y 13 pendientes | Coinciden UUID y relaciones; el resumen mostró 2 técnicos, 2 equipos, 3 visitas y 13 pendientes | Aprobada | [Resumen](../capturas/revision_funcional/01-dashboard.png), [listado](../capturas/revision_funcional/02-inspecciones.png) | — |
| IN-05 | Inspecciones | Detalle, filtros, edición, baja | Tres visitas activas | Abrir detalles, combinar filtros, restablecerlos, abrir historial por equipo, editar y dar de baja una cuarta visita | BOM-001 muestra 2, MOT-001 muestra 1; UUID conservado y baja recuperable | Filtros y consulta vacía correctos, 3 visitas activas y 1 histórica, 16 pendientes | Aprobada | Controles WSLg y consultas SQLite | — |
| IN-06 | Inspecciones | Historial con padres de baja | Copia auxiliar con las visitas registradas | Dar de baja al técnico y equipo de una visita y abrir su detalle | El detalle conserva las referencias y las altas excluyen esos padres | El detalle mostró Carlos y BOM-001; sus identificadores permanecieron asociados | Aprobada | JOIN sobre copia auxiliar y formulario WSLg | — |
| FO-01 | Evidencias | Adjuntos y archivo original movido | 3 visitas activas y 16 pendientes | Adjuntar JPEG, PNG y JPEG con el selector, renombrar solo el JPEG original y reabrirlo | Nombre, MIME, tamaño y contenido correctos, cola de metadatos | 3 BLOB, 19 pendientes, 3 JSON pequeños y SHA-256 del archivo coincidente al reabrir | Aprobada | [Foto desde SQLite](../capturas/revision_funcional/04-foto-desde-sqlite.png) y SHA-256 | — |
| FO-02 | Evidencias | Formatos, corrupción, límites y padre inválido | 3 evidencias y 19 pendientes | Seleccionar archivos vacíos, texto, JPEG y PNG truncados, PNG con CRC inválido y archivos de 5 000 000 y 5 000 001 bytes; intentar adjuntar sin visita y con visita de baja | Rechazar entradas inválidas sin escribir y aceptar el límite exacto | Rechazos sin incrementar la cola. Exactamente 5 000 000 bytes aceptados. La prueba específica del servicio rechazó MIME declarado incompatible | Aprobada | Selector nativo, consultas SQLite y Pytest | BUG-002 |
| FO-03 | Evidencias | Sustitución atómica y baja | 4 evidencias y 20 pendientes | Inyectar fallo al encolar la baja, repetir sin el fallo, previsualizar y dar de baja una foto temporal | Revertir la sustitución fallida y generar un UUID nuevo en el reintento | Cero cambios en el fallo. Se conservó el BLOB anterior, se creó otro UUID y quedó la baja temporal consultable. 24 pendientes | Aprobada | Trigger temporal, diálogos y consulta SQLite | — |
| OF-01 | Operación local | Navegación y diagnóstico | Contenedor detenido | Recorrer las ocho pantallas y abrir un intento fallido del historial | Interfaz operativa y motivo visible | Las pantallas respondieron y el historial mostró PostgreSQL inaccesible | Aprobada | [Cola offline](../capturas/revision_funcional/05-cola-sin-conexion.png) | — |
| OF-02 | Persistencia | Reinicio offline | Copia A con 24 operaciones | Cerrar, reabrir y visualizar foto | Persistir sin duplicar ni encolar | 24 pendientes, 4 visitas, 6 evidencias y foto disponible al volver a abrir | Aprobada | Consultas antes y después y cierre del hilo | — |
| SI-01 | Sincronización | Convergencia inicial | A con 24 pendientes, B vacía | Arrancar el contenedor y esperar los trabajadores | Copiar cuatro tablas sin generar cola en B | 3 técnicos, 3 equipos, 4 visitas y 6 evidencias idénticas en A, B y PostgreSQL | Aprobada | Consultas con todas las columnas y SHA-256 | — |
| SI-02 | Sincronización | Indicadores, dependencias y bajas | Esquema central vacío al inicio | Abrir clientes con SQLite independientes y dejar trabajar la sincronización automática | Indicador disponible, último éxito y envíos ordenados | 24 recibos, cero pendientes, una inspección y dos fotos de baja propagadas, fotografías BYTEA | Aprobada | [Instancia A](../capturas/revision_funcional/06a-instancia-A.png), [instancia B](../capturas/revision_funcional/06b-instancia-B.png) | — |
| SI-03 | Sincronización | Retorno B → A | Clientes convergentes | Desde B editar MOT-001, registrar visita y adjuntar foto | A y PostgreSQL reciben los tres cambios | 5 visitas, 7 evidencias y mismo contenido en las tres bases | Aprobada | Consultas de tablas completas y hashes | — |
| EX-01 | Experiencia de usuario | Selección y borrador durante descargas | A editaba MOT-001 | Dejar abierto el formulario mientras B sincronizaba | Retener selección y texto sin guardar | La ventana conservó el borrador y la tabla mantuvo el UUID seleccionado | Aprobada | Controles WSLg y descarga confirmada | — |
| SI-04 | Sincronización | Botón manual e idempotencia | Cola vacía en ambos clientes | Solicitar tres ciclos, intentar un doble accionamiento y navegar | Deshabilitar mientras trabaja, reactivar al terminar, conservar conteos | El control recuperó su estado, la interfaz respondió y no aparecieron ciclos simultáneos ni recibos adicionales | Aprobada | Estado del botón, SQLite y conteo de recibos | — |
| SI-05 | Sincronización | Convergencia tras un corte real | A y B sincronizados | Detener el contenedor, escribir en ambos clientes y reiniciar el contenedor | Recibir ambos cambios sin pérdidas ni duplicados | Las cuatro tablas convergieron con 6 inspecciones y 8 fotos | Aprobada | Consultas de tablas completas y hashes | — |
| SI-06 | Sincronización | Colas durante el segundo corte | Contenedor detenido y ambos indicadores offline | Crear visita y foto en A, editar equipo en B y observar la reconexión | Cola 2 en A y 1 en B; ambas se vacían automáticamente | Conteos 2/1 observados, seguidos de 0/0; la visita llegó a B y la edición de B llegó a A | Aprobada | [Sincronización completada](../capturas/revision_funcional/07-sincronizacion-completada.png) | — |
| CO-01 | Conflictos | Dos ediciones de BOM-001 | Ambos clientes con la misma versión | Editar durante un corte y hacer sincronizar A antes que B | Preservar ubicación local y central, reportar versiones | Sector sur quedó en B y sector norte en central, con versión base 1 y central 2 | Aprobada | [Conflicto de versión](../capturas/revision_funcional/08-conflicto-version.png) | — |
| CO-02 | Conflictos | Comparación con servidor apagado | B con conflicto persistido | Detener PostgreSQL y solicitar comparación | Mostrar los datos locales e indicar indisponibilidad | El detalle mostró PostgreSQL inaccesible y reservó las acciones de resolución | Aprobada | Cuadro de conflicto real con el servidor detenido | — |
| CO-03 | Conflictos | Conservar copia local | B tiene el sector sur en conflicto | Confirmar en el diálogo y dejar ejecutar el trabajador | Nueva operación, base 2, convergencia y auditoría | UUID de operación nuevo y base 2 comprobados antes del envío. Ambas réplicas y central quedaron en sector sur | Aprobada | Cola anterior y nueva, tablas completas e historial | — |
| CO-04 | Conflictos | Adoptar copia central | Segundo conflicto sobre BOM-001 | Cancelar una vez, confirmar luego y filtrar Resoluciones | Cancelar conserva el conflicto; confirmar aplica central y retira la cola del registro | La ubicación elegida por A llegó a B, quedaron cero pendientes y dos resoluciones en el historial | Aprobada | [Resoluciones](../capturas/revision_funcional/09-resoluciones.png), consultas de las tres bases | — |
| HI-01 | Historial | Ciclos, errores y auditoría | Convergencia posterior a ambos conflictos | Consultar el historial y el detalle | Presentar fechas, envíos, descargas, desconexión y decisiones | Se observó cada tipo de evento y el diagnóstico visible de conexión. Las filas revisadas carecían de DSN, contraseñas y trazas | Aprobada | [Historial A](../capturas/revision_funcional/10-historial.png), [historial B](../capturas/revision_funcional/11-historial-B.png) | — |
| HI-02 | Persistencia | Cierre y reapertura de ambos clientes | Tablas centrales y locales equivalentes | Cerrar las dos ventanas, reabrir, consultar foto e historial | Persistir datos y cola vacía; cerrar los hilos | Cuatro tablas completas idénticas, 8 fotografías con hash coincidente, dos resoluciones y cierre sin errores observados | Aprobada | Hashes finales, consultas y salida de ambos procesos | — |
| CO-05 | Conflictos | Colisión de código de inventario aislada | Otro esquema y dos SQLite nuevas | Crear DUP-901 con UUID distintos y agregar un técnico independiente | Preservar colisión sin resolverla y continuar con el técnico | Los UUID y nombres quedaron distintos, el conflicto siguió visible y el técnico independiente se confirmó | Aprobada | [Colisión](../capturas/revision_funcional/12-conflicto-unicidad.png), PostgreSQL y SQLite | — |
| EX-02 | Experiencia de usuario | Tamaño mínimo y desplazamiento | Copia auxiliar sin red | Reducir a 940 × 640, recorrer vistas, abrir un formulario y desplazar la tabla | Controles accesibles y regreso al tamaño normal | Las ocho vistas mantuvieron visibles los controles y la tabla permitió desplazarse hasta el extremo | Aprobada | [Ventana en tamaño mínimo](../capturas/revision_funcional/13-inspecciones-ventana-minima.png) | — |

## Errores y observaciones

- **BUG-002 · PNG con CRC inválido admitido como adjunto.** La carga para la vista previa decodificaba los píxeles, pero Pillow podía omitir la comprobación del CRC de un bloque IDAT. El adjunto ahora verifica la estructura del archivo con Pillow y también comprueba que pueda decodificarse antes de permitir que se guarde. La vista previa de fotografías existentes conserva su ruta habitual. Se añadió [una regresión específica](../tests/test_gui.py) y se comprobó el rechazo desde el selector nativo sin crear evidencia ni operación pendiente.
- Como mejoras de presentación, ampliar la columna de UUID y la de intentos en la cola, identificar mejor los filtros activos y hacer más visible cuándo una acción requiere seleccionar una fila. Las capturas muestran truncamiento de texto en algunas celdas estrechas, aunque las tablas tienen desplazamiento horizontal.
- La colisión de códigos entre identidades distintas conserva el conflicto para revisión. La publicación TCP de Docker hacia WSL y la auditoría integral corresponden a la fase 7.

## Comparación final de datos

Se compararon todas las columnas de negocio en A, B y PostgreSQL, ordenadas por UUID y usando los tipos compartidos de SQLAlchemy para normalizar las representaciones de UUID, fechas y valores binarios. La comparación incluyó relaciones, versiones, marcas de baja, metadatos y contenido. Los conteos finales fueron **3 técnicos, 3 equipos, 6 inspecciones y 8 evidencias**, con cero operaciones pendientes y cero conflictos en ambos clientes del recorrido principal.

| Evidencia | SHA-256 del contenido idéntico en ambas SQLite y PostgreSQL |
| --- | --- |
| bomba.jpg | `5bf4dd0c07e9d13e5a166ff75c6da594ffd06955ce1c6e2a2c154363ca6ba6cb` |
| motor.png | `05a0194c4b31047eb7d2bc2961ddf9a3679da301a5679641bbb2e6cc2b14192f` |
| sello.jpg | `26dca89369a91eb38646e6b0bdd36d81dbf50082e75ef081212b7c13764d92ab` |
| sustituta.png | `eddc4a5577bbd2b455e61a32c09e6ef97e93ce96197b4d2dc774a3c3d8aed5dd` |
| temporal.jpg | `b3acbfe3d13557b38520da63cf1518ebed6ab44b515cf2959bd85cd138cb7074` |
| exacta.jpg | `39f4bd020918c733ea7ece1d1b5c799b50837564683da160aaaf10bc805d5893` |
| retorno.png | `57f44de67c2cb2e9667c2e31aab32df1f566f44a3777dffe1e862d1adecc5f85` |
| corte.jpg | `6c9743b7dadd7143998818c518d6ce1aff650d1a847fd1da22a9493c1359aa57` |

## Reproducción

Desde la raíz del proyecto, prepara dos rutas independientes y copia la base con el respaldo nativo. Ejecuta las instancias en una terminal WSL con WSLg.

```bash
export FIELDSYNC_REVISION="$(mktemp -d /tmp/fieldsync-revision.XXXXXX)"
export FIELDSYNC_ESQUEMA="fieldsync_revision_$(.venv/bin/python -c 'from uuid import uuid4; print(uuid4().hex)')"
export PGOPTIONS="-c search_path=$FIELDSYNC_ESQUEMA"

.venv/bin/python - <<'PY'
import os
import sqlite3
from pathlib import Path

origen = Path("data/revision_manual.db").resolve().as_uri() + "?mode=ro"
destino = Path(os.environ["FIELDSYNC_REVISION"]) / "cliente_a.db"
with sqlite3.connect(origen, uri=True) as fuente, sqlite3.connect(destino) as copia:
    fuente.backup(copia)
PY

docker compose stop postgres
SQLITE_PATH="$FIELDSYNC_REVISION/cliente_a.db" .venv/bin/python -m fieldsync gui &
```

Repite las filas IN, FO y OF con los datos de la revisión. Para el intercambio, levanta el mismo servicio y crea el esquema antes de abrir B. El valor de `PGOPTIONS` ya limita A al nuevo esquema.

```bash
docker compose start postgres
# Espera a que .venv/bin/python -m fieldsync postgres verificar termine correctamente.
.venv/bin/python - <<'PY'
from os import environ
from sqlalchemy.schema import CreateSchema
from fieldsync.persistencia import crear_motor_postgres, inicializar_postgres

motor = crear_motor_postgres()
try:
    with motor.begin() as conexion:
        conexion.execute(CreateSchema(environ["FIELDSYNC_ESQUEMA"]))
    inicializar_postgres(motor)
finally:
    motor.dispose()
PY
SQLITE_PATH="$FIELDSYNC_REVISION/cliente_b.db" .venv/bin/python -m fieldsync gui &
```

En las filas SI, CO e HI usa solo estas instancias y el servicio del proyecto. Para la colisión crea otro esquema y dos archivos nuevos con el mismo procedimiento, omitiendo el respaldo. Cierra las ventanas antes de cambiar el esquema de la terminal. Para repetir las pruebas automatizadas, con el contenedor accesible por socket Unix, ejecuta:

```bash
.venv/bin/python -m pytest -q tests/test_gui.py
FIELDSYNC_TEST_POSTGRES=1 FIELDSYNC_TEST_CORTE_REAL=1 .venv/bin/python -m pytest -q
```

## Cierre

- **Matriz funcional** — 26 aprobadas, 0 fallidas y 0 sin ejecutar tras la corrección. Las validaciones de interfaz se hicieron con automatización de los controles reales en WSLg.
- **Pytest** — El subconjunto de servicios de fotos, sustitución y filtros aprobó 7 pruebas. La única regresión completa al cierre, con PostgreSQL y corte real habilitados, registró **79 aprobadas, 0 fallidas y 0 omitidas**.
- **Estado final** — El contenedor de FieldSync quedó detenido, como al inicio. Las bases `cliente_a.db` y `cliente_b.db` quedaron convergentes en `/tmp/fieldsync-revision-2ra82w2e/`. Ahí quedaron también las SQLite auxiliares. Se conservaron los esquemas `fieldsync_revision_2ra82w2e` y `fieldsync_revision_2ra82w2e_unicidad`. La SQLite B del escenario de unicidad conservó un conflicto pendiente, tal como se esperaba. El SHA-256 de `data/revision_manual.db` antes y después fue `34feea8043e7ada79e6a2cfe7bd579bfc04e7a5aff140055e6822b85a3cd6a5c`.
- **Evaluación** — Los resultados permiten iniciar la fase 7 de integración y validación final. La validación de publicación TCP y la auditoría técnica quedan en esa fase.
