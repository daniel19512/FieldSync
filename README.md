# FieldSync

FieldSync es una aplicación de escritorio para registrar inspecciones de equipos industriales en lugares con conectividad intermitente. Es el proyecto de la temática A de **Bases de Datos II, Universidad Nacional de Colombia**, sobre la integración de una base de datos incrustada y otra en servidor.

Una misma ventana permite consultar técnicos y equipos, registrar visitas y guardar fotografías con o sin acceso al servidor. SQLite guarda cada cambio y su operación pendiente en una sola transacción local. Un trabajador envía y descarga cambios automáticamente con PostgreSQL cuando recupera acceso. Los UUID, las versiones y los recibos de operación permiten reintentar, detectar conflictos y propagar bajas lógicas. [Arquitectura](docs/arquitectura.md) · [Protocolo de sincronización](docs/sincronizacion.md)

| Tecnología | Uso |
| --- | --- |
| Python 3.12, CustomTkinter, Pillow | Aplicación de escritorio, validación y vista previa de JPEG/PNG de hasta 5.000.000 bytes. |
| SQLite | Base de trabajo, fotos BLOB, cola persistente e historial por dispositivo. |
| PostgreSQL 17.12 | Consolidación central, fotos BYTEA, versiones y recibos de operaciones. |
| SQLAlchemy 2.x, Psycopg, python-dotenv | Acceso a ambos motores, controlador PostgreSQL y configuración por entorno. |
| Docker Compose, threading, Pytest | Servicio PostgreSQL, trabajador local y pruebas automatizadas. |

## Instalación y configuración

Usa Ubuntu 24.04 en WSL 2 con Python 3.12, los paquetes `python3.12-venv` y `python3-tk`, y WSLg o una pantalla X11. Para la base central, inicia Docker Desktop en Windows, comprueba su integración con tu distribución WSL y ejecuta `docker version` y `docker compose version`.

Desde la raíz del repositorio, crea el entorno solo en una instalación nueva. La plantilla `.env.example` se copia a un archivo privado que Git ignora.

```bash
test -x .venv/bin/python || python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
if [ ! -f .env ]; then
    (umask 077; cp .env.example .env)
fi
```

Define en `.env` una contraseña local en `POSTGRES_PASSWORD` antes del primer arranque. La plantilla configura el usuario y la base `fieldsync`, el puerto `55432`, el archivo `data/fieldsync.db` y un intervalo de sincronización de 5 segundos. Las variables del proceso tienen prioridad sobre el archivo. Si reutilizas un volumen, conserva las credenciales con las que se creó o las que ya configuraste en esa base.

## Ejecutar

```bash
docker compose up -d --wait postgres
docker compose ps postgres
.venv/bin/python -m fieldsync postgres inicializar
.venv/bin/python -m fieldsync postgres verificar
.venv/bin/python -m fieldsync gui
```

Compose publica `127.0.0.1:55432` hacia el puerto 5432 del contenedor y guarda los datos en el volumen `datos_postgres`. Si 55432 está ocupado, configura un puerto de loopback libre con `POSTGRES_PORT` antes de arrancar el servicio y los clientes. `postgres inicializar` es repetible y añade la huella a la tabla de recibos de esquemas antiguos si hace falta. Usa la versión actual en todos los clientes que escriban allí.

La GUI inicializa SQLite al abrir. El título identifica el archivo local. Con el servidor caído puedes iniciar con `.venv/bin/python -m fieldsync gui`, editar y consultar localmente. PostgreSQL se vuelve a comprobar en el siguiente ciclo y el envío se reanuda automáticamente. En la ventana consulta **Sincronización**, **Conflictos** e **Historial** para ver pendientes, decisiones y resultados. Para diagnosticar Tk antes de abrir el programa, usa `.venv/bin/python -m tkinter` desde una terminal WSL con WSLg.

### Alternativa por socket Unix en WSL

Si Docker Desktop rechaza la publicación de loopback con `/forwards/expose`, usa el archivo adicional de Compose con el mismo volumen. Ejecuta en la raíz y conserva la misma terminal para preparar la demostración.

