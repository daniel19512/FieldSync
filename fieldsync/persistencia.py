import sqlite3
from os import environ
from pathlib import Path

import psycopg
from sqlalchemy import Connection, Engine, URL, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from .configuracion import ruta_sqlite, url_postgres
from .modelos import Base, TABLAS_CENTRALES, TABLAS_LOCALES


class ConexionPostgres(psycopg.Connection):
    # El proxy puede mantener TCP abierto aunque ya no entregue respuestas.
    espera_respuesta = 20

    def wait(self, gen, interval=0.1, timeout=None):
        limite = self.espera_respuesta if timeout is None else min(timeout, self.espera_respuesta)
        try:
            return super().wait(gen, interval=interval, timeout=limite)
        except psycopg.errors._WaitTimeout:
            self.close()
            raise psycopg.OperationalError("PostgreSQL no respondió a tiempo.") from None


def crear_motor_sqlite(ruta: Path | None = None) -> Engine:
    ruta = ruta_sqlite() if ruta is None else ruta
    ruta.parent.mkdir(parents=True, exist_ok=True)
    motor = create_engine(
        URL.create("sqlite+pysqlite", database=str(ruta)),
        connect_args={
            "autocommit": sqlite3.LEGACY_TRANSACTION_CONTROL,
            "isolation_level": None,
        },
    )
    event.listen(motor, "connect", configurar_conexion_sqlite)
    event.listen(motor, "begin", iniciar_transaccion_sqlite)
    return motor


def configurar_conexion_sqlite(conexion: sqlite3.Connection, _) -> None:
    conexion.create_function("casefold", 1, str.casefold, deterministic=True)
    cursor = conexion.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout = 5000")
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA journal_mode = WAL")
    finally:
        cursor.close()


def iniciar_transaccion_sqlite(conexion: Connection) -> None:
    # Reservar la escritura antes de consultar padres, versiones o la cola.
    escritura = conexion.get_execution_options().get("sqlite_escritura")
    conexion.exec_driver_sql("BEGIN IMMEDIATE" if escritura else "BEGIN")


def crear_motor_postgres(url: URL | None = None) -> Engine:
    url = url_postgres() if url is None else url
    opciones = url.query.get("options", environ.get("PGOPTIONS", ""))
    url = url.update_query_dict({"options": f"{opciones} -c statement_timeout=15000 -c lock_timeout=5000"})
    motor = create_engine(
        url,
        isolation_level="READ COMMITTED",
        connect_args={"connect_timeout": 4, "keepalives_idle": 5, "keepalives_interval": 2,
                      "keepalives_count": 3, "tcp_user_timeout": 10000},
        pool_pre_ping=True,
    )
    @event.listens_for(motor, "do_connect")
    def conectar(_dialecto, _registro, args, kwargs):
        return ConexionPostgres.connect(*args, **kwargs)

    return motor


def crear_fabrica_sesiones(motor: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=motor)


def inicializar_sqlite(motor: Engine) -> None:
    if motor.dialect.name != "sqlite":
        raise ValueError("La inicialización local requiere un motor SQLite.")
    with motor.execution_options(sqlite_escritura=True).begin() as conexion:
        Base.metadata.create_all(conexion, tables=TABLAS_LOCALES)
        columnas = inspect(conexion).get_columns("historial_sincronizacion")
        if not any(c["name"] == "detalle_resolucion" for c in columnas):
            conexion.exec_driver_sql("ALTER TABLE historial_sincronizacion ADD COLUMN detalle_resolucion TEXT")


def inicializar_postgres(motor: Engine) -> None:
    if motor.dialect.name != "postgresql":
        raise ValueError("La inicialización central requiere un motor PostgreSQL.")
    with motor.begin() as conexion:
        Base.metadata.create_all(conexion, tables=TABLAS_CENTRALES)
        if not any(c["name"] == "huella_envio" for c in inspect(conexion).get_columns("operaciones_aplicadas")):
            conexion.exec_driver_sql("ALTER TABLE operaciones_aplicadas ADD COLUMN IF NOT EXISTS huella_envio BYTEA")


def verificar_conexion(motor: Engine) -> None:
    with motor.connect() as conexion:
        conexion.execute(text("SELECT 1")).scalar_one()


def listar_tablas(motor: Engine) -> list[str]:
    with motor.connect() as conexion:
        return sorted(inspect(conexion).get_table_names())
