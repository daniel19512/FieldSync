# Modelo relacional de FieldSync

El modelo aprobado se implementa en la fase 3 con SQLAlchemy. FieldSync se orienta a inspecciones técnicas de equipos industriales en lugares sin conectividad continua. En una visita, el técnico debe poder identificar el equipo por su código de inventario, registrar su condición y conservar las fotografías de lo observado. SQLite contiene esos datos en el equipo de campo. PostgreSQL reunirá las copias sincronizadas de los distintos clientes.

## Convenciones y diferencias entre motores

| Tipo lógico | SQLite | PostgreSQL | Regla |
| --- | --- | --- | --- |
| UUID | `CHAR(32)` en hexadecimal | `UUID` | SQLAlchemy `Uuid`. El cliente genera UUID v4 al crear filas de negocio y operaciones, incluso sin red. |
| Entero | `INTEGER` | `INTEGER` para tamaños y `BIGINT` para versiones | Los contadores y versiones se verifican con los límites indicados en cada tabla. |
| Texto | `TEXT` | `TEXT` | Las longitudes, los textos obligatorios y los valores de catálogo se verifican mediante `CHECK`. |
| Instante | `TEXT` ISO 8601 en UTC, con formato fijo y sufijo `Z` | `TIMESTAMPTZ` | La capa de persistencia normaliza y convierte a UTC. La interfaz puede mostrar hora local. |
| Objeto JSON | `TEXT` con un objeto JSON validado | No se almacena | La aplicación valida la estructura según entidad y acción. |
| Binario | `BLOB` | `BYTEA` | SQLAlchemy `LargeBinary`. El límite se aplica mediante una restricción explícita de tamaño. |

