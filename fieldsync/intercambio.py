"""Operaciones centrales. Cada recibo y su escritura se confirman juntos."""

import json
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError

from .modelos import Equipo, Evidencia, Inspeccion, OperacionAplicada, Tecnico, normalizar_codigo_inventario
from .multimedia import verificar_fotografia
from .tipos import ahora_utc


MODELOS = {m.__tablename__: m for m in (Tecnico, Equipo, Inspeccion, Evidencia)}
EDITABLES = {
    "tecnicos": ("nombre_completo",),
    "equipos": ("nombre", "ubicacion"),
    "inspecciones": ("resultado", "observaciones"),
    "evidencias": (),
}
FECHAS = {"creado_en", "modificado_en", "eliminado_en", "inspeccionada_en"}


@dataclass(frozen=True)
class Envio:
    operacion_id: UUID
    entidad: str
    registro_id: UUID
    tipo: str
    base: int
    datos: dict
    foto: bytes | None = None

    def huella(self) -> bytes:
        campos = [self.entidad, str(self.registro_id), self.tipo, self.base, self.datos,
                  sha256(self.foto).hexdigest() if self.foto is not None else None]
        return sha256(json.dumps(campos, sort_keys=True, separators=(",", ":"),
                                 ensure_ascii=True, allow_nan=False).encode("ascii")).digest()


@dataclass(frozen=True)
class Resultado:
    estado: str
    version: int | None = None
    error: str | None = None


def leer_fila(conexion, modelo, identificador, *, con_foto=False):
    tabla = modelo.__table__
    columnas = [c for c in tabla.c if con_foto or c.name != "contenido"]
    fila = conexion.execute(select(*columnas).where(tabla.c.id == identificador)).mappings().one_or_none()
    return dict(fila) if fila is not None else None


def valores_envio(envio, tabla):
    datos = envio.datos.copy()
    if envio.tipo not in ("alta", "actualizacion", "baja", "restauracion"):
        raise ValueError("Tipo de operación desconocido")
    if envio.entidad == "evidencias" and envio.tipo == "actualizacion":
        raise ValueError("La evidencia es inmutable")
    if envio.foto is not None and (envio.entidad != "evidencias" or envio.tipo != "alta"):
        raise ValueError("Binario inesperado")
    if envio.tipo == "alta":
        campos = set(tabla.c.keys()) - {"id", "version", "contenido"}
        if set(datos) != campos or envio.base != 0:
            raise ValueError("Alta incompleta")
        if envio.entidad == "equipos":
            datos["codigo_inventario"] = normalizar_codigo_inventario(datos["codigo_inventario"])
    else:
        permitidos = set(EDITABLES[envio.entidad]) | {"modificado_en"}
        if envio.tipo in ("baja", "restauracion"):
            permitidos.add("eliminado_en")
            if "eliminado_en" not in datos or (datos["eliminado_en"] is None) != (envio.tipo == "restauracion"):
                raise ValueError("Marca de baja inválida")
        if not set(datos) <= permitidos or "modificado_en" not in datos or envio.base < 1:
            raise ValueError("Cambio inválido")
    for campo, valor in datos.items():
        if campo in FECHAS and valor is not None:
            instante = datetime.fromisoformat(valor)
            if instante.utcoffset() is None:
                raise ValueError("Fecha sin zona")
            datos[campo] = instante
        elif campo.endswith("_id"):
            datos[campo] = UUID(str(valor))
    if envio.entidad == "evidencias" and envio.tipo == "alta":
        verificar_fotografia(envio.foto, datos["tipo_mime"])
        datos["contenido"] = envio.foto
    return datos


def _escribir(conexion, envio):
    tabla = MODELOS[envio.entidad].__table__
    datos = valores_envio(envio, tabla)
    if envio.tipo == "alta":
        sentencia = insert(tabla).values(**datos, id=envio.registro_id, version=1)
        sentencia = sentencia.on_conflict_do_nothing(index_elements=[tabla.c.id])
    else:
        sentencia = update(tabla).where(tabla.c.id == envio.registro_id, tabla.c.version == envio.base)
        if envio.tipo == "actualizacion":
            sentencia = sentencia.where(tabla.c.eliminado_en.is_(None))
        sentencia = sentencia.values(**datos, version=tabla.c.version + 1)
    version = conexion.scalar(sentencia.returning(tabla.c.version))
    if version is not None:
        return Resultado("aplicada", version)
    actual = conexion.scalar(select(tabla.c.version).where(tabla.c.id == envio.registro_id))
    return Resultado("conflicto_version", actual or 0)


def aplicar_envio(motor, envio: Envio) -> Resultado:
    recibos = OperacionAplicada.__table__
    huella = envio.huella()
    with motor.begin() as conexion:
        reserva = insert(recibos).values(
            operacion_id=envio.operacion_id, entidad=envio.entidad, registro_id=envio.registro_id, huella_envio=huella,
        ).on_conflict_do_nothing(index_elements=[recibos.c.operacion_id])
        nuevo = conexion.scalar(reserva.returning(recibos.c.operacion_id))
        if nuevo is None:
            recibo = conexion.execute(select(recibos).where(recibos.c.operacion_id == envio.operacion_id)).one()
            if recibo.huella_envio is None:
                return Resultado("rechazada_integridad", error="recibo_sin_huella")
            if (recibo.huella_envio != huella or recibo.entidad != envio.entidad
                    or recibo.registro_id != envio.registro_id or recibo.resultado == "procesando"):
                return Resultado("rechazada_integridad", error="recibo_incompatible")
            return Resultado(recibo.resultado, recibo.version_resultado, recibo.codigo_error)
        try:
            with conexion.begin_nested():
                resultado = _escribir(conexion, envio)
        except IntegrityError as error:
            codigo = getattr(error.orig, "sqlstate", None)
            motivos = {"23505": "unicidad", "23503": "referencia", "23514": "restriccion"}
            resultado = Resultado("rechazada_integridad", error=motivos.get(codigo, "integridad"))
        except (DataError, ValueError, TypeError):
            resultado = Resultado("rechazada_integridad", error="datos_invalidos")
        conexion.execute(update(recibos).where(recibos.c.operacion_id == envio.operacion_id).values(
            resultado=resultado.estado, version_resultado=resultado.version,
            codigo_error=resultado.error, procesada_en=ahora_utc(),
        ))
    return resultado
