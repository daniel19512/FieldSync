# Instrucciones de desarrollo de FieldSync

FieldSync es un proyecto académico de Bases de Datos II de la Universidad Nacional de Colombia. Su objetivo es demostrar cómo una aplicación de escritorio puede operar con SQLite sin conexión y sincronizar sus datos con PostgreSQL cuando el servidor vuelve a estar disponible.

## Flujo de trabajo

- Trabaja exclusivamente sobre `main`. No crees ramas ni pull requests, no configures GitHub Actions y no hagas commits ni `push` sin autorización explícita.
- Usa el entorno virtual `.venv` existente con Python 3.12. En WSL Ubuntu, ejecuta los comandos de Python desde ese entorno. VS Code es el editor acordado.
- Respeta el alcance de la fase solicitada. Pide aprobación antes de adoptar decisiones definitivas sobre el modelo de datos.
- Mantén una arquitectura sencilla y modular. Usa nombres descriptivos y un idioma consistente en cada artefacto. Escribe la documentación del proyecto en español.
- Mantén el código comprensible para la sustentación. Justifica cada dependencia adicional y usa Pytest para verificar el comportamiento implementado.
- Informa qué verificaste, con qué resultado y qué quedó pendiente. Identifica como planificado todo comportamiento aún sin implementar.

## Tecnologías y configuración

- Usa CustomTkinter para la interfaz, SQLAlchemy 2.x con SQLite y PostgreSQL, Psycopg como controlador de PostgreSQL, `threading` para la sincronización y UUID para los identificadores.
- Usa `python-dotenv` para la configuración de entorno. Mantén fuera del código y del repositorio las credenciales reales, las bases locales y los registros de ejecución.
- Usa Docker Compose únicamente para PostgreSQL. Ejecuta la aplicación de escritorio en el entorno local. No introduzcas servicios web, Flask, FastAPI, Django ni microservicios.

## Reglas de persistencia y sincronización

- Haz que las consultas y escrituras iniciadas por el usuario operen primero sobre SQLite y sean independientes de PostgreSQL y de la red.
- Guarda cada cambio local y su operación pendiente en una sola transacción de SQLite. Conserva la cola entre reinicios.
- Implementa la sincronización automática en ambos sentidos con PostgreSQL como base central. Ejecuta el trabajo de red en un hilo de fondo que mantenga disponible la interfaz.
- Diseña las operaciones sincronizadas para que puedan reintentarse sin duplicar sus efectos. Conserva los cambios pendientes hasta confirmar el resultado y evita que un fallo de conexión cause pérdida de información.
- Usa versiones para detectar conflictos y eliminación lógica para propagar bajas. Documenta la política de resolución cuando se apruebe.
