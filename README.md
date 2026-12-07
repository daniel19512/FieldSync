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

La fase 3 incorpora la configuración de SQLite y PostgreSQL, los modelos SQLAlchemy y los comandos de inicialización y verificación. El CRUD de negocio, la interfaz gráfica y el motor de sincronización corresponden a fases posteriores.

## Preparación en WSL Ubuntu

Ejecuta los comandos desde la raíz del repositorio con Python 3.12 y el entorno `.venv` existente.

```bash
.venv/bin/python -m pip install -r requirements.txt
if [ ! -f .env ]; then
    (umask 077; cp .env.example .env)
fi
```

Para usar PostgreSQL, define en `.env` una contraseña local en `POSTGRES_PASSWORD` antes de iniciar el servicio. Este archivo está excluido de Git. La plantilla incluye el usuario y la base de desarrollo `fieldsync`. Las variables del entorno del proceso tienen prioridad sobre las del archivo.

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

Ambos comandos de inicialización se pueden repetir. Crean las tablas faltantes y conservan los datos existentes. Los cambios de esquema sobre tablas ya creadas se deberán gestionar en una fase posterior.

Si Docker Desktop rechaza incluso un puerto de loopback libre con `/forwards/expose`, puedes verificar PostgreSQL por un socket Unix en WSL. El archivo adicional de Compose desactiva la publicación TCP para esta ejecución y reutiliza el mismo volumen.

```bash
directorio_pg=$(mktemp -d /tmp/fieldsync-pg.XXXXXX)
mkdir -m 777 "$directorio_pg/socket"
cat > "$directorio_pg/compose.yml" <<EOF
services:
  postgres:
    ports: !reset []
    volumes:
      - $directorio_pg/socket:/var/run/postgresql
EOF
docker compose -f docker-compose.yml -f "$directorio_pg/compose.yml" up -d --wait postgres
export POSTGRES_HOST="$directorio_pg/socket" POSTGRES_PORT=5432
.venv/bin/python -m fieldsync postgres verificar
.venv/bin/python -m fieldsync postgres inicializar
```

Para reutilizar el socket en otras terminales, puedes guardar la ruta del socket en `POSTGRES_HOST`, el puerto interno 5432 en `POSTGRES_PORT` y la lista `docker-compose.yml:/ruta/al/compose.yml` en `COMPOSE_FILE`, todo en `.env`. Si el directorio temporal se elimina, vuelve a generarlo con el bloque anterior. Para regresar a la publicación TCP, elimina `COMPOSE_FILE` de `.env` y configura `POSTGRES_HOST=127.0.0.1` con un puerto local libre.

### Pruebas

```bash
# Pruebas locales sin servidor
.venv/bin/python -m pytest -q

# Suite completa con el servicio PostgreSQL en ejecución
FIELDSYNC_TEST_POSTGRES=1 .venv/bin/python -m pytest -q
```

Las pruebas locales utilizan archivos SQLite temporales. Las de PostgreSQL crean un esquema temporal con nombre único dentro de la base configurada, lo verifican y lo eliminan al terminar. El usuario de pruebas necesita permiso para crear esquemas. Las tablas centrales de desarrollo quedan fuera de esa limpieza. Las pruebas de PostgreSQL se omiten si no se activa `FIELDSYNC_TEST_POSTGRES`.

## Decisiones para la sustentación

- **Base incrustada y base en servidor.** SQLite se ejecuta dentro del proceso y persiste en un archivo local. PostgreSQL se ejecuta como servicio independiente y recibe conexiones de los clientes. El motor central abre su primera conexión cuando se usa.
- **SQLAlchemy y Psycopg.** SQLAlchemy define el modelo compartido, emite SQL para cada motor y gestiona sesiones. Psycopg es el controlador que comunica la aplicación con PostgreSQL.
- **UUID e integridad referencial.** Los clientes pueden generar UUID durante una visita sin conexión. Las claves foráneas impiden almacenar una inspección sin técnico y equipo, o una evidencia sin inspección. Cada conexión SQLite activa las claves foráneas, WAL y una espera de escritura de 5 segundos.
- **Fotografías.** `LargeBinary` se traduce a BLOB en SQLite y a BYTEA en PostgreSQL. Ambas bases verifican el tamaño de hasta 5 000 000 bytes y la coincidencia con el tamaño declarado. El ORM valida la firma inicial JPEG o PNG para el MIME declarado. El binario se carga al acceder a la foto.
- **Sesiones y transacciones.** Cada hilo crea sus propias sesiones a partir de la fábrica del motor que necesita. `with sesiones.begin() as sesion:` confirma la unidad de trabajo al salir correctamente y la revierte ante una excepción. Las fechas se convierten a UTC al guardarlas.
- **Volumen Docker.** El contenedor ejecuta PostgreSQL y el volumen conserva los archivos de la base cuando el contenedor se detiene o se recrea.

## Documentación

- [Requisitos y alcance](docs/requisitos.md)
- [Arquitectura](docs/arquitectura.md)
- [Modelo relacional](docs/modelo_relacional.md)
- [Protocolo de sincronización](docs/sincronizacion.md)
- [Plan de trabajo y criterios de aceptación](docs/plan_trabajo.md)
- [Instrucciones de desarrollo](AGENTS.md)
