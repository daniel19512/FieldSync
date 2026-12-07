import re
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Integer, LargeBinary, Text, Uuid, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

from .tipos import InstanteUTC, ObjetoJSON, ahora_utc
from .multimedia import verificar_fotografia


class Base(DeclarativeBase):
    pass


def longitud_texto(campo: str, maximo: int) -> CheckConstraint:
    return CheckConstraint(
        f"{campo} = trim({campo}) AND length({campo}) BETWEEN 1 AND {maximo}",
        name=f"{campo}_longitud",
    )


def version_inicial(contexto) -> int | None:
    # Un alta central debe proporcionar explícitamente su versión.
    return 0 if contexto.dialect.name == "sqlite" else None


def fecha_modificacion_inicial(contexto) -> datetime:
    return contexto.get_current_parameters()["creado_en"]


def normalizar_codigo_inventario(codigo: str) -> str:
    if not isinstance(codigo, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,40}", codigo.strip()):
        raise ValueError("El código de inventario admite letras ASCII, dígitos y guiones.")
    return codigo.strip().upper()


class RegistroSincronizable:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), default=version_inicial,
    )
    creado_en: Mapped[datetime] = mapped_column(InstanteUTC(), default=ahora_utc)
    modificado_en: Mapped[datetime] = mapped_column(
        InstanteUTC(), default=fecha_modificacion_inicial,
    )
    eliminado_en: Mapped[datetime | None] = mapped_column(InstanteUTC())

    @staticmethod
    def restricciones_version() -> tuple[CheckConstraint, CheckConstraint]:
        return (
            CheckConstraint("version >= 0", name="version_local").ddl_if(dialect="sqlite"),
            CheckConstraint("version >= 1", name="version_central").ddl_if(dialect="postgresql"),
        )


class Tecnico(RegistroSincronizable, Base):
    __tablename__ = "tecnicos"
    __table_args__ = (
        *RegistroSincronizable.restricciones_version(),
        longitud_texto("nombre_completo", 120),
    )

    nombre_completo: Mapped[str] = mapped_column(Text)
    inspecciones: Mapped[list["Inspeccion"]] = relationship(
        back_populates="tecnico", passive_deletes="all",
    )


class Equipo(RegistroSincronizable, Base):
    __tablename__ = "equipos"
    __table_args__ = (
        *RegistroSincronizable.restricciones_version(),
        longitud_texto("codigo_inventario", 40),
        longitud_texto("nombre", 120),
        longitud_texto("ubicacion", 160),
    )

    codigo_inventario: Mapped[str] = mapped_column(Text, unique=True)
    nombre: Mapped[str] = mapped_column(Text)
    ubicacion: Mapped[str] = mapped_column(Text)
    inspecciones: Mapped[list["Inspeccion"]] = relationship(
        back_populates="equipo", passive_deletes="all",
    )

    @validates("codigo_inventario")
    def normalizar_codigo(self, _, codigo: str) -> str:
        return normalizar_codigo_inventario(codigo)


class Inspeccion(RegistroSincronizable, Base):
    __tablename__ = "inspecciones"
    __table_args__ = (
        *RegistroSincronizable.restricciones_version(),
        CheckConstraint(
            "resultado IN ('operativo', 'requiere_mantenimiento', 'fuera_de_servicio')",
            name="resultado_valido",
        ),
        longitud_texto("observaciones", 2000),
        Index("ix_inspecciones_equipo_fecha", "equipo_id", "inspeccionada_en"),
        Index("ix_inspecciones_tecnico", "tecnico_id"),
    )

    tecnico_id: Mapped[UUID] = mapped_column(
        ForeignKey("tecnicos.id", onupdate="RESTRICT", ondelete="RESTRICT"),
    )
    equipo_id: Mapped[UUID] = mapped_column(
        ForeignKey("equipos.id", onupdate="RESTRICT", ondelete="RESTRICT"),
    )
    inspeccionada_en: Mapped[datetime] = mapped_column(InstanteUTC())
    resultado: Mapped[str] = mapped_column(Text)
    observaciones: Mapped[str | None] = mapped_column(Text)
    tecnico: Mapped[Tecnico] = relationship(back_populates="inspecciones")
    equipo: Mapped[Equipo] = relationship(back_populates="inspecciones")
    evidencias: Mapped[list["Evidencia"]] = relationship(
        back_populates="inspeccion", passive_deletes="all",
    )


