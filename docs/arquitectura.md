# Arquitectura preliminar de FieldSync

La aplicación de escritorio usará SQLite como base de trabajo local. PostgreSQL concentrará los cambios intercambiados entre clientes. La disponibilidad se evaluará intentando acceder a PostgreSQL, pues tener acceso a Internet no garantiza que la base central esté disponible.

## Componentes y responsabilidades

| Componente | Responsabilidad prevista |
| --- | --- |
| Interfaz de escritorio | CustomTkinter presenta los datos locales y recibe las acciones del técnico. Su hilo principal se encarga de actualizar los controles. |
| Lógica de aplicación | Valida las operaciones de equipos, inspecciones y evidencias y coordina la escritura local con el registro en la cola. |
| Persistencia local | SQLite guarda los datos de trabajo y la cola de operaciones. SQLAlchemy gestiona la conexión y las transacciones locales. |
| Cola persistente | Conserva las operaciones locales que deben enviarse. Su escritura comparte la transacción del cambio que la originó. |
| Sincronización | Un hilo de fondo comprueba el acceso al servidor, envía operaciones pendientes, recibe cambios centrales y registra resultados localmente. Usa sus propias sesiones de SQLAlchemy. |
| Persistencia central | PostgreSQL recibe operaciones y proporciona los cambios para otros clientes. SQLAlchemy se conecta a través de Psycopg. PostgreSQL será el único servicio de Docker Compose. |

## Flujo de datos previsto

```mermaid
flowchart LR
    A[Técnico] --> B[Interfaz CustomTkinter]
    B -->|Consultas y cambios| C[Lógica de aplicación]
    C -->|Devuelve datos locales| B

    subgraph LOCAL[SQLite en el equipo del técnico]
        D[(Datos locales)]
        Q[(Cola persistente)]
    end

    C -->|Consulta local| D
    C --> T[Transacción local de escritura]
    T -->|Guarda cambio| D
    T -->|Registra operación| Q

    Q -->|Operaciones pendientes| S[Hilo de sincronización]
    S -->|Envía operaciones| P[(PostgreSQL central)]
    P -->|Confirma operaciones y entrega cambios| S
    S -->|Registra confirmaciones| Q
    S -->|Aplica cambios recibidos| D
```

1. La interfaz consulta los datos locales. Cada cambio local sincronizable se guarda junto con su operación pendiente mediante una transacción de SQLite. La interfaz puede confirmar el guardado al técnico una vez completada esa transacción.
2. El hilo de fondo intenta acceder periódicamente a PostgreSQL. Si el servidor es inaccesible, conserva la cola y vuelve a intentar la comunicación en un ciclo posterior. Las transacciones locales se mantienen breves y las llamadas de red se ejecutan fuera de ellas.
3. Al enviar una operación, el cliente reutiliza su identificador en cada reintento. Como propuesta, PostgreSQL registrará el identificador de la operación procesada en la misma transacción que actualiza los datos. Si se pierde la respuesta después de la confirmación central, un reintento podrá recuperar el resultado sin repetir el cambio. SQLite marcará el envío como confirmado al recibir ese resultado.
4. Para detectar modificaciones concurrentes, el servidor compara la versión que el cliente tomó como base con la versión central. Si difieren, registra el conflicto para aplicar la política que se apruebe y conserva el cambio pendiente. Las bajas se intercambian mediante una marca de eliminación lógica.
5. El hilo incorpora en SQLite los cambios descargados sin volver a generar operaciones de salida para ellos. Si un cambio remoto coincide con una edición local pendiente, se conserva esa edición para detectar o resolver el conflicto. Como propuesta, el cliente guardará su posición de lectura en la misma transacción que aplica el lote descargado. El mecanismo central tendrá que ordenar los cambios confirmados sin omitir escrituras simultáneas.

## Decisiones pendientes de aprobación

- Entidades, relaciones, campos obligatorios y reglas de validación.
- Almacenamiento y transferencia de fotografías, incluidos los tamaños admitidos y el tratamiento de fallos durante el adjunto o la transferencia.
- Representación de versiones y bajas, dependencias entre operaciones y mecanismo central de seguimiento de cambios.
- Política de resolución de conflictos, incluida la actuación cuando un cliente edita un registro que otro dio de baja.
