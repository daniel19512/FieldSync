import json
from datetime import UTC, datetime

from sqlalchemy import DateTime, Text
from sqlalchemy.types import TypeDecorator


def ahora_utc() -> datetime:
    return datetime.now(UTC)


class InstanteUTC(TypeDecorator[datetime]):
    """Persiste instantes con zona horaria en PostgreSQL y como texto UTC en SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(Text())
        return dialect.type_descriptor(self.impl)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("Las fechas deben indicar su zona horaria.")
        instante = value.astimezone(UTC)
        if dialect.name == "sqlite":
            return instante.isoformat(timespec="microseconds").replace("+00:00", "Z")
        return instante

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "sqlite":
            value = datetime.fromisoformat(value)
        return value.astimezone(UTC)


class ObjetoJSON(TypeDecorator[dict]):
    """Guarda datos de operaciones como JSON textual sin contenido binario."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if not isinstance(value, dict):
            raise ValueError("Los datos de la operación deben ser un objeto JSON.")
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return json.loads(value)
