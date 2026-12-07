# FieldSync

FieldSync es un proyecto de aplicación de escritorio para gestionar inspecciones técnicas de equipos industriales en lugares con conectividad limitada. Se desarrolla para la asignatura Bases de Datos II de la Universidad Nacional de Colombia, en la temática A sobre bases de datos incrustadas y bases de datos en servidor.

## Problemática

Los técnicos de campo necesitan consultar equipos, registrar inspecciones y adjuntar evidencias fotográficas aunque no tengan Internet. La información capturada durante una visita debe quedar disponible en el equipo local y llegar a una base central cuando se recupere la conectividad con el servidor. La aplicación también debe incorporar los cambios recibidos desde esa base.

## Objetivo general

Diseñar e implementar una aplicación de escritorio *offline-first* que permita gestionar equipos, inspecciones y evidencias fotográficas con SQLite y sincronice los cambios de forma automática y bidireccional con PostgreSQL, incluso cuando la conexión sea intermitente.

## Tecnologías

| Tecnología | Uso previsto |
| --- | --- |
| Python 3.12 y CustomTkinter | Aplicación de escritorio e interfaz gráfica. |
| SQLAlchemy 2.x y Psycopg | Acceso a ambas bases mediante SQLAlchemy y conexión con PostgreSQL mediante Psycopg. |
| SQLite | Persistencia incrustada y cola de operaciones pendientes. |
| PostgreSQL y Docker Compose | Base central. PostgreSQL será el único componente en Docker. |
| `threading` | Sincronización en segundo plano. |
| UUID | Identificadores que se pueden generar sin consultar el servidor. |
| `python-dotenv` | Carga de configuración de entorno. |
| Pytest | Pruebas automatizadas. |
| Git, GitHub, VS Code y WSL Ubuntu | Control de versiones y entorno de desarrollo. |

## Estado de desarrollo

FieldSync cuenta con una interfaz de escritorio para consultar estadísticas locales y gestionar técnicos, equipos, inspecciones y fotografías. Las escrituras se guardan en SQLite junto con sus operaciones de sincronización pendientes. Al abrir la interfaz, el trabajador envía y descarga cambios en segundo plano. Las pantallas de sincronización, conflictos e historial muestran los resultados registrados en SQLite.

## Preparación en WSL Ubuntu

Desde la raíz del repositorio, usa Ubuntu 24.04 en WSL 2 con Python 3.12, los paquetes de Ubuntu `python3.12-venv` y `python3-tk`, y WSLg o una pantalla X11 accesible. Para la base central necesitas Docker Desktop en marcha, integración habilitada para tu distribución de WSL y el comando `docker compose`. Verifica con `docker version` que aparezca el servidor y con `docker compose version` que esté disponible Compose. En una instalación nueva crea el entorno con `python3.12 -m venv .venv`. En una instalación existente utiliza su entorno.

```bash
.venv/bin/python -m pip install -r requirements.txt
if [ ! -f .env ]; then
    (umask 077; cp .env.example .env)
fi
```

Para usar PostgreSQL, define en `.env` una contraseña local en `POSTGRES_PASSWORD` antes de iniciar el servicio. Este archivo está excluido de Git. La plantilla incluye el usuario y la base de desarrollo `fieldsync`. Las variables del entorno del proceso tienen prioridad sobre las del archivo.

### Interfaz gráfica

Desde una sesión de WSL con WSLg disponible, comprueba Tkinter y abre FieldSync.

```bash
.venv/bin/python -m tkinter
.venv/bin/python -m fieldsync gui
```

Cierra la ventana de prueba de Tkinter antes de abrir FieldSync. `requirements.txt` fija las versiones de CustomTkinter para los controles y Pillow para validar y previsualizar fotos. CustomTkinter copia sus fuentes a `~/.fonts` al importar. Si la terminal reporta un problema de permisos o acceso a `DISPLAY`, abre el programa desde una terminal WSL normal con acceso a WSLg.

La ventana identifica el archivo SQLite activo y muestra la última conectividad observada con PostgreSQL, el número de pendientes y el estado del ciclo. **Resumen** consulta estadísticas de SQLite. **Técnicos**, **Equipos** e **Inspecciones** permiten registrar, buscar, editar y dar de baja registros. **Evidencias** permite adjuntar, sustituir y abrir fotos JPEG o PNG de hasta 5 MB. **Sincronización** muestra la cola y permite solicitar un ciclo manual. **Conflictos** compara las copias y **Historial** permite consultar los ciclos y las resoluciones registradas.

