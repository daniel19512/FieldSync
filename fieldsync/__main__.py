import argparse
import sys

from sqlalchemy.exc import OperationalError

from .persistencia import (
    crear_motor_postgres,
    crear_motor_sqlite,
    inicializar_postgres,
    inicializar_sqlite,
    listar_tablas,
    verificar_conexion,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Gestiona las bases de datos de FieldSync.")
    parser.add_argument("motor", choices=("sqlite", "postgres"))
    parser.add_argument("accion", choices=("inicializar", "verificar", "tablas"))
    args = parser.parse_args()
    local = args.motor == "sqlite"
    nombre = "SQLite" if local else "PostgreSQL"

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
            else:
                print("\n".join(listar_tablas(motor)))
        finally:
            motor.dispose()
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
