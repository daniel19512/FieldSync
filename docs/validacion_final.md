# Validación técnica final de FieldSync

**Fase 7 · 7 de diciembre de 2026 · Temática A de Bases de Datos II**

FieldSync registró y editó inspecciones con una sola ventana abierta durante una caída real de PostgreSQL. Al volver el servidor, el trabajador confirmó tres operaciones y la fotografía conservó su SHA-256. En un segundo ensayo se interrumpió únicamente la red privada del contenedor. Ese ensayo descubrió una espera de red sin límite efectivo en el cliente. Tras corregirla, el mismo trabajador detectó el corte, conservó la edición local y la envió al recuperar el acceso.

## Punto de partida y alcance

Se partió de `main` limpia, alineada con la referencia local `origin/main`, en `388d5a2`. La revisión anterior registró 79 pruebas automatizadas aprobadas y 26 escenarios funcionales con 14 capturas. Esos resultados corresponden a la fase anterior. Esta auditoría añadió escenarios de fallo y ejecutó una regresión final. Las pruebas utilizaron SQLite temporales y esquemas PostgreSQL identificados por UUID. Las ventanas de prueba se automatizaron en WSLg con controles reales.

El entorno de prueba utilizó Ubuntu 24.04.4 en WSL 2, núcleo 6.6.87.2, Python 3.12.3, Tk 8.6, SQLite 3.45.1, SQLAlchemy 2.0.59, Psycopg 3.3.9, Docker Desktop 4.59.0, Engine 29.2.0 y Compose 5.0.2. Al inicio, el servicio Compose estaba detenido y PostgreSQL 16/main de WSL estaba en línea en el puerto 5432. Se preservaron el volumen, la base de revisión y sus capturas. [Revisión funcional anterior](revision_funcional.md)

## Arquitectura en ejecución

```text
Una ventana CustomTkinter → ServiciosLocales → SQLite (datos, fotos, cola e historial)
                                                  ↕
                                      Hilo de sincronización
                                                  ↕
                                       PostgreSQL en Docker
```

La ventana siempre consulta SQLite. Guardar una inspección confirma la transacción local antes de devolver el control al técnico. El hilo abre sus propias sesiones, procesa la cola y trae cambios centrales. La GUI lee el estado local desde el bucle de Tk. Las consultas centrales solicitadas desde la pantalla de conflictos también se ejecutan en segundo plano. El uso habitual requiere abrir una instancia. La segunda instancia de los ensayos representa a otro técnico. [Arquitectura](arquitectura.md)

## Conectividad TCP y persistencia

| Comprobación | Resultado observado |
| --- | --- |
| Contexto y origen del fallo de arranque | El contexto activo fue `default`, con API por `/var/run/docker.sock`. El servidor era Docker Desktop. La configuración anterior de la aplicación apuntaba a un archivo Compose desaparecido bajo `/tmp`. |
| Puertos e interfaces de WSL | `ss -ltn` mostró `127.0.0.1:5432` ocupado y 55432 libre. WSL tenía loopback y `eth0` en `172.31.1.211/20` con puerta de enlace `172.31.0.1`. |
| Configuración efectiva | El Compose base recreó exclusivamente `fieldsync-postgres` con `127.0.0.1:55432 → 5432/tcp`. El montaje de datos siguió siendo `fieldsync_datos_postgres`. |
| Consulta desde WSL | SQLAlchemy abrió una conexión Psycopg a `127.0.0.1:55432`. PostgreSQL devolvió `current_database() = fieldsync`, versión 17.12, `inet_server_addr() = 172.18.0.2`, `inet_server_port() = 5432` e `inet_client_addr() = 172.18.0.1`. Son direcciones observadas de la red Docker, que pueden cambiar al recrearla. |
| Identidad | `pg_control_system().system_identifier` devolvió `7716397455702040615` desde el contenedor original y desde WSL por TCP. La IP central coincidió con la obtenida mediante `docker inspect`. |
| Datos preexistentes | El esquema de revisión conservó 3 técnicos, 3 equipos, 6 inspecciones, 8 evidencias y 35 recibos. Coincidieron uno por uno los ocho pares UUID/SHA-256 de PostgreSQL antes y después del cambio de transporte. Las cinco tablas de `public` empezaron y terminaron vacías. Al cierre se verificó que quedaban cero esquemas temporales de Pytest e instalación. |
| Alternativa por socket | Se inició el mismo volumen con el override versionado y un directorio privado del proyecto. `inet_server_addr()` devolvió `NULL`, con la misma identidad de clúster y sin puerto publicado. Se restableció TCP para la entrega. |