### Demostración gráfica con dos instancias

Inicia PostgreSQL con `docker compose up -d --wait postgres` y crea un esquema de demostración aislado. Así la práctica usa dos archivos SQLite nuevos y sus cambios llegan al mismo esquema central aislado. Ejecuta el bloque desde la raíz del proyecto, en la terminal que usarás para iniciar ambas instancias.

```bash
directorio_demo=$(mktemp -d /tmp/fieldsync-demo.XXXXXX)
export FIELDSYNC_ESQUEMA="fieldsync_demo_$(.venv/bin/python -c 'from uuid import uuid4; print(uuid4().hex)')"
export PGOPTIONS="-c search_path=$FIELDSYNC_ESQUEMA"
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
SQLITE_PATH="$directorio_demo/brigada_a.db" .venv/bin/python -m fieldsync sqlite demostracion
```

Para mostrar el inicio sin conexión, detén el servicio `postgres` de FieldSync antes de abrir las ventanas. El proyecto conserva el volumen del contenedor.

```bash
docker compose stop postgres
SQLITE_PATH="$directorio_demo/brigada_a.db" .venv/bin/python -m fieldsync gui &
SQLITE_PATH="$directorio_demo/brigada_b.db" .venv/bin/python -m fieldsync gui &
```

1. Espera el indicador **PostgreSQL sin conexión**. En la brigada A, consulta los datos de demostración, registra una inspección, adjunta una foto y revisa la cola en **Sincronización**. Puedes cerrar y volver a abrir A con la misma ruta para comprobar que la foto y los pendientes se conservan.
2. Ejecuta `docker compose start postgres`. Espera a que el indicador cambie a **PostgreSQL disponible** y la cola de A se vacíe. En B, abre la inspección y su foto. Comprueba los ciclos en **Historial**.
3. Para demostrar un conflicto, detén el servicio, edita la ubicación del mismo equipo de forma distinta en A y B y cierra B. Arranca el servicio, espera la confirmación de A y vuelve a abrir B con su misma ruta. En **Conflictos**, selecciona la operación y pulsa **Comparar copias**. **Conservar copia local** reenvía la edición de B sobre la versión central revisada. **Adoptar copia central** pide confirmar el descarte de las operaciones pendientes de ese registro. Verifica la convergencia en ambas ventanas y consulta **Historial → Resoluciones**.

Una colisión de código de inventario entre dos UUID distintos queda pendiente de decisión. Para volver al esquema habitual desde esta terminal, ejecuta `unset PGOPTIONS FIELDSYNC_ESQUEMA` después de cerrar las instancias de demostración.

Las [capturas de la fase 6](capturas/fase6/) muestran el resumen, una búsqueda de inspecciones sin conexión, una foto recuperada desde SQLite y la comparación de un conflicto, con datos sintéticos.

### SQLite local

```bash
.venv/bin/python -m fieldsync sqlite inicializar
.venv/bin/python -m fieldsync sqlite verificar
.venv/bin/python -m fieldsync sqlite tablas
```

La ruta predeterminada es `data/fieldsync.db`. `SQLITE_PATH` acepta rutas absolutas o relativas a la raíz del proyecto. Para preparar otra instalación local, ejecuta, por ejemplo, `SQLITE_PATH=data/tecnico_b.db .venv/bin/python -m fieldsync sqlite inicializar`. SQLite crea el directorio necesario y funciona sin configurar o iniciar PostgreSQL.

### PostgreSQL central

```bash
docker compose up -d --wait postgres
docker compose ps postgres
.venv/bin/python -m fieldsync postgres inicializar
.venv/bin/python -m fieldsync postgres verificar
.venv/bin/python -m fieldsync postgres tablas
```

Compose usa la imagen oficial `postgres:17.12` y publica el servicio solo en `127.0.0.1`. Si el puerto 5432 está ocupado, define un `POSTGRES_PORT` libre en `.env`. El volumen `datos_postgres` conserva la base entre reinicios del contenedor. El usuario y la contraseña de Compose se aplican al inicializar un volumen vacío. Cambiarlos en `.env` después de ese momento requiere actualizar las credenciales de la base existente.

Ambos comandos de inicialización se pueden repetir. Crean las tablas faltantes y conservan los datos existentes. La inicialización local también incorpora la columna opcional de auditoría de resoluciones en bases de la fase 4.

