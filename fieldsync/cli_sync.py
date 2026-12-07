import argparse
import json
import signal
import sys
from threading import Event

from sqlalchemy.exc import SQLAlchemyError

from .persistencia import crear_motor_sqlite
from .servicios import ErrorNegocio
from .sincronizacion import MotorSincronizacion, diagnostico


def ejecutar(argumentos):
    parser = argparse.ArgumentParser(prog="python -m fieldsync sync")
    comandos = parser.add_subparsers(dest="accion", required=True)
    for nombre in ("ciclo", "pendientes", "conflictos"):
        comandos.add_parser(nombre)
    comandos.add_parser("estado").add_argument("--verificar", action="store_true")
    comandos.add_parser("conflicto").add_argument("operacion_id")
    resolver = comandos.add_parser("resolver")
    resolver.add_argument("operacion_id")
    resolver.add_argument("preferencia", choices=("local", "central"))
    resolver.add_argument("--version", type=int, required=True)
    comandos.add_parser("automatico").add_argument("--intervalo", type=float, help="Segundos entre ciclos.")
    args = parser.parse_args(argumentos)
    local = None
    sync = None
    try:
        local = crear_motor_sqlite()
        sync = MotorSincronizacion(local)
        if args.accion == "automatico":
            salir = Event()
            anterior = signal.signal(signal.SIGTERM, lambda *_: salir.set())
            try:
                sync.iniciar(args.intervalo)
                salir.wait()
            except KeyboardInterrupt:
                pass
            finally:
                signal.signal(signal.SIGTERM, anterior)
            return 0
        if args.accion == "ciclo":
            resultado = sync.ciclo()
            print(resultado)
            return 0 if resultado == "completado" else 1
        if args.accion == "estado":
            resultado = sync.estado()
            if args.verificar:
                resultado["comprobacion_actual"] = sync.disponibilidad()
        elif args.accion == "conflicto":
            resultado = sync.consultar_conflicto(args.operacion_id)
        elif args.accion == "resolver":
            sync.resolver(args.operacion_id, args.preferencia, args.version)
            resultado = "Resolución guardada."
        else:
            resultado = sync.pendientes(conflictos=args.accion == "conflictos")
        print(json.dumps(resultado, ensure_ascii=False, default=str, indent=2))
        return 0
    except (ErrorNegocio, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, SQLAlchemyError) as error:
        print(diagnostico(error)[1], file=sys.stderr)
        return 1
    finally:
        if sync is not None:
            sync.cerrar()
        if local is not None:
            local.dispose()
