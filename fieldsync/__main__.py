import argparse
import json
import sys

from sqlalchemy.exc import OperationalError

from .demostracion import cargar_demostracion
from .persistencia import (
    crear_motor_postgres,
    crear_motor_sqlite,
    inicializar_postgres,
    inicializar_sqlite,
    listar_tablas,
    verificar_conexion,
)
from .servicios import ErrorNegocio, ServiciosLocales


def main() -> int:
    if sys.argv[1:2] == ["gui"]:
        from .gui import ejecutar

        return ejecutar(sys.argv[2:])
    if sys.argv[1:2] == ["sync"]:
        from .cli_sync import ejecutar
        return ejecutar(sys.argv[2:])
    parser = argparse.ArgumentParser(description="Gestiona las bases de datos de FieldSync.",
                                     epilog="Interfaz: python -m fieldsync gui. Sincronización: python -m fieldsync sync --help.")
    parser.add_argument("motor", choices=("sqlite", "postgres"))
    parser.add_argument("accion", choices=("inicializar", "verificar", "tablas", "demostracion", "estadisticas"))
    args = parser.parse_args()
    local = args.motor == "sqlite"
    nombre = "SQLite" if local else "PostgreSQL"
    if not local and args.accion in ("demostracion", "estadisticas"):
        parser.error("Esta operación está disponible únicamente en SQLite.")

    try:
        motor = crear_motor_sqlite() if local else crear_motor_postgres()
        try:
            if args.accion == "inicializar":
                inicializar = inicializar_sqlite if local else inicializar_postgres
                inicializar(motor)
                print(f"Tablas de FieldSync inicializadas en {nombre}.")
            elif args.accion == "verificar":
                verificar_conexion(motor)
                print(f"Conexión con {nombre} verificada.")
            elif args.accion == "tablas":
                print("\n".join(listar_tablas(motor)))
            elif args.accion == "demostracion":
                inicializar_sqlite(motor)
                cargar_demostracion(ServiciosLocales(motor))
                print("Datos ficticios de demostración preparados.")
            else:
                print(json.dumps(ServiciosLocales(motor).estadisticas(), ensure_ascii=False, indent=2))
        finally:
            motor.dispose()
    except ErrorNegocio as error:
        print(str(error), file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Configuración inválida de {nombre}. {error}", file=sys.stderr)
        return 1
    except (OSError, OperationalError):
        orientacion = (
            "Revisa la ruta y los permisos del archivo local."
            if local
            else "Revisa el estado del contenedor y las variables de PostgreSQL."
        )
        print(f"No se pudo completar la operación en {nombre}. {orientacion}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