La plantilla usa `127.0.0.1:55432` en WSL. El contenedor escucha en 5432. Si vienes de la configuración antigua por socket, quita `COMPOSE_FILE` de `.env`, fija `POSTGRES_HOST=127.0.0.1` y `POSTGRES_PORT=55432`, y limpia esas tres variables de la terminal con `unset COMPOSE_FILE POSTGRES_HOST POSTGRES_PORT`. Ejecuta el bloque de inicialización anterior. En un esquema anterior a la fase 7, `postgres inicializar` añade la huella a la tabla de recibos existente. Actualiza conjuntamente los clientes que escriben en ese esquema.

#### Alternativa por socket Unix en WSL

Si Docker Desktop rechaza la publicación de loopback, el archivo adicional de Compose permite usar el mismo volumen y un directorio privado persistente del proyecto. Desde la raíz, ejecuta lo siguiente.

```bash
install -d -m 700 .fieldsync
mkdir -p .fieldsync/socket
export COMPOSE_FILE=docker-compose.yml:docker-compose.socket.yml
export POSTGRES_HOST="$PWD/.fieldsync/socket" POSTGRES_PORT=5432
docker compose up -d --wait postgres
.venv/bin/python -m fieldsync postgres verificar
```

Para mantener esta alternativa entre terminales, guarda en `.env` los dos archivos de `COMPOSE_FILE`, la **ruta absoluta** del directorio de socket en `POSTGRES_HOST` y el puerto interno 5432. Para volver a TCP aplica el cambio de configuración del párrafo anterior. El volumen conserva los datos en ambos transportes.

### Pruebas

```bash
# Pruebas locales sin servidor
.venv/bin/python -m pytest -q

# Suite completa con el servicio PostgreSQL en ejecución
FIELDSYNC_TEST_POSTGRES=1 .venv/bin/python -m pytest -q
```

Las pruebas locales utilizan archivos SQLite temporales. Las de PostgreSQL crean un esquema temporal con nombre único dentro de la base configurada, lo verifican y lo eliminan al terminar. El usuario de pruebas necesita permiso para crear esquemas. Las tablas centrales de desarrollo quedan fuera de esa limpieza. Las pruebas de PostgreSQL se omiten si no se activa `FIELDSYNC_TEST_POSTGRES`.

## Sincronización entre dispositivos

Cada dispositivo usa su propio archivo `SQLITE_PATH` y ambos usan la misma base central. Inicializa primero las tablas centrales con `.venv/bin/python -m fieldsync postgres inicializar`. El CRUD funciona con el trabajador detenido o sin conexión. La GUI arranca el trabajador del dispositivo al abrirse. Los comandos siguientes permiten usar o diagnosticar el motor desde la terminal.

```bash
export SQLITE_PATH=data/dispositivo_a.db
.venv/bin/python -m fieldsync sync estado --verificar
.venv/bin/python -m fieldsync sync ciclo
.venv/bin/python -m fieldsync sync automatico --intervalo 5
```

En otra terminal, configura `SQLITE_PATH=data/dispositivo_b.db` y arranca allí el trabajador. El intervalo predeterminado es de cinco segundos y se puede configurar mediante `SYNC_INTERVALO` o `--intervalo`. Ctrl+C o SIGTERM solicitan la parada. Un ciclo manual devuelve código 0 si termina como `completado` y 1 si termina con incidencias o sin conexión.

| Comando tras `.venv/bin/python -m fieldsync sync` | Uso |
| --- | --- |
| `estado` | Consulta local de actividad, última conectividad observada, pendientes, conflictos, confirmaciones, última sincronización exitosa y último error registrado. |
| `estado --verificar` | Añade el resultado de una consulta actual a PostgreSQL. |
| `pendientes` | Muestra UUID, base, estado e intentos de los envíos sin confirmar. |
| `conflictos` | Lista las operaciones que requieren decisión. |
| `conflicto UUID_OPERACION` | Muestra los campos locales y centrales, las versiones y las operaciones afectadas. Si falla la lectura central, devuelve el detalle local y el diagnóstico. |
| `resolver UUID_OPERACION local --version N` | Conserva el estado local completo sobre la versión central revisada. Autoriza restaurar una fila si la copia central estaba de baja y la local está activa. |
| `resolver UUID_OPERACION central --version N` | Adopta la copia central y descarta explícitamente los cambios pendientes del mismo registro. |

