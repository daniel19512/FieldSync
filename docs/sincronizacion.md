# Protocolo de sincronización de FieldSync

La fase 5 implementa el intercambio en un hilo de fondo o mediante un ciclo manual. Cada cliente mantiene una SQLite independiente y se conecta a PostgreSQL con SQLAlchemy y Psycopg. La disponibilidad se comprueba con una consulta al servidor.

## Decisiones de diseño

- La descarga compara UUID y versiones en cada ciclo. Un cursor global requeriría ordenar confirmaciones concurrentes y persistir un registro de cambios. Un recorrido por las cuatro tablas de negocio evita esa infraestructura y es suficiente para la escala de la demostración. El costo crece con la cantidad de filas centrales, incluidas las bajas.
- La cola mantiene una operación por cambio local, en orden por registro. Enviar siempre el estado visible más reciente perdería la identidad de un envío anterior cuya confirmación se desconoce. Cada operación conserva los campos que modifica. Las fotos se transfieren por referencia a un binario inmutable.
- Una baja marca la fila y conserva sus relaciones. Así, una inspección registrada sin conexión puede incorporarse aunque el equipo se haya dado de baja mientras el técnico estaba en campo. La aplicación evita iniciar nuevas inspecciones sobre equipos o técnicos que ya ve de baja y nuevas evidencias sobre inspecciones que ya ve de baja.

## Un ciclo de sincronización

