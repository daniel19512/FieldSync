# FieldSync

FieldSync es un proyecto de aplicación de escritorio para gestionar inspecciones técnicas de equipos en lugares con conectividad limitada. Se desarrolla para la asignatura Bases de Datos II de la Universidad Nacional de Colombia, en la temática A sobre bases de datos incrustadas y bases de datos en servidor.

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

## Estado inicial

El repositorio está en la fase de documentación inicial. El entorno virtual `.venv` existente usa Python 3.12.3. La aplicación, el esquema de datos, la configuración de PostgreSQL y la sincronización están pendientes de implementación. El modelo de datos se definirá en una fase posterior y requerirá aprobación.

## Documentación

- [Requisitos y alcance](docs/requisitos.md)
- [Arquitectura preliminar](docs/arquitectura.md)
- [Plan de trabajo y criterios de aceptación](docs/plan_trabajo.md)
- [Instrucciones de desarrollo](AGENTS.md)
