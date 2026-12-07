# Arquitectura de FieldSync

La aplicación de escritorio usará SQLite como base de trabajo local para inspecciones de equipos industriales. PostgreSQL concentrará los cambios intercambiados entre clientes. La disponibilidad se evaluará mediante una consulta a PostgreSQL. La fase 3 implementa la persistencia del [modelo relacional aprobado](modelo_relacional.md). La fase 5 implementa el trabajador, el intercambio central y la gestión de conflictos del [protocolo de sincronización](sincronizacion.md).

## Componentes y responsabilidades

| Componente | Responsabilidad prevista |
| --- | --- |
| Interfaz de escritorio | CustomTkinter presenta los datos locales y recibe las acciones del técnico. Su hilo principal se encarga de actualizar los controles. |
| Lógica de aplicación | Valida las operaciones de equipos, inspecciones y evidencias y coordina la escritura local con el registro en la cola. |
| Persistencia local | SQLite guarda los datos de trabajo, los binarios de las fotografías, la cola de operaciones y el historial de sincronización. SQLAlchemy gestiona la conexión y las transacciones locales. |
| Cola persistente | Conserva las operaciones locales que deben enviarse. Su escritura comparte la transacción del cambio que la originó. |
| Sincronización | Un hilo de fondo comprueba el acceso al servidor, envía operaciones pendientes, recibe cambios centrales y registra resultados localmente. Usa sus propias sesiones de SQLAlchemy. |
| Persistencia central | PostgreSQL guarda las versiones centrales, las fotografías y los resultados de las operaciones procesadas. SQLAlchemy se conecta a través de Psycopg. PostgreSQL será el único servicio de Docker Compose. |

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
3. Al enviar una operación, el cliente reutiliza su UUID en cada reintento. PostgreSQL registra el resultado y el cambio de negocio en la misma transacción. Si se pierde la respuesta después de confirmar, el mismo UUID permite recuperar el resultado. SQLite retira de la cola la operación confirmada y actualiza la versión conocida.
4. PostgreSQL compara la versión base del envío con la versión central en la escritura. Ante una divergencia, el cliente conserva el cambio pendiente hasta que el técnico elija conservar su estado local sobre la versión central revisada o adoptar el estado central. Las bajas lógicas preservan las referencias a la fila original.
5. El hilo revisa UUID y versiones de las cuatro tablas centrales en cada ciclo. Descarga las filas nuevas o más recientes en orden de dependencias, difiere las que tienen cambios locales pendientes e incorpora las demás en SQLite sin generar nuevas operaciones de salida.