1. El hilo inicia un ciclo e intenta consultar PostgreSQL con un tiempo de espera acotado. Una consulta exitosa indica que la base central está accesible. Si falla la comunicación, registra el estado sin conexión y vuelve a intentarlo en un ciclo posterior. El fallo queda limitado al hilo de fondo.
2. Si hay acceso, recupera operaciones en envío que quedaron de una interrupción anterior y considera las operaciones pendientes que ya existían al inicio del ciclo. Selecciona las que cumplen el [orden de envío](#orden-de-sincronización) y realiza un intento por operación elegible durante el ciclo. Esto permite que la descarga avance aunque el técnico siga creando cambios.
3. Después compara los pares `(id, version)` de las cuatro tablas centrales con los datos locales y descarga las filas nuevas o más recientes, incluidas las bajas. Ante un conflicto o una descarga diferida puede procesar otros registros independientes. Si se corta la conexión, conserva el progreso ya confirmado y reintenta más tarde.
4. Cierra el ciclo en `historial_sincronizacion`. Un ciclo es `completado` si finaliza sin incidencias, `con_incidencias` si termina con conflictos, errores o descargas diferidas, y `sin_conexion` si la pérdida de comunicación impide terminarlo. En todos los casos conserva los conteos confirmados. Al reiniciar, el ciclo que quedó abierto se marca como `interrumpido` y sus operaciones se recuperan desde la cola persistente.

```mermaid
flowchart TD
    A[El técnico guarda en SQLite] --> B[Una transacción guarda el cambio y la operación]
    B --> C[El hilo inicia un ciclo y consulta PostgreSQL]
    I[Temporizador del hilo] --> C
    C --> D{Servidor accesible}
    D -->|No| E[Registra la interrupción y conserva la cola]
    E --> I
    D -->|Sí| F[Envía operaciones elegibles]
    F --> G[Registra confirmaciones y conflictos en SQLite]
    G --> H[Compara UUID y versiones y aplica descargas elegibles]
    H --> J[Cierra el ciclo y espera el siguiente]
    J --> I
```

## Cambios locales, estados y versiones

Una escritura del usuario lee y valida el registro y sus referencias en SQLite. En la misma transacción guarda el estado visible y agrega una operación a `cola_sincronizacion`. Un fallo antes del cierre revierte ambos cambios. El UUID de la operación se conserva en todos sus intentos. El CRUD local usa `BEGIN IMMEDIATE` antes de consultar las referencias y la cola. Las instantáneas guardan UUID como texto y fechas en UTC. El orden local se registra en `orden` y las fechas de negocio necesarias viajan en `datos`.

| Estado persistido | Uso y transición |
| --- | --- |
| `pendiente` | Espera turno, confirmación de dependencias o el siguiente intento. Pasa a `en_envio` cuando es elegible. |
| `en_envio` | El hilo fijó la base y registró el intento en SQLite antes de comunicarse con PostgreSQL. Una confirmación elimina la operación de la cola. Un fallo transitorio la devuelve a `pendiente` con error. Un resultado terminal de conflicto o rechazo la marca `en_conflicto`. |
| `en_conflicto` | Requiere una decisión explícita del usuario. Conserva los datos locales y bloquea las operaciones posteriores del mismo registro y las dependientes. Su resolución elimina o sustituye las operaciones afectadas de forma transaccional. |

Al reiniciar, las filas `en_envio` vuelven a `pendiente` con el mismo UUID, base y datos. Su envío pudo haber llegado a PostgreSQL. La dependencia de otra operación se calcula a partir de la cola y de las relaciones de negocio, de modo que una fila pendiente continúa en ese estado durante la espera.

El alta comienza con base `0`. Para un registro central ya conocido, la primera operación pendiente toma como base la última versión central guardada en SQLite. Si el técnico vuelve a editar el mismo registro antes de la confirmación, cada edición conserva su propio UUID, orden e instantánea de campos, y espera con base nula. Al confirmar la primera operación, una transacción en SQLite actualiza solo el campo `version` del registro, retira la operación de la cola, asigna la versión confirmada como base a la siguiente y actualiza el historial. Los campos visibles más recientes se conservan.

El hilo mantiene breves las transacciones de escritura locales y cierra la sesión que usó para preparar la solicitud antes de comunicarse con el servidor. Si el técnico edita mientras un envío está en curso, esa escritura agrega una operación sucesora y deja intacto el envío anterior. Las decisiones sobre la cola y la aplicación de descargas se vuelven a comprobar dentro de la transacción de escritura de SQLite. Las transacciones locales que escriben usan `BEGIN IMMEDIATE` para reservar la escritura antes de leer. Ante contención, se puede reintentar la transacción completa con espera acotada. [Transacciones de SQLite](https://www.sqlite.org/lang_transaction.html)

Un consumidor de `ServiciosLocales` puede usar `leer_para_edicion` para leer en una misma transacción el registro y el par formado por la versión central conocida y el último orden pendiente. Al pasar ese par como `revision_esperada` a la actualización, el servicio detecta si cambiaron los datos desde que se abrió el formulario.

## Aplicación central e idempotencia

Cada operación se procesa en **una transacción de PostgreSQL** con aislamiento `READ COMMITTED`.

1. Se intenta insertar su UUID en `operaciones_aplicadas` con estado interno `procesando` mediante `INSERT ... ON CONFLICT DO NOTHING`. Si el UUID ya existe, una consulta posterior de esa misma transacción lee el resultado terminal y compara la entidad, el registro y la huella SHA-256 del envío. Esta cubre la entidad, el UUID de registro, el tipo, la base, los campos en JSON canónico y el SHA-256 de los bytes si se adjuntaron. Solo una coincidencia recupera el resultado original. Una huella diferente o un recibo histórico sin huella dejan la operación local en conflicto para revisión y conservan el recibo original. La PK coordina los intentos concurrentes. [INSERT en PostgreSQL](https://www.postgresql.org/docs/17/sql-insert.html) · [Aislamiento READ COMMITTED de PostgreSQL](https://www.postgresql.org/docs/17/transaction-iso.html)
2. Una operación nueva valida el contenido y aplica control optimista. El alta exige base `0` y ausencia del UUID, e inserta la versión `1`. Si otra transacción ya insertó ese UUID, se registra un conflicto de versión. Para actualizar, dar de baja o restaurar, una escritura condicional compara UUID y versión base en la misma sentencia y, cuando coincide, incrementa la versión. Si no coincide, se lee la versión disponible y se registra `conflicto_version`. Las fechas describen los hechos y quedan fuera de la decisión de concurrencia.
3. Un punto de restauración interno permite revertir una escritura de negocio que infrinja una restricción y registrar `rechazada_integridad` con su código en la misma transacción. Los problemas transitorios, como un fallo de conexión o un bloqueo que obliga a reintentar, revierten la transacción central. El resultado terminal reemplaza `procesando` antes de confirmar. [SAVEPOINT en PostgreSQL](https://www.postgresql.org/docs/17/sql-savepoint.html)
4. Solo después del `COMMIT` central se comunica la confirmación al cliente. Si la red se corta después del `COMMIT`, el recibo sigue disponible y el mismo UUID recupera el resultado en el siguiente intento. Si el corte precedió a la confirmación y la transacción se revirtió, el mismo UUID permite aplicar la operación. Una respuesta central recibida seguida de un fallo al guardar localmente se recupera del mismo modo.

```mermaid
sequenceDiagram
    actor T as Técnico
    participant L as SQLite
    participant S as Hilo de sincronización
    participant P as PostgreSQL
    T->>L: Guarda cambio y operación O1 en una transacción
    S->>L: Registra el intento de O1 y lee su instantánea
    S->>P: Envía O1 con versión base 4
    P->>P: Confirma versión 5 y recibo O1 juntos
    P--xS: La confirmación se pierde por un corte de red
    T->>L: Guarda otra edición como O2
    S->>P: Reenvía O1 con la misma base y datos
    P-->>S: Devuelve el recibo de O1 con versión 5
    S->>L: Retira O1, asigna base 5 a O2 y conserva la edición local
    S->>P: Envía O2 con versión base 5
    P-->>S: Confirma el resultado de O2
```

## Orden de sincronización

**En el envío**, solo la primera operación pendiente de un registro puede avanzar. Para una inspección, sus técnicos y equipos deben existir en PostgreSQL y carecer de cola sin resolver. Para una evidencia se exige lo mismo de la inspección y de sus padres. El cliente comprueba estas condiciones a partir de las versiones locales confirmadas y de la cola. Una descarga o confirmación de cierta versión demuestra que el padre existe centralmente, incluso dado de baja. El orden de dependencias va de técnicos y equipos a inspecciones, y de inspecciones a evidencias. Los registros independientes pueden avanzar mientras otro espera.

**En la descarga**, se recorren las tablas en ese mismo orden. Se leen UUID y versiones de PostgreSQL en páginas ordenadas por UUID y se obtienen los datos completos de las filas nuevas o más recientes. Cada lectura de datos incluye su propia versión porque la fila pudo cambiar desde el listado, y el cliente valida esa versión al aplicarla. El siguiente ciclo empieza desde el principio. Un alta concurrente cuyo UUID quedó detrás de la página ya recorrida aparecerá en otro ciclo. La aplicación de una fila no depende de que toda la descarga termine.

Cada escritura de descarga vuelve a comprobar en SQLite que la fila siga siendo nueva o más reciente y que carezca de operaciones locales pendientes. Si el técnico empezó a editar durante la descarga, se difiere la escritura y se conserva su trabajo. También se difiere una fila si su padre todavía no está en SQLite o si su escritura choca con una restricción local. Las incidencias se registran en el historial y se reconsideran en el siguiente ciclo. Incorporar una fila central actualiza su versión local sin crear una operación de salida. Si una fila central está dada de baja, conserva sus datos y referencias. Las vistas de trabajo filtran las bajas y una inspección dada de baja deja ocultas sus evidencias de la vista habitual.

## Transferencia de fotografías

En el alta local se leen y validan el PNG o JPEG y su tamaño de hasta 5 000 000 bytes. SQLite guarda el contenido y la operación de alta en la misma transacción. La operación referencia la fila por UUID. Si se solicita la baja mientras queda un alta pendiente o incierta, se encola después y se conserva el binario para que el alta sea reproducible.

El hilo prepara en memoria una fotografía a la vez y cierra la transacción local antes de comunicarse con PostgreSQL. La transacción central verifica primero el UUID de la operación. Si la operación es nueva, envía los bytes como parámetro binario mediante Psycopg. PostgreSQL valida el tamaño y confirma conjuntamente los bytes, los metadatos y el resultado. Si la transacción se revirtió, el reintento vuelve a transmitir la foto completa con el mismo UUID. Si quedó confirmada, reutiliza el recibo central.

Al descargar una evidencia nueva se leen juntos su versión, metadatos y bytes y se guardan en una sola transacción local. Si la evidencia ya está confirmada localmente, los cambios de baja o restauración transfieren los metadatos, incluida la nueva versión, porque cada UUID identifica contenido inmutable. Si una foto central nueva tiene contenido inválido, el ciclo registra su UUID, difiere la descarga y continúa con los demás registros. Los listados consultan metadatos y la interfaz carga el BLOB cuando se abre una foto.

## Conflictos y operaciones dependientes

Una diferencia entre la versión base y la central deja la operación en `en_conflicto`. La fila de trabajo y las ediciones posteriores que ya existían permanecen en SQLite. La interfaz identifica el registro y presenta su estado local y el central más reciente cuando pueda consultarlo. Se detienen nuevas ediciones sobre ese mismo registro mientras se decide el conflicto. Las acciones en otras filas pueden continuar, aunque su envío queda aplazado si dependen de ese registro.

1. **Conservar el cambio local.** El técnico confirma que desea aplicar el estado local visible sobre la versión central que revisó. En una transacción de SQLite se actualiza la versión central conocida y se sustituyen la operación en conflicto y sus sucesoras del mismo registro por una nueva operación con UUID nuevo y base igual a esa versión. Se preservan los campos inmutables, como las referencias de la inspección y la fecha central de creación si la fila existe. Si el técnico conserva un estado activo frente a una baja central, confirma expresamente la restauración. Si conserva un estado de baja, se encola una baja basada en la versión central revisada. La baja o restauración de una evidencia solo modifica sus fechas y su versión. Si el servidor ya cambió otra vez, la nueva operación vuelve a detectar el conflicto.
2. **Conservar el cambio central.** Con confirmación explícita, el cliente descarta la operación en conflicto y las sucesoras del mismo registro, y aplica los datos y la versión centrales observados en una sola transacción local. Si corresponde una baja central, la incorpora conservando la fila que referencian sus dependientes. Esta decisión también permite que el ciclo siguiente actualice el registro si el servidor avanzó desde la revisión.

En ambas opciones, la transacción comprueba que la operación que se está resolviendo siga siendo la misma. Las operaciones de otras filas se conservan y su elegibilidad se recalcula después. Un padre restablecido mediante una operación nueva vuelve a liberar a sus dependientes cuando se confirma. Si se adopta la baja de un padre que ya existía en PostgreSQL, se pueden enviar las inspecciones o evidencias registradas antes de conocerla, conservando su referencia histórica.

**Alta rechazada por código duplicado.** El mismo código puede identificar dos UUID creados offline. El detalle del conflicto muestra el registro local y el equipo central que ocupa el código. Cuando el UUID local está ausente en PostgreSQL, las operaciones y sus dependientes quedan conservados. Corregir el código de un activo o fusionar dos identidades requiere una decisión de negocio adicional. Esa corrección asistida queda pendiente. También se conservan los conflictos cuya resolución local exigiría cambiar campos o bytes inmutables.

Las resoluciones de versión registran la preferencia, el UUID de operación, la entidad, el registro, la versión revisada y la cantidad de operaciones afectadas en `historial_sincronizacion.detalle_resolucion`. La auditoría se guarda en la transacción local de resolución.

## Transacciones ACID y consistencia eventual

| Propiedad | Aplicación en FieldSync |
| --- | --- |
| Atomicidad | SQLite guarda juntos la edición, la foto cuando corresponde y su operación. PostgreSQL confirma juntos el cambio de negocio y el recibo. |
| Consistencia | PK, FK y restricciones preservan identidades y referencias válidas en cada base. La lógica de aplicación controla reglas que abarcan varias tablas, como el orden de envío. |
| Aislamiento | SQLite serializa las escrituras locales breves. PostgreSQL compara la versión dentro de la escritura y coordina los intentos repetidos mediante la PK del recibo. |
| Durabilidad | Las operaciones confirmadas se guardan en la base correspondiente. Un reinicio recupera la cola local y un reintento consulta el resultado persistido en PostgreSQL. La implementación deberá conservar las garantías de durabilidad de ambos motores. |

La confirmación local y la central son dos transacciones independientes. Durante una desconexión, un cliente puede mostrar datos que el servidor y los otros clientes aún desconocen. Cuando se recupera el acceso, se resuelven los conflictos y se procesan las operaciones pendientes y las descargas diferidas, las copias convergen hacia las mismas versiones centrales. Este comportamiento se conoce como consistencia eventual.

## Escenarios para la sustentación

| Escenario | Secuencia esperada |
| --- | --- |
| Inspección con conexión | Se guarda localmente una inspección de un compresor. PostgreSQL confirma el alta en versión `1`. Otro cliente encuentra el UUID nuevo y descarga la inspección después de disponer de sus padres. |
| Visita sin Internet | El técnico registra una inspección y adjunta una foto de 3 MB. Tras reiniciar conserva la inspección, el BLOB y sus operaciones. Al reconectar, se confirma la inspección y luego se transfiere la foto. |
| Pérdida de confirmación | PostgreSQL confirma un cambio en un equipo de versión `4` a `5`, pero el cliente se desconecta antes de recibir respuesta. El reintento recupera la versión `5` con el mismo UUID. Una edición creada entretanto se envía después, con base `5`. |
| Ediciones concurrentes | Dos técnicos corrigen la ubicación del mismo equipo desde la versión `6`. La primera corrección confirma la versión `7`. La otra queda en conflicto con el trabajo local intacto. Si el técnico conserva su corrección, el nuevo envío parte de la versión `7`. |
| Baja durante una visita | El servidor registra la baja de una bomba mientras un cliente está sin conexión. La inspección capturada con el equipo todavía disponible en SQLite llega al servidor y conserva la referencia histórica a la bomba. El cliente incorpora posteriormente la baja. |

## Trabajador e historial

El ciclo toma un bloqueo exclusivo de archivo por SQLite mediante `flock` en WSL. El bloqueo cubre ciclos y resoluciones del dispositivo y permite al CRUD seguir usando transacciones breves. El hilo utiliza `threading.Event` para interrumpir la espera y comprueba la parada entre operaciones y filas. Cada ciclo recupera intentos interrumpidos, fija el máximo orden de cola que procesará y recorre el inventario central en páginas de 128 UUID. Los cambios posteriores al límite se consideran en el ciclo siguiente.

La conexión tiene un límite de cuatro segundos y las sentencias centrales tienen límites de cinco segundos de espera de bloqueo y quince de ejecución. Psycopg limita a veinte segundos cada espera de respuesta de una conexión establecida, incluso al comprobar una conexión reutilizada o al confirmar. Si expira, descarta la conexión y la cola conserva los envíos inciertos. Los fallos de integridad se registran como resultados terminales de la operación. Un fallo transitorio preserva la solicitud para el siguiente intento. Los ciclos offline consecutivos sin progreso se agrupan en el historial. `estado` lee el historial local y `estado --verificar` comprueba además el servidor en ese instante.

## Límites actuales

La comparación de metadatos en cada ciclo y la retención de bajas y recibos aumentan el uso de almacenamiento y el tiempo de sincronización al crecer el conjunto de datos. Los binarios incrementan el tamaño de las bases y se retransmiten completos si falla su transferencia. El protocolo presupone que las escrituras centrales pasan por la lógica de aplicación y que sus UUID, versiones y bajas se conservan. Restablecer o reemplazar una base central requeriría tratar la recuperación fuera de este protocolo. La regresión combina pruebas concurrentes con dos réplicas, fallos inyectados alrededor del COMMIT y una interrupción real opcional del contenedor del proyecto. La fase 7 verificó TCP en WSL y documentó las interrupciones en la [validación final](validacion_final.md).