El HTTP 500 de `/forwards/expose` corresponde a la ejecución histórica. En esta sesión el mismo puerto alternativo funcionó con el Compose base. La evidencia permite confirmar el estado actual y la ruta temporal desaparecida. La causa interna del 500 histórico permanece indeterminada. La publicación se limita a loopback. [Publicación de puertos en Docker](https://docs.docker.com/engine/network/port-publishing/) · [Red de WSL](https://learn.microsoft.com/en-us/windows/wsl/networking)

## Una aplicación durante la caída y la recuperación

| Momento | Acción y evidencia |
| --- | --- |
| Servidor disponible | Una ventana FieldSync mostró PostgreSQL disponible. Desde el formulario se registró una inspección. La consulta local encontró su UUID al guardar y el trabajador la confirmó en versión 1. Otra conexión leyó sus observaciones en PostgreSQL. |
| Caída del servidor | Se detuvo únicamente el servicio Compose `postgres`. La misma ventana cambió a **PostgreSQL sin conexión**. |
| Trabajo sin conexión | Se registró otra inspección, se adjuntó un PNG desde **Evidencias** y se editaron sus observaciones. El archivo de origen se retiró. SQLite siguió devolviendo la foto y la nueva visita tenía versión 0 antes de la confirmación. **Sincronización** mostró tres operaciones. |
| Reconexión | Se arrancó PostgreSQL. Un formulario quedó abierto con texto sin guardar. La ventana volvió a **PostgreSQL disponible** y la cola llegó automáticamente a cero. Las observaciones editadas y los bytes llegaron al servidor. |
| Continuidad | La prueba específica conservó el identificador de ventana `6291869` y el borrador. Tk emitió 79 pulsos durante las transiciones, con separación máxima observada de 0,718 s. Es una medida de esa ejecución. |
| Integridad | El PNG del escenario produjo `1c112e01eea82c83f4c7100a71b0a7925c4f0f96d6a9f2c105efbee2a0599587` en el archivo de entrada, SQLite y PostgreSQL. |

La selección del archivo se automatizó proporcionando una ruta al selector. Los formularios, las escrituras, las bases, la ventana y el trabajador fueron reales. La prueba transcurrió sin reiniciar FieldSync, cambiar de base, activar un modo de trabajo ni pulsar **Sincronizar ahora**.

### Tres ensayos de fallo y una prueba física pendiente

- **Servidor detenido.** Los dos escenarios habilitados con `FIELDSYNC_TEST_CORTE_REAL=1` incluyen la ventana anterior y la convergencia de las cuatro tablas entre dos clientes y el servidor tras detener y restablecer PostgreSQL.
- **Pérdida real de conectividad TCP.** Se desacopló solo `fieldsync-postgres` de `fieldsync_default`. Dentro del contenedor, `pg_isready` siguió aceptando conexiones. Una conexión nueva desde WSL falló. Con la corrección, el hilo marcó la desconexión aproximadamente a los 20 s. Durante el corte se guardó un técnico. Al reponer el endpoint con los alias originales, la cola pasó de 1 a 0 y la fila llegó en versión 1. Se comprobó el mismo instante de arranque del contenedor antes y después. El escenario utilizó un esquema propio.
- **Fallos inyectados.** Pytest interrumpe el envío antes del COMMIT central, simula una salida después del COMMIT, demora una respuesta y fuerza contención en SQLite al confirmar. Estos ensayos aíslan puntos del protocolo que detener un servidor no permite elegir con precisión.
- **Wi-Fi físico.** Queda sin ensayar. Loopback sigue operativo con el adaptador inalámbrico apagado. Si se necesita esa demostración, utiliza un segundo equipo con PostgreSQL en una red privada autorizada, un esquema de prueba y acceso TCP limitado al cliente. Verifica la identidad y las direcciones desde el cliente. Abre la GUI, desconecta solo el Wi-Fi del equipo cliente, registra la visita y la foto, restablece el enlace y compara la cola, el hash y la versión. La acción interrumpe las demás conexiones inalámbricas de ese cliente. La instalación evaluada puede utilizarse tal como quedó.

## Hallazgos y gravedad

| Gravedad | Hallazgo reproducido u observado | Corrección y verificación |
| --- | --- | --- |
| Crítica | La auditoría no identificó un defecto crítico pendiente. | La cola sobrevivió a los cortes y al reinicio ensayados. |
| Alta | Repetir el UUID con la misma entidad y fila, cambiando el contenido, devolvía el recibo «aplicada». | La columna central autorizada `huella_envio` vincula el resultado al envío completo. Se probaron cambios de tipo, base, campos, UUID de fila y foto, además del reordenamiento inocuo de las claves JSON. |
| Alta | El servicio guardó como PNG válido una cabecera de ocho bytes. El intercambio central aceptaba contenido por tamaño sin decodificarlo. | Se comparte validación de formato, MIME, estructura y decodificación, incluido el cierre IEND del PNG. Las altas inválidas se rechazan, la cola local se conserva ante rechazos centrales y una descarga histórica dañada se difiere con su UUID. |
| Alta | Un cambio directo mediante el ORM permitió modificar los bytes bajo el mismo UUID. Ese cambio podría dejar otras réplicas con una foto distinta porque las bajas transfieren solo metadatos. | El modelo impide cambiar los bytes y los metadatos de archivo de una evidencia persistida. La sustitución normal crea otro UUID. Se verificó en los dos motores. |
| Alta | Dos altas con códigos equivalentes en distintas mayúsculas entraron con UUID distintos por el intercambio directo. | Las altas centrales aplican la misma normalización que el servicio. La restricción UNIQUE genera un conflicto visible y conserva la identidad original. |
| Alta | Al perder la red, el trabajador quedó más de 40 s en la comprobación de una conexión reutilizada. | Se limitó a 20 s cada espera de respuesta de Psycopg. La conexión incierta se cierra. Un reintento conserva el UUID. Se verificaron la interrupción real de red y un fallo controlado con PostgreSQL. |
| Media | Un tipo de operación desconocido incrementó la versión central. | El intercambio comprueba los tipos admitidos y las reglas de binarios antes de modificar la fila. El rechazo conserva su recibo terminal. |
| Media | El override de socket bajo `/tmp` había desaparecido. El Compose anterior no arrancaba desde la configuración privada. | TCP de loopback quedó como transporte habitual. El override alternativo y los pasos para recrear el directorio privado quedaron en el repositorio. Se probaron ambos transportes. |
| Baja | El README presuponía un entorno virtual existente y el Compose fijaba el nombre de base aunque la configuración admitiera `POSTGRES_DB`. | Se documentaron requisitos y creación del entorno. Compose y la aplicación leen el nombre configurado. Una instalación temporal utilizó las dependencias fijadas y ambos puntos de entrada. |

BUG-001 continúa cubierto por la prueba de captura modal después de hacerse visible. BUG-002 conserva la prueba del CRC inválido en la interfaz y dispone de cobertura en las entradas de persistencia. La apariencia de la ventana se conservó.

## Modelo relacional, consultas y multimedia

- **Modelo.** Se contrastaron el diccionario, las declaraciones SQLAlchemy y las bases. Las cuatro entidades de negocio tienen PK UUID. Cada inspección referencia a un técnico y un equipo. Cada evidencia referencia a una inspección. Las referencias obligatorias usan FK con RESTRICT. Los nombres se almacenan en sus tablas, y la visita conserva las referencias históricas aunque un padre se dé de baja. La marca `eliminado_en` propaga las bajas.
- **Separación.** SQLite contiene seis tablas, incluidas cola e historial. PostgreSQL contiene cinco, incluida la de recibos. Los campos UTC se guardan como texto UTC en SQLite y como `TIMESTAMPTZ` en PostgreSQL. Los CHECK controlan versiones, resultados, estados y tamaños. El código de inventario es único incluso después de la baja. Los valores opcionales del diccionario admiten NULL.
- **Integridad.** En dos conexiones SQLite simultáneas se comprobaron FK activas, WAL y espera de 5 s. Las dos bases originales devolvieron `integrity_check = ok` y ninguna fila en `foreign_key_check`, con lectura inmutable y WAL vacío o ausente. En `public` y en ambos esquemas de revisión, los anti-JOIN de técnicos, equipos e inspecciones devolvieron cero referencias huérfanas.
- **Consultas.** Los listados de visitas incluyen técnico y equipo mediante JOIN. Las pruebas cubren filtros por persona, equipo, resultado y rango temporal, búsquedas con caracteres especiales y agregados COUNT, SUM y GROUP BY. Hay índices de FK en las visitas y evidencias, un índice compuesto por equipo/fecha y otro por entidad/registro/orden en la cola. La consulta de metadatos deja diferida la columna de contenido. La regresión inspecciona también el SQL de descarga de una baja de evidencia.
- **Fotografías.** El archivo se guarda en BLOB o BYTEA. Se probaron JPEG, PNG, archivo truncado, CRC inválido, MIME discordante, tamaño excesivo y una imagen PNG válida de exactamente 5.000.000 bytes. En el límite inclusivo coincidieron los SHA-256 en dos SQLite y PostgreSQL. La sustitución registró un UUID nuevo y la baja del anterior en una sola transacción. La foto anterior siguió recuperable para auditoría. El JSON de la cola contiene metadatos y su referencia, sin copia del binario.

## Transacciones, idempotencia, concurrencia y conflictos

| Límite | Resultado comprobado |
| --- | --- |
| SQLite, escritura del usuario | `BEGIN IMMEDIATE` reserva la escritura antes de validar referencias, versiones y sucesoras. La visita o foto y su operación se confirman juntas. Fallos inducidos al encolar, al confirmar y al dar de baja la evidencia sustituida revirtieron toda la unidad local. La validación de una fotografía de reemplazo ocurre antes de reservar la escritura. |
| PostgreSQL, aplicación central | Dentro de READ COMMITTED se reserva el UUID de la operación, se aplica la escritura y se finaliza el recibo. Un savepoint permite revertir una infracción de integridad y guardar su rechazo. Un fallo anterior al COMMIT revirtió la fila y el recibo. |
| Reintento y confirmación local | La huella incorpora entidad, registro, tipo, base, campos con claves JSON ordenadas y SHA-256 de la foto cuando existe. Un reintento idéntico, incluso concurrente, recupera el resultado original. Un recibo histórico sin huella o un contenido incompatible conserva la operación local en conflicto. La inicialización añade la columna nullable y conserva las filas históricas. |
| Pérdida de confirmación | Se perdió la confirmación local tras aplicar el cambio central. Al reiniciar se recuperó el mismo UUID y se confirmó una vez. Solo la sucesora inmediata recibió la versión base confirmada. Cuando SQLite estuvo ocupado después del COMMIT central, el trabajador pudo detenerse y el reinicio vació la cola con un único recibo. |
| Push y concurrencia | El orden es técnicos/equipos, inspecciones y evidencias. Una operación reclamada queda inmutable aunque el usuario vuelva a editar. La escritura condicional compara UUID y versión en PostgreSQL. Dos escrituras sobre la misma base produjeron un ganador y un conflicto. Otras filas independientes avanzaron. |
| Pull | Se comparan UUID y versiones por páginas. Tras la lectura central, la transacción local vuelve a consultar la cola y la versión antes de escribir. La edición intercalada en la prueba sobrevivió. Las descargas y las bajas recibidas no generaron envíos de vuelta. |
| Resolución | La GUI pide confirmación. Conservar local crea otra operación sobre la versión revisada. Adoptar central descarta explícitamente las operaciones de esa fila y guarda la copia central. Cambiar la versión durante la revisión obliga a revisar de nuevo. Se verificaron sucesoras, dependientes, restauración tras baja, historial y convergencia. La colisión de código entre UUID distintos y las referencias inválidas conservan los datos para revisión. |

Cada base confirma su propia transacción. La consistencia entre motores se alcanza mediante cola, recibos y reintentos. Durante las llamadas de red, el hilo no mantiene una transacción de escritura en SQLite. Se comprobó que otra escritura local puede completarse mientras el envío espera su confirmación. Un bloqueo de archivo por SQLite excluye ciclos o resoluciones simultáneos en el mismo dispositivo. El cliente distingue errores de configuración, pérdida de conexión y conflictos. Una contraseña deliberadamente incorrecta produjo un diagnóstico sin el valor de la credencial.

## Reproducibilidad, seguridad y alcance

En una copia temporal de los archivos de entrega se creó un entorno Python 3.12 sin acceso a los paquetes del entorno de desarrollo. Se instalaron los requisitos fijados desde el índice y `pip check` terminó sin incompatibilidades. Se partió de `.env.example`. Para acceder al volumen existente se proporcionó su credencial por entorno al proceso de prueba. Se crearon las tablas SQLite desde cero y las cinco tablas centrales desde un esquema vacío. Se probaron la CLI de inicialización, verificación, listado, demostración y estadísticas, y la entrada de la GUI. Dos procesos gráficos con SQLite separados terminaron cada uno con 2 técnicos, 3 equipos, 3 visitas, 1 fotografía y 0 pendientes. Ambos cerraron mediante el cierre normal de la ventana.

La prueba reutilizó WSLg, el motor Docker, su imagen y el volumen existente. Queda fuera de esa ejecución la instalación de WSL/Docker Desktop sobre un Windows limpio y la primera descarga de la imagen sobre un anfitrión sin caché. El arranque ordinario usa archivos del repositorio y una contraseña propia. La ruta temporal de una demostración designa datos desechables elegidos para ese ensayo.

La configuración privada tenía permisos 0600. En los ocho commits accesibles y en los archivos de entrega se buscaron la credencial local, rutas de credenciales versionadas e indicadores de secretos. No se encontraron coincidencias con la contraseña local. Git ignora `.env`, las bases, WAL, SHM, diarios, registros, bloqueos y el directorio de socket. La auditoría de Git se limita al historial accesible. El servidor publica solo en loopback. El acceso directo desde el escritorio es adecuado para esta práctica controlada. Un despliegue de producción requeriría autenticación individual, autorización de mínimo privilegio y protección del transporte y del acceso remoto.

La solución presupone que las escrituras centrales respetan el protocolo. El acceso administrativo mediante SQL directo puede alterar datos fuera de esas reglas. La restitución de una base central perdida, la fusión de activos y la corrección automática de archivos históricos dañados quedan fuera del alcance. Los 20 segundos limitan cada espera de respuesta y pueden producir un reintento en un enlace muy lento. El tiempo total de un ciclo incluye varias operaciones. La regresión de la espera cubre la combinación de versiones de SQLAlchemy y Psycopg fijadas. El inventario completo de UUID por ciclo y la retención de fotos, bajas y recibos tienen un coste que crece con el volumen de datos.

## Ejecución y demostración

Desde la raíz del repositorio, con la configuración de loopback preparada, ejecuta el bloque siguiente. Para una instalación nueva, sigue primero los pasos de Python, Tk y `.env` del README. Para reutilizar un esquema histórico con la versión actual del cliente, ejecuta la inicialización PostgreSQL bajo su `PGOPTIONS` antes de abrir la GUI. Los esquemas de revisión se conservaron como evidencia.

```bash
docker compose up -d --wait postgres
.venv/bin/python -m fieldsync postgres inicializar
.venv/bin/python -m fieldsync postgres verificar
.venv/bin/python -m fieldsync gui
```

Para reproducir la demostración con datos aislados, prepara un esquema y una SQLite de demostración con el procedimiento del README. Abre solo la brigada A. Registra una inspección con PostgreSQL disponible, detén `postgres` desde otra terminal del proyecto, espera el indicador de desconexión, guarda otra inspección y su foto, edítala y consulta la cola. Ejecuta `docker compose start postgres` y deja la ventana abierta hasta que el contador llegue a cero. Abrir la brigada B permite comprobar la descarga o demostrar un conflicto entre técnicos. [Preparación de las instancias](../README.md#demostración-gráfica-con-dos-instancias)

La prueba gráfica automatizada reproduce los pasos, compara los bytes y mide los pulsos. La suite completa incluye también la regresión con dos dispositivos. Ambas órdenes de corte real actúan sobre el servicio del proyecto y deben ejecutarse en serie desde su raíz.

```bash
FIELDSYNC_TEST_POSTGRES=1 FIELDSYNC_TEST_CORTE_REAL=1 .venv/bin/python -m pytest -q -s tests/test_gui.py::test_una_ventana_con_corte_y_reconexion_automatica
FIELDSYNC_TEST_POSTGRES=1 FIELDSYNC_TEST_CORTE_REAL=1 .venv/bin/python -m pytest -q
```

Para verificar el transporte desde WSL, compara la IP del contenedor con la dirección que informa PostgreSQL. El puerto del primer extremo lo muestra Compose y el segundo lo devuelve el servidor.

```bash
docker compose port postgres 5432
docker inspect fieldsync-postgres --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}'
.venv/bin/python - <<'PY'
from fieldsync.persistencia import crear_motor_postgres

motor = crear_motor_postgres()
try:
    with motor.connect() as conexion:
        print(conexion.exec_driver_sql("""
            SELECT current_database(), version(), inet_server_addr(), inet_server_port(),
                   inet_client_addr(), system_identifier FROM pg_control_system()
        """).one())
finally:
    motor.dispose()
PY
```

## Regresión y decisión de entrega

**94 pruebas aprobadas, 0 fallidas y 0 omitidas** en 55,76 s en la ejecución de cierre, con PostgreSQL, cortes reales y WSLg habilitados. Son **15 casos más** que los 79 de partida. El desglose permite repetir por separado los casos nuevos.

| Casos adicionales | Cobertura |
| ---: | --- |
| 4 | Cabecera PNG sola, JPEG truncado, PNG sin final íntegro y CRC de imagen incorrecto al guardar por el servicio. |
| 2 | Inmutabilidad mediante el ORM, una ejecución por motor. |
| 8 | Huella completa, migración y reintento histórico, envío inválido, unicidad canónica, descarga histórica dañada, espera de respuesta agotada, foto en el límite y cierre con SQLite ocupado tras el COMMIT. |
| 1 | Misma ventana durante la caída y la recuperación automática, foto, edición, cola, pulsos y borrador. |

En un ensayo adicional se cerró y reabrió la SQLite con una operación en conflicto. El detalle recuperó el mismo UUID y los dos nombres divergentes. Adoptar la versión central vació la cola y registró la decisión en el historial. La base original `data/revision_manual.db` conservó el SHA-256 `34feea8043e7ada79e6a2cfe7bd579bfc04e7a5aff140055e6822b85a3cd6a5c`, al igual que al comienzo de la fase. También se compararon sus archivos auxiliares.

| Archivos de entrega | Cambios |
| --- | --- |
| Nuevos | `docs/validacion_final.md`, `docker-compose.socket.yml`, `fieldsync/multimedia.py`, `tests/muestras.py`. |
| Configuración e instalación | `.env.example`, `.gitignore`, `docker-compose.yml`, `fieldsync/configuracion.py`, `README.md`. |
| Persistencia y aplicación | `fieldsync/modelos.py`, `fieldsync/persistencia.py`, `fieldsync/intercambio.py`, `fieldsync/sincronizacion.py`, `fieldsync/servicios.py`, `fieldsync/gui/componentes.py`. |
| Regresión | `tests/test_gui.py`, `tests/test_persistencia.py`, `tests/test_servicios.py`, `tests/test_sincronizacion.py`. |
| Documentos actualizados | `docs/arquitectura.md`, `docs/modelo_relacional.md`, `docs/sincronizacion.md`, `docs/plan_trabajo.md`. |

La configuración privada `.env` pasó del socket temporal al TCP de loopback. El único cambio autorizado del modelo fue la huella en la tabla central de soporte. Se aplicó a `public` y se conservaron los esquemas históricos. Los ensayos utilizaron el volumen existente, conservaron las evidencias previas y dejaron PostgreSQL 17.12 **saludable** en `127.0.0.1:55432`. PostgreSQL 16/main siguió en línea en su puerto. El trabajo quedó en `main`, sin commit ni push.

**FieldSync cumple el requisito técnico de la temática A y está listo para la fase 8.** La funcionalidad (25 %) dispone de evidencia de trabajo con y sin servidor en la misma aplicación. La complejidad técnica (25 %) se sustentó con dos motores reales, fallos antes y después de confirmar, concurrencia y convergencia. La exposición (50 %) queda para la siguiente fase. La prueba física de Wi-Fi y una instalación del anfitrión desde cero siguen sin ejecutar. La demostración local verificada puede realizarse sin intervención adicional sobre Windows, WSL o la red global.
