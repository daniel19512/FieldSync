from os import environ
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL


RAIZ_PROYECTO = Path(__file__).resolve().parent.parent


def intervalo_sincronizacion() -> float:
    load_dotenv(RAIZ_PROYECTO / ".env")
    return float(environ.get("SYNC_INTERVALO", "5"))


def ruta_sqlite() -> Path:
    load_dotenv(RAIZ_PROYECTO / ".env")
    ruta = Path(environ.get("SQLITE_PATH", "data/fieldsync.db")).expanduser()
    return RAIZ_PROYECTO / ruta


def url_postgres() -> URL:
    load_dotenv(RAIZ_PROYECTO / ".env")
    usuario = environ.get("POSTGRES_USER")
    contrasena = environ.get("POSTGRES_PASSWORD")
    if not usuario or not contrasena:
        raise ValueError("Define POSTGRES_USER y POSTGRES_PASSWORD en el entorno o en .env.")

    try:
        puerto = int(environ.get("POSTGRES_PORT", "5432"))
    except ValueError:
        raise ValueError("POSTGRES_PORT debe ser un número entero.") from None
    if not 1 <= puerto <= 65535:
        raise ValueError("POSTGRES_PORT debe estar entre 1 y 65535.")

    return URL.create(
        "postgresql+psycopg",
        username=usuario,
        password=contrasena,
        host=environ.get("POSTGRES_HOST", "127.0.0.1"),
        port=puerto,
        database=environ.get("POSTGRES_DB", "fieldsync"),
    )