Por ejemplo, si dos técnicos cambian la ubicación de una bomba desde la versión 3, el primer envío obtiene la versión 4. El segundo cliente puede examinar ambas ubicaciones con `conflicto`. Si elige la ubicación local sobre la versión 4, genera una operación nueva. PostgreSQL vuelve a comparar esa base al aplicarla. Una colisión de código entre dos equipos con UUID distintos requiere revisar la identidad de los activos y permanece visible en la cola.

### Demostración reproducible y aislada

Con el contenedor FieldSync accesible por el transporte configurado, ejecuta desde WSL:

```bash
FIELDSYNC_TEST_POSTGRES=1 FIELDSYNC_TEST_CORTE_REAL=1 .venv/bin/python -m pytest -q -s tests/test_sincronizacion.py::test_demostracion_con_corte_real
```

La demostración crea dos SQLite temporales y un esquema PostgreSQL exclusivo. A registra y envía la visita inicial y B la descarga. La prueba detiene **solo el servicio Compose del proyecto**. A registra una inspección y una evidencia offline. Al restablecer el contenedor, ambos trabajadores sincronizan automáticamente y B compara los bytes de la foto. A y B editan la ubicación del mismo equipo, se resuelve el conflicto y se comparan las cuatro tablas completas entre las tres bases. La limpieza se limita al esquema temporal de la prueba. El volumen de desarrollo se conserva.

Para ejecutar toda la regresión con ese escenario, usa las mismas dos variables y omite el selector de prueba. Con solo `FIELDSYNC_TEST_POSTGRES=1` se ejecutan las pruebas de integración que mantienen el servidor encendido. Las interrupciones antes y después del COMMIT se inyectan por separado en las pruebas de idempotencia.

## Operaciones locales y demostración

Para cargar datos ficticios en una base separada, ejecuta los siguientes comandos. La primera carga crea dos técnicos, tres equipos, tres inspecciones y una imagen sintética. Si repites la carga, los UUID deterministas identifican los registros existentes y evitan nuevas operaciones en la cola.

```bash
SQLITE_PATH=data/demostracion.db .venv/bin/python -m fieldsync sqlite demostracion
SQLITE_PATH=data/demostracion.db .venv/bin/python -m fieldsync sqlite estadisticas
```

`ServiciosLocales` recibe un motor creado con `crear_motor_sqlite()`. Las altas devuelven un UUID y las consultas por UUID devuelven el registro o `None` si está ausente en la vista solicitada. Las validaciones devuelven excepciones `ErrorNegocio` con mensajes que se pueden mostrar al usuario.

| Entidad | Operaciones disponibles |
| --- | --- |
| Técnicos | `crear_tecnico`, `consultar_tecnico`, `listar_tecnicos` (búsqueda por nombre), `actualizar_tecnico` y `eliminar_tecnico`. |
| Equipos | `crear_equipo`, `consultar_equipo`, `listar_equipos` (búsqueda por código, nombre o ubicación y filtro por estado), `actualizar_equipo` y `eliminar_equipo`. |
| Inspecciones | `registrar_inspeccion`, `consultar_inspeccion`, `listar_inspecciones` (por técnico, equipo, fechas o resultado), `actualizar_inspeccion` y `eliminar_inspeccion`. El filtro temporal incluye `desde` y excluye `hasta`. |
| Evidencias | `adjuntar_evidencia`, `consultar_evidencia`, `listar_evidencias`, `recuperar_fotografia`, `sustituir_evidencia` y `eliminar_evidencia`. |

El estado del equipo se deriva de `eliminado_en` y admite los filtros `activo`, `de_baja` y `todos`. La condición observada durante una visita se guarda en `resultado` de la inspección. El modelo de técnicos dispone de nombre completo. Una búsqueda por correo requiere aprobar primero ese atributo.

Este ejemplo actualiza la ubicación de un equipo de demostración y muestra sus operaciones. La edición y el alta en cola se confirman dentro de la misma transacción SQLite. Las consultas posteriores solo leen datos.

```python
from sqlalchemy import select

from fieldsync.modelos import OperacionPendiente
from fieldsync.persistencia import crear_fabrica_sesiones, crear_motor_sqlite
from fieldsync.servicios import ServiciosLocales

motor = crear_motor_sqlite()
try:
    servicios = ServiciosLocales(motor)
    equipo = servicios.listar_equipos(busqueda="DEMO-BOMBA")[0]
    servicios.actualizar_equipo(equipo.id, equipo.nombre, "Estación rural norte, sector B")
    for visita in servicios.listar_inspecciones(equipo_id=equipo.id, incluir_bajas=True):
        print(visita.inspeccionada_en, visita.resultado, visita.tecnico.nombre_completo)
    with crear_fabrica_sesiones(motor)() as sesion:
        consulta = (
            select(OperacionPendiente)
            .where(OperacionPendiente.registro_id == equipo.id)
            .order_by(OperacionPendiente.orden)
        )
        for operacion in sesion.scalars(consulta):
            print(operacion.tipo, operacion.version_base, operacion.datos)
finally:
    motor.dispose()
```