class Evidencia(RegistroSincronizable, Base):
    __tablename__ = "evidencias"
    __table_args__ = (
        *RegistroSincronizable.restricciones_version(),
        longitud_texto("nombre_archivo", 255),
        CheckConstraint("tipo_mime IN ('image/jpeg', 'image/png')", name="tipo_mime_valido"),
        CheckConstraint("tamano_bytes BETWEEN 1 AND 5000000", name="tamano_permitido"),
        CheckConstraint(
            "typeof(contenido) = 'blob' AND length(contenido) = tamano_bytes",
            name="tamano_binario_sqlite",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint("octet_length(contenido) = tamano_bytes", name="tamano_binario_postgres")
        .ddl_if(dialect="postgresql"),
        Index("ix_evidencias_inspeccion", "inspeccion_id"),
    )

    inspeccion_id: Mapped[UUID] = mapped_column(
        ForeignKey("inspecciones.id", onupdate="RESTRICT", ondelete="RESTRICT"),
    )
    nombre_archivo: Mapped[str] = mapped_column(Text)
    tipo_mime: Mapped[str] = mapped_column(Text)
    tamano_bytes: Mapped[int] = mapped_column(Integer)
    contenido: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    inspeccion: Mapped[Inspeccion] = relationship(back_populates="evidencias")

    @validates("nombre_archivo", "inspeccion_id", "tamano_bytes", "tipo_mime", "contenido")
    def validar_fotografia(self, campo, valor):
        if inspect(self).has_identity and getattr(self, campo) != valor:
            raise ValueError("Para sustituir una evidencia se requiere un UUID nuevo.")
        if campo == "nombre_archivo":
            return valor.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if campo not in ("tipo_mime", "contenido"):
            return valor
        tipo_mime = valor if campo == "tipo_mime" else self.tipo_mime
        contenido = valor if campo == "contenido" else self.contenido
        if tipo_mime is not None and contenido is not None:
            verificar_fotografia(contenido, tipo_mime)
        return valor


ENTIDADES_SINCRONIZABLES = "entidad IN ('tecnicos', 'equipos', 'inspecciones', 'evidencias')"


class OperacionPendiente(Base):
    __tablename__ = "cola_sincronizacion"
    __table_args__ = (
        CheckConstraint(ENTIDADES_SINCRONIZABLES, name="entidad_valida"),
        CheckConstraint(
            "tipo IN ('alta', 'actualizacion', 'baja', 'restauracion')",
            name="tipo_valido",
        ),
        CheckConstraint(
            "entidad <> 'evidencias' OR tipo <> 'actualizacion'",
            name="evidencia_inmutable",
        ),
        CheckConstraint(
            "(version_base IS NULL AND tipo <> 'alta' AND estado = 'pendiente' AND intentos = 0) "
            "OR (version_base IS NOT NULL AND "
            "((tipo = 'alta' AND version_base = 0) OR (tipo <> 'alta' AND version_base > 0)))",
            name="base_segun_operacion",
        ),
        CheckConstraint(
            "estado IN ('pendiente', 'en_envio', 'en_conflicto') AND "
            "(estado = 'pendiente' OR intentos > 0)",
            name="estado_e_intentos",
        ),
        CheckConstraint("intentos >= 0", name="intentos_no_negativos"),
        CheckConstraint(
            "CASE WHEN json_valid(datos) THEN json_type(datos) = 'object' ELSE 0 END",
            name="datos_objeto_json",
        ),
        CheckConstraint("length(ultimo_error) <= 500", name="ultimo_error_longitud"),
        Index("ix_cola_registro_orden", "entidad", "registro_id", "orden"),
        {"sqlite_autoincrement": True},
    )

    orden: Mapped[int] = mapped_column(Integer, primary_key=True)
    operacion_id: Mapped[UUID] = mapped_column(Uuid, unique=True, default=uuid4)
    entidad: Mapped[str] = mapped_column(Text)
    registro_id: Mapped[UUID] = mapped_column(Uuid)
    tipo: Mapped[str] = mapped_column(Text)
    version_base: Mapped[int | None] = mapped_column(Integer)
    datos: Mapped[dict] = mapped_column(ObjetoJSON())
    estado: Mapped[str] = mapped_column(Text, server_default="pendiente")
    intentos: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    ultimo_error: Mapped[str | None] = mapped_column(Text)


class HistorialSincronizacion(Base):
    __tablename__ = "historial_sincronizacion"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('en_curso', 'completado', 'con_incidencias', 'sin_conexion', 'interrumpido')",
            name="estado_valido",
        ),
        CheckConstraint(
            "(estado = 'en_curso' AND finalizado_en IS NULL) OR "
            "(estado <> 'en_curso' AND finalizado_en IS NOT NULL)",
            name="fecha_segun_estado",
        ),
        CheckConstraint(
            "confirmadas >= 0 AND descargadas >= 0 AND conflictos >= 0 AND descargas_diferidas >= 0",
            name="conteos_no_negativos",
        ),
        CheckConstraint("length(ultimo_error) <= 500", name="ultimo_error_longitud"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    iniciado_en: Mapped[datetime] = mapped_column(InstanteUTC(), default=ahora_utc)
    finalizado_en: Mapped[datetime | None] = mapped_column(InstanteUTC())
    estado: Mapped[str] = mapped_column(Text, server_default="en_curso")
    confirmadas: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    descargadas: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    conflictos: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    descargas_diferidas: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    ultimo_error: Mapped[str | None] = mapped_column(Text)
    detalle_resolucion: Mapped[str | None] = mapped_column(Text)


class OperacionAplicada(Base):
    __tablename__ = "operaciones_aplicadas"
    __table_args__ = (
        CheckConstraint(ENTIDADES_SINCRONIZABLES, name="entidad_valida"),
        CheckConstraint(
            "resultado IN ('procesando', 'aplicada', 'conflicto_version', 'rechazada_integridad')",
            name="resultado_valido",
        ),
        CheckConstraint(
            "(resultado = 'aplicada' AND version_resultado IS NOT NULL AND version_resultado >= 1) "
            "OR (resultado = 'conflicto_version' AND version_resultado IS NOT NULL AND version_resultado >= 0) "
            "OR (resultado IN ('procesando', 'rechazada_integridad') AND version_resultado IS NULL)",
            name="version_segun_resultado",
        ),
        CheckConstraint(
            "(resultado = 'rechazada_integridad' AND codigo_error IS NOT NULL) "
            "OR (resultado <> 'rechazada_integridad' AND codigo_error IS NULL)",
            name="codigo_error_segun_resultado",
        ),
        longitud_texto("codigo_error", 64),
        CheckConstraint(
            "(resultado = 'procesando' AND procesada_en IS NULL) OR "
            "(resultado <> 'procesando' AND procesada_en IS NOT NULL)",
            name="fecha_segun_resultado",
        ),
    )

    operacion_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    huella_envio: Mapped[bytes | None] = mapped_column(LargeBinary)
    entidad: Mapped[str] = mapped_column(Text)
    registro_id: Mapped[UUID] = mapped_column(Uuid)
    resultado: Mapped[str] = mapped_column(Text, server_default="procesando")
    version_resultado: Mapped[int | None] = mapped_column(BigInteger)
    codigo_error: Mapped[str | None] = mapped_column(Text)
    procesada_en: Mapped[datetime | None] = mapped_column(InstanteUTC())


TABLAS_NEGOCIO = (Tecnico.__table__, Equipo.__table__, Inspeccion.__table__, Evidencia.__table__)
TABLAS_LOCALES = (*TABLAS_NEGOCIO, OperacionPendiente.__table__, HistorialSincronizacion.__table__)
TABLAS_CENTRALES = (*TABLAS_NEGOCIO, OperacionAplicada.__table__)