Las columnas son `NOT NULL` salvo cuando se indica **Sí** en la columna «Nulo». Un guion en «Predeterminado» indica que el valor se suministra al escribir la fila. Los textos con intervalo `1–n` se guardan sin espacios en los extremos y deben contener al menos un carácter después de recortarlos. SQLite requiere habilitar `PRAGMA foreign_keys = ON` al abrir cada conexión, antes de empezar una transacción. [Claves foráneas en SQLite](https://www.sqlite.org/foreignkeys.html) · [Tipos de SQLAlchemy 2.0](https://docs.sqlalchemy.org/en/20/core/type_basics.html)

## Tablas compartidas por SQLite y PostgreSQL

### Campos comunes de negocio

Cada una de las cuatro entidades incorpora los siguientes campos.

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `id` | UUID | No | UUID v4 en cliente | Clave primaria e identidad global entre las dos bases. |
| `version` | Entero | No | `0` en SQLite | `CHECK version >= 0` local y `CHECK version >= 1` central. En SQLite, indica la última versión central confirmada o descargada, y `0` identifica un alta aún sin confirmar. PostgreSQL asigna `1` al alta y aumenta la versión en cada cambio aceptado. |
| `creado_en` | Instante | No | Ahora UTC al crear en el cliente | Fecha de creación del registro, conservada durante la sincronización. |
| `modificado_en` | Instante | No | Igual a `creado_en` al crear | Fecha del último cambio visible en la fila. Sirve para consulta y trazabilidad. |
| `eliminado_en` | Instante | Sí | `NULL` | Una fecha indica baja lógica. Se conserva la fila y su UUID. |

`version` y `modificado_en` pueden describir estados distintos en SQLite mientras existan operaciones pendientes. La versión indica la última confirmación central y los demás campos muestran el estado de trabajo local. Las fechas de los equipos de campo pueden estar desajustadas y se usan para trazabilidad, mientras que la comparación de versiones determina la concurrencia. La capa SQLAlchemy asigna la versión local `0` al insertar. Las escrituras de negocio futuras asignarán `modificado_en` explícitamente para que una confirmación que solo cambie la versión preserve la fecha de edición.

### `tecnicos`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `nombre_completo` | Texto | No | — | `CHECK` de 1–120 caracteres. Identifica al responsable en consultas e informes de inspección. |

La fila identifica al autor de una inspección. Personas distintas pueden tener el mismo nombre. En esta fase no se diseñan cuentas, contraseñas ni roles.

### `equipos`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `codigo_inventario` | Texto | No | — | `UNIQUE` y `CHECK` de 1–40 caracteres. La aplicación normaliza a mayúsculas y valida letras ASCII, dígitos y guiones. Las ediciones ordinarias conservan el código y este queda reservado incluso tras una baja. La corrección de un alta rechazada se trata en la resolución de conflictos. |
| `nombre` | Texto | No | — | `CHECK` de 1–120 caracteres. Nombre operativo del equipo. |
| `ubicacion` | Texto | No | — | `CHECK` de 1–160 caracteres. Sitio, área o referencia física que el técnico usa para localizarlo. |

El código de inventario permite distinguir activos de nombres similares en la misma instalación. Alcanzada la conexión, la unicidad central detecta dos altas independientes que usaron el mismo código. La corrección de ese caso se describe en el [protocolo de sincronización](sincronizacion.md).

### `inspecciones`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `tecnico_id` | UUID | No | — | FK inmediata a `tecnicos.id`, con `ON UPDATE RESTRICT` y `ON DELETE RESTRICT`. Identifica a quien realizó la visita. |
| `equipo_id` | UUID | No | — | FK inmediata a `equipos.id`, con `ON UPDATE RESTRICT` y `ON DELETE RESTRICT`. Identifica el activo inspeccionado. |
| `inspeccionada_en` | Instante | No | — | Momento de la visita, que puede ser anterior al registro de la inspección en la aplicación. |
| `resultado` | Texto | No | — | `CHECK` con `operativo`, `requiere_mantenimiento` o `fuera_de_servicio`. Describe la condición observada durante la visita. |
| `observaciones` | Texto | Sí | `NULL` | `CHECK` de 1–2000 caracteres cuando se informa. Registra hallazgos y contexto técnico. |

Las referencias se fijan al dar de alta la inspección. Así, una corrección de sus observaciones no cambia el equipo ni el técnico asociados. El resultado pertenece a la visita y permite conservar observaciones distintas del mismo equipo en el tiempo.

### `evidencias`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `inspeccion_id` | UUID | No | — | FK inmediata a `inspecciones.id`, con `ON UPDATE RESTRICT` y `ON DELETE RESTRICT`. |
| `nombre_archivo` | Texto | No | — | `CHECK` de 1–255 caracteres. La aplicación guarda el nombre base del archivo, sin ruta. |
| `tipo_mime` | Texto | No | — | `CHECK` con `image/jpeg` o `image/png` como formatos iniciales. La aplicación valida el formato a partir del contenido. |
| `tamano_bytes` | Entero | No | — | `CHECK` entre 1 y 5 000 000, inclusive. |
| `contenido` | Binario | No | — | `CHECK` de longitud en bytes igual a `tamano_bytes`. En SQLite se verifica además que el valor sea de clase `blob`. |

Se adopta un límite inicial de **5 MB decimales (5 000 000 bytes)** por fotografía. La comprobación de tamaño usa `length(contenido)` para BLOB en SQLite y `octet_length(contenido)` para BYTEA en PostgreSQL. La aplicación comprueba el formato y el tamaño antes de guardar, y la base vuelve a comprobar los bytes almacenados. [Funciones de SQLite](https://www.sqlite.org/lang_corefunc.html#length) · [Funciones de cadenas binarias de PostgreSQL](https://www.postgresql.org/docs/17/functions-binarystring.html)

El contenido y los metadatos del archivo se mantienen inmutables para cada UUID. Cambiar una fotografía requiere adjuntar otra evidencia con un UUID propio y dar de baja la anterior si corresponde. Al guardar los bytes con la fila se pueden confirmar la evidencia y su operación pendiente en una sola transacción, y la fotografía puede abrirse aunque el archivo original desaparezca del equipo. La cola guarda el UUID y los datos de la operación. El hilo lee de `evidencias.contenido` solo al enviar un alta. [Transferencia de fotografías](sincronizacion.md#transferencia-de-fotografías)

## Cardinalidades e integridad referencial

- Un técnico puede tener de cero a muchas inspecciones. Cada inspección tiene exactamente un técnico.
- Un equipo puede tener de cero a muchas inspecciones. Cada inspección se refiere a exactamente un equipo.
- Una inspección puede tener de cero a muchas evidencias. Cada evidencia se refiere a exactamente una inspección.
- Las bajas lógicas conservan las referencias y carecen de cascada. Un equipo dado de baja sigue identificando al activo de una visita histórica. En campo, el técnico inicia registros a partir de padres que ve activos. Si la baja se conoció después de la visita, PostgreSQL puede incorporar ese trabajo mientras exista la referencia histórica.

```mermaid
erDiagram
    TECNICOS ||--o{ INSPECCIONES : realiza
    EQUIPOS ||--o{ INSPECCIONES : recibe
    INSPECCIONES ||--o{ EVIDENCIAS : documenta

    TECNICOS {
        uuid id PK
        text nombre_completo
        int version
        instant creado_en
        instant modificado_en
        instant eliminado_en
    }
    EQUIPOS {
        uuid id PK
        text codigo_inventario UK
        text nombre
        text ubicacion
        int version
        instant creado_en
        instant modificado_en
        instant eliminado_en
    }
    INSPECCIONES {
        uuid id PK
        uuid tecnico_id FK
        uuid equipo_id FK
        instant inspeccionada_en
        text resultado
        text observaciones
        int version
        instant creado_en
        instant modificado_en
        instant eliminado_en
    }
    EVIDENCIAS {
        uuid id PK
        uuid inspeccion_id FK
        text nombre_archivo
        text tipo_mime
        int tamano_bytes
        binary contenido
        int version
        instant creado_en
        instant modificado_en
        instant eliminado_en
    }
```

El diagrama muestra las relaciones de negocio. Las tablas de soporte siguientes guardan eventos y referencias operativas.

## Tablas exclusivas de SQLite

### `cola_sincronizacion`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `orden` | Entero | No | Asignado por SQLite | PK `INTEGER PRIMARY KEY AUTOINCREMENT`. Orden local estable de edición para seleccionar pendientes. |
| `operacion_id` | UUID | No | UUID v4 en cliente | `UNIQUE`. Identificador compartido con PostgreSQL en cada intento. |
| `entidad` | Texto | No | — | `CHECK` con `tecnicos`, `equipos`, `inspecciones` o `evidencias`. |
| `registro_id` | UUID | No | — | Junto con `entidad`, identifica la fila de negocio y sirve como referencia al binario en altas de evidencias. |
| `tipo` | Texto | No | — | `CHECK` con `alta`, `actualizacion`, `baja` o `restauracion`. Para evidencias solo se admiten alta, baja y restauración. |
| `version_base` | Entero | Sí | `NULL` si hay una operación anterior pendiente | `CHECK` con `NULL` o un entero no negativo. `0` identifica un alta, y los demás tipos requieren una versión positiva cuando se asigna. Toda operación que ha salido a la red tiene una base fija. |
| `datos` | Objeto JSON | No | — | Instantánea con campos de negocio y fechas que requiere la acción. El alta incluye los campos no binarios necesarios para insertar, la actualización los campos editables, y la baja o restauración las fechas correspondientes. La aplicación valida el objeto. |
| `estado` | Texto | No | `pendiente` | `CHECK` con `pendiente`, `en_envio` o `en_conflicto`. Las operaciones confirmadas o descartadas salen de la cola. |
| `intentos` | Entero | No | `0` | `CHECK intentos >= 0`. Se incrementa antes de cada intento de envío. |
| `ultimo_error` | Texto | Sí | `NULL` | Código y detalle breve si falló el último intento, con un máximo de 500 caracteres. |

La referencia `(entidad, registro_id)` es polimórfica. Cada valor de `entidad` dirige a una tabla distinta, por lo que la existencia de la fila se verifica con la lógica de aplicación dentro de la misma transacción que crea o reclama la operación. `en_envio` y `en_conflicto` requieren base asignada e intentos positivos. Una base nula solo es válida para una operación sucesora pendiente con cero intentos.

### `historial_sincronizacion`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `id` | Entero | No | Asignado por SQLite | PK `INTEGER PRIMARY KEY`. Identifica un ciclo local. |
| `iniciado_en` | Instante | No | Ahora UTC | Inicio del ciclo. |
| `finalizado_en` | Instante | Sí | `NULL` | Hora de cierre del ciclo o de detección de su interrupción tras reiniciar. |
| `estado` | Texto | No | `en_curso` | `CHECK` con `en_curso`, `completado`, `con_incidencias`, `sin_conexion` o `interrumpido`. `finalizado_en` es nulo exactamente cuando está en curso. |
| `confirmadas` | Entero | No | `0` | `CHECK >= 0`. Operaciones confirmadas en SQLite durante el ciclo, incluidas las recuperadas tras perder una respuesta. |
| `descargadas` | Entero | No | `0` | `CHECK >= 0`. Filas centrales incorporadas durante el ciclo. |
| `conflictos` | Entero | No | `0` | `CHECK >= 0`. Operaciones que pasaron a conflicto o rechazo durante el ciclo. |
| `detalle_resolucion` | Texto | Sí | `NULL` | Auditoría de la decisión de conflicto. La inicialización añade la columna a los historiales de fase 4 y conserva las filas previas. |
| `descargas_diferidas` | Entero | No | `0` | `CHECK >= 0`. Filas cuya aplicación se aplazó por cambios pendientes o restricciones locales. |
| `ultimo_error` | Texto | Sí | `NULL` | Último código y detalle breve del ciclo, con un máximo de 500 caracteres. |

El historial permite explicar lo sucedido en una reconexión. Registra conteos y diagnósticos breves. Se actualiza junto con los resultados locales correspondientes y se evita incluir credenciales, fotografías y datos completos de inspección en los errores.

## Tabla exclusiva de PostgreSQL

### `operaciones_aplicadas`

| Campo | Tipo | Nulo | Predeterminado | Restricción y significado |
| --- | --- | --- | --- | --- |
| `operacion_id` | UUID | No | — | PK. Permite reconocer una operación aunque se vuelva a recibir tras un corte. |
| `entidad` | Texto | No | — | `CHECK` con las cuatro tablas de negocio. |
| `registro_id` | UUID | No | — | Identidad de la fila solicitada, incluso si se rechazó el alta. |
| `resultado` | Texto | No | `procesando` | `CHECK` con `procesando`, `aplicada`, `conflicto_version` o `rechazada_integridad`. `procesando` solo existe dentro de una transacción abierta. |
| `version_resultado` | Entero | Sí | `NULL` | Versión asignada si se aplicó (`>= 1`), versión observada en un conflicto (`>= 1`, o `0` si se constató ausencia), y `NULL` para los otros estados. |
| `codigo_error` | Texto | Sí | `NULL` | Código de 1–64 caracteres obligatorio para `rechazada_integridad`, por ejemplo `codigo_inventario_duplicado`. Nulo en los otros estados. |
| `huella_envio` | BYTEA | Sí | — | SHA-256 de 32 bytes del contenido de cada nuevo envío. Los recibos anteriores a la fase 7 conservan `NULL` y sus reintentos requieren revisión. |
| `procesada_en` | Instante | Sí | `NULL` | Hora central del resultado terminal. Nula solo en `procesando`. |

La PK impide contabilizar dos veces una misma solicitud. El resultado permite reproducir una confirmación o un rechazo aunque el registro de negocio haya cambiado desde entonces. Se conserva el resultado durante la vida del conjunto de datos. El patrón polimórfico también permite registrar altas rechazadas cuya fila nunca existió.

El siguiente diagrama recoge las tablas de soporte. `operacion_id` identifica el mismo envío en SQLite y PostgreSQL. Los motores no pueden imponer una FK entre esas bases y el historial guarda el resumen de cada ciclo, con independencia de qué operaciones sigan en la cola.

```mermaid
erDiagram
    COLA_SINCRONIZACION {
        int orden PK
        uuid operacion_id UK
        text entidad
        uuid registro_id
        text tipo
        int version_base
        json datos
        text estado
        int intentos
        text ultimo_error
    }
    HISTORIAL_SINCRONIZACION {
        int id PK
        instant iniciado_en
        instant finalizado_en
        text estado
        int confirmadas
        int descargadas
        int conflictos
        int descargas_diferidas
        text detalle_resolucion
        text ultimo_error
    }
    OPERACIONES_APLICADAS {
        uuid operacion_id PK
        text entidad
        uuid registro_id
        text resultado
        int version_resultado
        text codigo_error
        binary huella_envio
        instant procesada_en
    }
```

## Índices y normalización

| Índice | Uso |
| --- | --- |
| PK de las cuatro entidades y de las tablas de soporte | Búsqueda por UUID u orden local. El recorrido central ordenado por UUID usa la PK. |
| `UNIQUE equipos(codigo_inventario)` | Búsqueda por etiqueta de inventario y unicidad de activos incluso tras una baja. |
| `inspecciones(equipo_id, inspeccionada_en)` | Consulta cronológica de inspecciones de un activo. El prefijo permite buscar por la FK de equipo. |
| `inspecciones(tecnico_id)` | Localiza las inspecciones de un técnico y las referencias asociadas. |
| `evidencias(inspeccion_id)` | Lista evidencias de una visita sin cargar sus bytes en la consulta de listado. |
| `UNIQUE cola_sincronizacion(operacion_id)` y `cola_sincronizacion(entidad, registro_id, orden)` | Busca confirmaciones por UUID y determina la primera operación de cada registro y sus dependencias. |

Las tablas de negocio separan los hechos por entidad. La inspección guarda referencias al técnico y al equipo, de modo que evita repetir sus nombres y ubicaciones en cada visita. Tampoco almacena una lista de fotos en un campo multivalor. Los atributos descriptivos dependen de su clave de negocio, con una redundancia deliberada en `evidencias.tamano_bytes` derivada del binario para consultar tamaños sin cargar el contenido y comprobar la integridad del archivo. Las instantáneas de la cola son datos operativos temporales. Su copia de campos de negocio fija el contenido de un envío mientras la fila local sigue admitiendo ediciones.
