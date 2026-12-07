# Requisitos de FieldSync

## Alcance

FieldSync se plantea como una aplicación de escritorio para técnicos que inspeccionan equipos industriales en lugares con conectividad limitada o inexistente. El alcance incluye la gestión de equipos, el registro y la consulta de inspecciones, la consulta y el registro de evidencias fotográficas, y el intercambio automático de cambios entre la base local y la base central.

La interfaz y la sincronización formarán parte de la misma aplicación. El despliegue previsto con Docker Compose se limita a PostgreSQL. Quedan fuera de esta entrega académica un portal web, una aplicación móvil y el uso de microservicios.

## Requisitos funcionales

| ID | Requisito | Resultado esperado |
| --- | --- | --- |
| RF-01 | Administrar equipos. | El técnico puede registrar, consultar, actualizar y dar de baja equipos sin conexión. |
| RF-02 | Registrar y consultar inspecciones. | El técnico puede registrar una inspección asociada a un equipo y consultarla desde la base local. |
| RF-03 | Adjuntar y consultar evidencias fotográficas. | El técnico puede adjuntar a una inspección fotos JPEG o PNG de hasta 5 MB por archivo y volver a abrir las evidencias almacenadas en SQLite sin conexión. |
| RF-04 | Registrar operaciones pendientes de sincronización. | Los cambios locales sincronizables quedan registrados en una cola persistente y pueden recuperarse después de reiniciar la aplicación. |
| RF-05 | Enviar y recibir cambios automáticamente. | Cuando PostgreSQL es accesible, la aplicación envía operaciones pendientes y descarga cambios centrales, incluidas las fotografías almacenadas en la base. |
| RF-06 | Detectar y resolver cambios concurrentes. | Si dos clientes modifican un registro desde la misma versión, la aplicación preserva el cambio local y permite decidir si se reenvía sobre la versión central revisada o se adopta el estado central. |
| RF-07 | Propagar eliminaciones lógicas. | Los registros dados de baja conservan la información de eliminación necesaria para que otros clientes incorporen la baja y la consulta habitual los oculte. |

## Requisitos no funcionales

| ID | Requisito | Resultado esperado |
| --- | --- | --- |
| RNF-01 | Autonomía local. | La aplicación puede iniciar, guardar cambios y consultar datos locales con PostgreSQL inaccesible. |
| RNF-02 | Atomicidad local. | La escritura del cambio y la inserción en la cola se confirman juntas en SQLite. Ante un fallo, se revierten ambas. |
| RNF-03 | Idempotencia. | Reprocesar una operación ya aplicada conserva el mismo efecto, incluso si el cliente perdió la confirmación anterior. |
| RNF-04 | Recuperación ante desconexiones. | Si se interrumpe la comunicación, se conserva la información local y puede reanudarse la sincronización cuando regresa el acceso a PostgreSQL. |
| RNF-05 | Capacidad de respuesta. | La interfaz permite seguir trabajando durante los intentos de conexión y las transferencias. |
| RNF-06 | Configuración y mantenibilidad. | Las credenciales se leen desde el entorno. El código distingue las responsabilidades de la interfaz, la persistencia y la sincronización. |

## Requisitos académicos

La temática A exige una solución híbrida que combine una base incrustada con una base en servidor. La demostración deberá mostrar trabajo sin Internet, persistencia tras reiniciar y sincronización automática al recuperar el acceso a PostgreSQL.

| Criterio | Peso | Evidencia prevista |
| --- | --- | --- |
| Funcionalidad | 25 % | Demostración de equipos, inspecciones y evidencias sin conexión, seguida de un intercambio de cambios con el servidor. |
| Complejidad técnica | 25 % | Pruebas de transacciones, reintentos, conflictos por versión y eliminación lógica. |
| Sustentación y explicación de la arquitectura y flujo de datos | 50 % | Diagrama y recorrido de una operación desde su captura hasta su aplicación en otro cliente, con explicación de los límites transaccionales y del comportamiento ante fallos. |

El [modelo relacional](modelo_relacional.md) y el [protocolo de sincronización](sincronizacion.md) detallan las reglas propuestas y quedan sujetos a aprobación antes de implementarse.