```bash
install -d -m 700 .fieldsync
mkdir -p .fieldsync/socket
export COMPOSE_FILE=docker-compose.yml:docker-compose.socket.yml
export POSTGRES_HOST="$PWD/.fieldsync/socket" POSTGRES_PORT=5432
docker compose up -d --wait postgres
.venv/bin/python -m fieldsync postgres inicializar
.venv/bin/python -m fieldsync postgres verificar
.venv/bin/python -m fieldsync gui
```

Para volver a TCP, cierra las ventanas, limpia las tres variables de la terminal con `unset COMPOSE_FILE POSTGRES_HOST POSTGRES_PORT` y comprueba que `.env` usa la configuración TCP, sin un `COMPOSE_FILE` antiguo. Luego aplica el arranque habitual. El puerto interno del socket es 5432.

## Datos ficticios y demostración

```bash
SQLITE_PATH=data/demostracion.db .venv/bin/python -m fieldsync sqlite demostracion
SQLITE_PATH=data/demostracion.db .venv/bin/python -m fieldsync sqlite estadisticas
```

La primera carga crea dos técnicos, tres equipos, tres inspecciones y una fotografía. Usa UUID deterministas para repetirla sin duplicar filas. Antes de abrir la GUI con estos datos y conectarla, prepara un esquema central aislado siguiendo la [demostración en vivo](docs/demostracion.md). La demostración comienza con una sola ventana. Una segunda SQLite permite mostrar la descarga y simular a otro técnico.

Para consultar una réplica desde la terminal usa `.venv/bin/python -m fieldsync sync estado --verificar`, `sync pendientes` o `sync conflictos` con el mismo `SQLITE_PATH` y esquema de la GUI. La ayuda `.venv/bin/python -m fieldsync sync --help` enumera las demás órdenes. [Captura de trabajo sin conexión](capturas/revision_funcional/05-cola-sin-conexion.png) · [Captura de reconexión](capturas/revision_funcional/07-sincronizacion-completada.png) · [Comparación de un conflicto](capturas/revision_funcional/08-conflicto-version.png)

## Pruebas y límites

```bash
.venv/bin/python -m pytest -q
FIELDSYNC_TEST_POSTGRES=1 FIELDSYNC_TEST_CORTE_REAL=1 .venv/bin/python -m pytest -q
```

El primer comando ejecuta la selección local. El segundo requiere WSLg, Docker operativo y permisos PostgreSQL para crear esquemas de prueba. Con `FIELDSYNC_TEST_CORTE_REAL=1`, se detiene y restablece el servicio de FieldSync durante las pruebas. Ejecuta esa suite fuera de una demostración o sesión de trabajo. Los resultados de fase 7 fueron **94 aprobadas, 0 fallidas y 0 omitidas**. La fase 8 hizo un ensayo ligero con el esquema de demostración. [Validación técnica](docs/validacion_final.md) · [Lista de entrega](docs/checklist_entrega.md)

El Pull recorre las versiones centrales en cada ciclo y las fotos incrementan el espacio y la transferencia. La colisión de códigos entre UUID distintos requiere revisión. La publicación TCP se limita a loopback en la instalación de referencia. Consulta la guía para los resultados del corte local y los límites de conectividad. [Límites de la entrega](docs/validacion_final.md#reproducibilidad-seguridad-y-alcance)

## Documentación

- [Requisitos y alcance](docs/requisitos.md), [arquitectura](docs/arquitectura.md), [modelo relacional](docs/modelo_relacional.md) y [sincronización](docs/sincronizacion.md).
- [Guía del código fuente](docs/guia_codigo_fuente.md), [demostración](docs/demostracion.md), [preguntas técnicas](docs/preguntas_sustentacion.md) y [guion de sustentación](docs/guion_sustentacion.md).
- [Revisión funcional](docs/revision_funcional.md), [validación final](docs/validacion_final.md), [plan de trabajo](docs/plan_trabajo.md) y [lista de entrega](docs/checklist_entrega.md).