La carga actual incluye un PNG sintético con el CRC del bloque de imagen corregido. Las instalaciones que ya tenían la muestra anterior conservan su UUID y sus bytes.

Ejecuta el ejemplo con `SQLITE_PATH=data/demostracion.db` tras cargar los datos ficticios. El equipo nuevo conserva la versión central conocida `0`. Su alta tiene base `0` y la edición siguiente queda con base nula hasta que se confirme el alta. Una edición sin cambios termina sin crear otra operación.

Las vistas habituales ocultan los registros dados de baja. Para auditoría, `incluir_bajas=True` permite recuperar inspecciones y evidencias históricas. El listado de inspecciones incluye los datos del técnico y del equipo mediante `JOIN`, incluso si esos padres fueron dados de baja. Usa `limite` para consultar las visitas recientes. Las estadísticas cuentan técnicos y equipos activos, equipos por estado, inspecciones por resultado y operaciones sin confirmar. Los totales de inspecciones y de evidencias almacenadas incluyen bajas para reflejar el historial y los bytes que SQLite conserva.

## Decisiones para la sustentación

- **Base incrustada y base en servidor.** SQLite se ejecuta dentro del proceso y persiste en un archivo local. PostgreSQL se ejecuta como servicio independiente y recibe conexiones de los clientes. El motor central abre su primera conexión cuando se usa.
- **SQLAlchemy y Psycopg.** SQLAlchemy define el modelo compartido, emite SQL para cada motor y gestiona sesiones. Psycopg es el controlador que comunica la aplicación con PostgreSQL.
- **UUID e integridad referencial.** Los clientes pueden generar UUID durante una visita sin conexión. Las claves foráneas impiden almacenar una inspección sin técnico y equipo, o una evidencia sin inspección. Cada conexión SQLite activa las claves foráneas, WAL y una espera de escritura de 5 segundos.
- **Fotografías.** `LargeBinary` se traduce a BLOB en SQLite y a BYTEA en PostgreSQL. Ambas bases verifican el tamaño de hasta 5 000 000 bytes y la coincidencia con el tamaño declarado. Pillow comprueba la estructura, la decodificación y la concordancia con el MIME antes de aceptar los bytes. El binario se carga al acceder a la foto.
- **Sesiones y transacciones.** Cada hilo crea sus propias sesiones a partir de la fábrica del motor que necesita. `with sesiones.begin() as sesion:` confirma la unidad de trabajo al salir correctamente y la revierte ante una excepción. Las fechas se convierten a UTC al guardarlas.
- **CRUD, DML y ACID.** Las altas ejecutan `INSERT`, las ediciones y bajas lógicas ejecutan `UPDATE`, y las consultas usan `SELECT`. Una transacción confirma la escritura de negocio y el `INSERT` en la cola juntos. Las claves foráneas, la unicidad y los controles de contenido mantienen la consistencia. `BEGIN IMMEDIATE` reserva la escritura local antes de leer las referencias y la cola, y SQLite persiste los cambios confirmados al cerrar y reabrir la base.
- **Consultas y multimedia.** `COUNT`, `SUM` y `GROUP BY` calculan las estadísticas en SQLite. Las consultas de metadatos dejan el BLOB sin cargar. Una sustitución crea una evidencia con UUID nuevo y da de baja la anterior en la misma transacción, con una operación de cola por cada fila modificada.
- **Volumen Docker.** El contenedor ejecuta PostgreSQL y el volumen conserva los archivos de la base cuando el contenedor se detiene o se recrea.

## Documentación

- [Auditoría y validación final](docs/validacion_final.md)
- [Requisitos y alcance](docs/requisitos.md)
- [Arquitectura](docs/arquitectura.md)
- [Modelo relacional](docs/modelo_relacional.md)
- [Protocolo de sincronización](docs/sincronizacion.md)
- [Plan de trabajo y criterios de aceptación](docs/plan_trabajo.md)
- [Instrucciones de desarrollo](AGENTS.md)
