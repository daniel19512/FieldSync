from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, case, func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import joinedload

from .modelos import Equipo, Evidencia, Inspeccion, OperacionPendiente, Tecnico
from .multimedia import MAX_BYTES_FOTO
from .persistencia import crear_fabrica_sesiones
from .tipos import ahora_utc


RESULTADOS = ("operativo", "requiere_mantenimiento", "fuera_de_servicio")


class ErrorNegocio(ValueError):
    """Error de validación o persistencia que puede mostrarse al usuario."""


def _uuid(valor: UUID | str) -> UUID:
    if isinstance(valor, UUID):
        return valor
    if isinstance(valor, str):
        try:
            return UUID(valor)
        except ValueError:
            pass
    raise ErrorNegocio("El identificador debe ser un UUID válido.")


def _texto(valor: str, campo: str, maximo: int) -> str:
    if not isinstance(valor, str) or not 1 <= len(valor.strip()) <= maximo or "\x00" in valor:
        raise ErrorNegocio(f"{campo} debe contener entre 1 y {maximo} caracteres.")
    return valor.strip()


def _resultado(valor: str) -> str:
    if valor not in RESULTADOS:
        raise ErrorNegocio("El resultado de la inspección no es válido.")
    return valor


def _observaciones(valor: str | None) -> str | None:
    return None if valor is None else _texto(valor, "Las observaciones", 2000)


def _instante(valor: datetime) -> datetime:
    if not isinstance(valor, datetime) or valor.utcoffset() is None:
        raise ErrorNegocio("La fecha debe incluir su zona horaria.")
    return valor.astimezone(UTC)


def _filtrar_bajas(consulta, modelo, incluir_bajas):
    if incluir_bajas:
        return consulta
    return consulta.where(modelo.eliminado_en.is_(None))


def _dato_json(valor):
    if isinstance(valor, UUID):
        return str(valor)
    if isinstance(valor, datetime):
        return valor.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return valor


class ServiciosLocales:
    """Operaciones de FieldSync sobre un motor SQLite ya inicializado."""

    def __init__(self, motor: Engine):
        if motor.dialect.name != "sqlite":
            raise ErrorNegocio("Las operaciones locales requieren un motor SQLite.")
        self._lecturas = crear_fabrica_sesiones(motor)
        self._escrituras = crear_fabrica_sesiones(motor.execution_options(sqlite_escritura=True))

    @contextmanager
    def _sesion(self, *, escritura=False):
        contexto = self._escrituras.begin() if escritura else self._lecturas()
        try:
            with contexto as sesion:
                yield sesion
        except IntegrityError:
            raise ErrorNegocio("No se pudo guardar el cambio porque incumple la integridad de los datos.") from None
        except OperationalError:
            raise ErrorNegocio("No se pudo acceder a la base local. Intenta nuevamente.") from None

    def _listar(self, consulta):
        with self._sesion() as sesion:
            return list(sesion.scalars(consulta))

    def _consultar(self, consulta):
        with self._sesion() as sesion:
            return sesion.scalar(consulta)

    @staticmethod
    def _activo(sesion, modelo, identificador):
        registro = sesion.get(modelo, _uuid(identificador))
        if registro is None or registro.eliminado_en is not None:
            raise ErrorNegocio(f"El registro de {modelo.__tablename__} debe existir y estar activo.")
        return registro

    @staticmethod
    def _encolar(sesion, registro, tipo, base, datos):
        # Los UUID y las fechas del JSON usan un formato que se puede reconstruir.
        sesion.add(OperacionPendiente(
            entidad=registro.__tablename__,
            registro_id=registro.id,
            tipo=tipo,
            version_base=base,
            datos={clave: _dato_json(valor) for clave, valor in datos.items()},
        ))

    def _alta(self, sesion, registro, *campos):
        sesion.add(registro)
        sesion.flush()
        datos = {
            campo: getattr(registro, campo)
            for campo in (*campos, "creado_en", "modificado_en", "eliminado_en")
        }
        self._encolar(sesion, registro, "alta", 0, datos)
        return registro.id

    @staticmethod
    def _revision(sesion, registro):
        orden = sesion.scalar(select(func.max(OperacionPendiente.orden)).where(
            OperacionPendiente.entidad == registro.__tablename__, OperacionPendiente.registro_id == registro.id,
        ))
        return registro.version, orden

    def leer_para_edicion(self, entidad, identificador):
        modelos = {"tecnicos": Tecnico, "equipos": Equipo, "inspecciones": Inspeccion}
        if entidad not in modelos:
            raise ErrorNegocio("Selecciona un técnico, equipo o inspección.")
        with self._sesion() as sesion:
            registro = self._activo(sesion, modelos[entidad], identificador)
            return registro, self._revision(sesion, registro)

    def _editar(self, sesion, registro, tipo="actualizacion", revision_esperada=None, **campos):
        if revision_esperada is not None and self._revision(sesion, registro) != revision_esperada:
            raise ErrorNegocio("El registro cambió. Revisa la versión actual antes de guardar.")
        pendientes = select(OperacionPendiente.estado).where(
            OperacionPendiente.entidad == registro.__tablename__,
            OperacionPendiente.registro_id == registro.id,
        ).order_by(OperacionPendiente.orden).limit(1)
        primera = sesion.scalar(pendientes)
        if primera == "en_conflicto":
            raise ErrorNegocio("El registro tiene un conflicto de sincronización pendiente.")
        cambios = {campo: valor for campo, valor in campos.items() if getattr(registro, campo) != valor}
        if not cambios:
            return
        if primera is None and registro.version == 0:
            raise ErrorNegocio("El registro local no tiene un alta en la cola de sincronización.")

        base = registro.version if primera is None else None
        registro.modificado_en = cambios.get("eliminado_en") or ahora_utc()
        for campo, valor in cambios.items():
            setattr(registro, campo, valor)
        self._encolar(sesion, registro, tipo, base, cambios | {"modificado_en": registro.modificado_en})

    def _dar_de_baja(self, modelo, identificador):
        with self._sesion(escritura=True) as sesion:
            registro = self._activo(sesion, modelo, identificador)
            self._editar(sesion, registro, "baja", eliminado_en=ahora_utc())

    def crear_tecnico(self, nombre_completo: str, *, identificador=None) -> UUID:
        tecnico = Tecnico(
            id=None if identificador is None else _uuid(identificador),
            nombre_completo=_texto(nombre_completo, "El nombre del técnico", 120),
        )
        with self._sesion(escritura=True) as sesion:
            return self._alta(sesion, tecnico, "nombre_completo")

    def consultar_tecnico(self, identificador, *, incluir_bajas=False) -> Tecnico | None:
        consulta = select(Tecnico).where(Tecnico.id == _uuid(identificador))
        return self._consultar(_filtrar_bajas(consulta, Tecnico, incluir_bajas))

    def listar_tecnicos(self, *, busqueda="", incluir_bajas=False) -> list[Tecnico]:
        consulta = select(Tecnico).order_by(Tecnico.nombre_completo, Tecnico.id)
        if busqueda.strip():
            consulta = consulta.where(
                func.casefold(Tecnico.nombre_completo).contains(busqueda.strip().casefold(), autoescape=True),
            )
        return self._listar(_filtrar_bajas(consulta, Tecnico, incluir_bajas))

    def actualizar_tecnico(self, identificador, nombre_completo: str, *, revision_esperada=None) -> None:
        nombre = _texto(nombre_completo, "El nombre del técnico", 120)
        with self._sesion(escritura=True) as sesion:
            self._editar(sesion, self._activo(sesion, Tecnico, identificador),
                         revision_esperada=revision_esperada, nombre_completo=nombre)

    def eliminar_tecnico(self, identificador) -> None:
        self._dar_de_baja(Tecnico, identificador)

    def crear_equipo(self, codigo_inventario: str, nombre: str, ubicacion: str, *, identificador=None) -> UUID:
        try:
            equipo = Equipo(
                id=None if identificador is None else _uuid(identificador),
                codigo_inventario=_texto(codigo_inventario, "El código de inventario", 40),
                nombre=_texto(nombre, "El nombre del equipo", 120),
                ubicacion=_texto(ubicacion, "La ubicación", 160),
            )
        except ValueError as error:
            raise ErrorNegocio(str(error)) from None

        with self._sesion(escritura=True) as sesion:
            existe = sesion.scalar(select(Equipo.id).where(Equipo.codigo_inventario == equipo.codigo_inventario))
            if existe is not None:
                raise ErrorNegocio("El código de inventario ya existe.")
            return self._alta(sesion, equipo, "codigo_inventario", "nombre", "ubicacion")

    def consultar_equipo(self, identificador, *, incluir_bajas=False) -> Equipo | None:
        consulta = select(Equipo).where(Equipo.id == _uuid(identificador))
        return self._consultar(_filtrar_bajas(consulta, Equipo, incluir_bajas))

    def listar_equipos(self, *, busqueda="", estado="activo") -> list[Equipo]:
        consulta = select(Equipo).order_by(Equipo.codigo_inventario)
        if estado == "activo":
            consulta = consulta.where(Equipo.eliminado_en.is_(None))
        elif estado == "de_baja":
            consulta = consulta.where(Equipo.eliminado_en.is_not(None))
        elif estado != "todos":
            raise ErrorNegocio("El estado debe ser activo, de_baja o todos.")
        if busqueda.strip():
            termino = busqueda.strip().casefold()
            consulta = consulta.where(or_(
                func.casefold(Equipo.codigo_inventario).contains(termino, autoescape=True),
                func.casefold(Equipo.nombre).contains(termino, autoescape=True),
                func.casefold(Equipo.ubicacion).contains(termino, autoescape=True),
            ))
        return self._listar(consulta)

    def actualizar_equipo(self, identificador, nombre: str, ubicacion: str, *, revision_esperada=None) -> None:
        nombre = _texto(nombre, "El nombre del equipo", 120)
        ubicacion = _texto(ubicacion, "La ubicación", 160)
        with self._sesion(escritura=True) as sesion:
            self._editar(sesion, self._activo(sesion, Equipo, identificador),
                         revision_esperada=revision_esperada, nombre=nombre, ubicacion=ubicacion)

    def eliminar_equipo(self, identificador) -> None:
        self._dar_de_baja(Equipo, identificador)

    def registrar_inspeccion(
        self, tecnico_id, equipo_id, inspeccionada_en: datetime, resultado: str,
        observaciones: str | None = None, *, identificador=None,
    ) -> UUID:
        inspeccion = Inspeccion(
            id=None if identificador is None else _uuid(identificador),
            tecnico_id=_uuid(tecnico_id), equipo_id=_uuid(equipo_id),
            inspeccionada_en=_instante(inspeccionada_en), resultado=_resultado(resultado),
            observaciones=_observaciones(observaciones),
        )
        with self._sesion(escritura=True) as sesion:
            self._activo(sesion, Tecnico, inspeccion.tecnico_id)
            self._activo(sesion, Equipo, inspeccion.equipo_id)
            return self._alta(
                sesion, inspeccion, "tecnico_id", "equipo_id", "inspeccionada_en", "resultado", "observaciones",
            )

    @staticmethod
    def _consulta_inspecciones(incluir_bajas=False):
        consulta = select(Inspeccion).options(
            joinedload(Inspeccion.tecnico, innerjoin=True),
            joinedload(Inspeccion.equipo, innerjoin=True),
        )
        return _filtrar_bajas(consulta, Inspeccion, incluir_bajas)

    def consultar_inspeccion(self, identificador, *, incluir_bajas=False) -> Inspeccion | None:
        consulta = self._consulta_inspecciones(incluir_bajas).where(Inspeccion.id == _uuid(identificador))
        return self._consultar(consulta)

    def listar_inspecciones(
        self, *, tecnico_id=None, equipo_id=None, desde=None, hasta=None,
        resultado=None, incluir_bajas=False, limite=None,
    ) -> list[Inspeccion]:
        consulta = self._consulta_inspecciones(incluir_bajas).order_by(
            Inspeccion.inspeccionada_en.desc(), Inspeccion.id,
        )
        if tecnico_id is not None:
            consulta = consulta.where(Inspeccion.tecnico_id == _uuid(tecnico_id))
        if equipo_id is not None:
            consulta = consulta.where(Inspeccion.equipo_id == _uuid(equipo_id))
        desde = None if desde is None else _instante(desde)
        hasta = None if hasta is None else _instante(hasta)
        if desde is not None and hasta is not None and desde >= hasta:
            raise ErrorNegocio("La fecha inicial debe ser anterior a la fecha final.")
        if desde is not None:
            consulta = consulta.where(Inspeccion.inspeccionada_en >= desde)
        if hasta is not None:
            consulta = consulta.where(Inspeccion.inspeccionada_en < hasta)
        if resultado is not None:
            consulta = consulta.where(Inspeccion.resultado == _resultado(resultado))
        if limite is not None:
            if type(limite) is not int or limite < 1:
                raise ErrorNegocio("El límite debe ser un entero positivo.")
            consulta = consulta.limit(limite)
        return self._listar(consulta)

    def actualizar_inspeccion(self, identificador, resultado: str, observaciones: str | None = None,
                             *, revision_esperada=None) -> None:
        resultado, observaciones = _resultado(resultado), _observaciones(observaciones)
        with self._sesion(escritura=True) as sesion:
            inspeccion = self._activo(sesion, Inspeccion, identificador)
            self._editar(sesion, inspeccion, revision_esperada=revision_esperada,
                         resultado=resultado, observaciones=observaciones)

    def eliminar_inspeccion(self, identificador) -> None:
        self._dar_de_baja(Inspeccion, identificador)

    @staticmethod
    def _foto(nombre_archivo, tipo_mime, contenido, identificador=None):
        if tipo_mime not in ("image/jpeg", "image/png"):
            raise ErrorNegocio("Solo se admiten fotografías JPEG y PNG.")
        if not isinstance(contenido, bytes) or not 1 <= len(contenido) <= MAX_BYTES_FOTO:
            raise ErrorNegocio("La fotografía debe contener entre 1 y 5 000 000 bytes.")
        if not isinstance(nombre_archivo, str):
            raise ErrorNegocio("Indica un nombre de archivo válido.")
        try:
            evidencia = Evidencia(
                id=None if identificador is None else _uuid(identificador),
                nombre_archivo=nombre_archivo,
                tipo_mime=tipo_mime, contenido=contenido, tamano_bytes=len(contenido),
            )
        except ValueError as error:
            raise ErrorNegocio(str(error)) from None
        _texto(evidencia.nombre_archivo, "El nombre del archivo", 255)
        return evidencia

    def _alta_evidencia(self, sesion, evidencia):
        return self._alta(sesion, evidencia, "inspeccion_id", "nombre_archivo", "tipo_mime", "tamano_bytes")

    def adjuntar_evidencia(self, inspeccion_id, nombre_archivo, tipo_mime, contenido, *, identificador=None) -> UUID:
        evidencia = self._foto(nombre_archivo, tipo_mime, contenido, identificador)
        evidencia.inspeccion_id = _uuid(inspeccion_id)
        with self._sesion(escritura=True) as sesion:
            self._activo(sesion, Inspeccion, evidencia.inspeccion_id)
            return self._alta_evidencia(sesion, evidencia)

    @staticmethod
    def _consulta_evidencias(consulta, incluir_bajas):
        if incluir_bajas:
            return consulta
        return consulta.join(Evidencia.inspeccion).where(
            Evidencia.eliminado_en.is_(None), Inspeccion.eliminado_en.is_(None),
        )

    def consultar_evidencia(self, identificador, *, incluir_bajas=False) -> Evidencia | None:
        consulta = select(Evidencia).where(Evidencia.id == _uuid(identificador))
        return self._consultar(self._consulta_evidencias(consulta, incluir_bajas))

    def listar_evidencias(self, inspeccion_id, *, incluir_bajas=False) -> list[Evidencia]:
        consulta = select(Evidencia).where(Evidencia.inspeccion_id == _uuid(inspeccion_id))
        consulta = consulta.order_by(Evidencia.creado_en, Evidencia.id)
        return self._listar(self._consulta_evidencias(consulta, incluir_bajas))

    def recuperar_fotografia(self, identificador, *, incluir_bajas=False) -> bytes | None:
        consulta = select(Evidencia.contenido).where(Evidencia.id == _uuid(identificador))
        return self._consultar(self._consulta_evidencias(consulta, incluir_bajas))

    def eliminar_evidencia(self, identificador) -> None:
        self._dar_de_baja(Evidencia, identificador)

    def sustituir_evidencia(self, identificador, nombre_archivo, tipo_mime, contenido) -> UUID:
        nueva = self._foto(nombre_archivo, tipo_mime, contenido)
        with self._sesion(escritura=True) as sesion:
            anterior = self._activo(sesion, Evidencia, identificador)
            self._activo(sesion, Inspeccion, anterior.inspeccion_id)
            nueva.inspeccion_id = anterior.inspeccion_id
            nuevo_id = self._alta_evidencia(sesion, nueva)
            self._editar(sesion, anterior, "baja", eliminado_en=ahora_utc())
            return nuevo_id

    def estadisticas(self) -> dict:
        estado = case((Equipo.eliminado_en.is_(None), "activo"), else_="de_baja")
        with self._sesion() as sesion:
            tecnicos = sesion.scalar(select(func.count(Tecnico.id)).where(Tecnico.eliminado_en.is_(None)))
            equipos = {"activo": 0, "de_baja": 0}
            equipos.update(sesion.execute(select(estado, func.count(Equipo.id)).group_by(estado)).all())
            resultados = dict.fromkeys(RESULTADOS, 0)
            resultados.update(sesion.execute(
                select(Inspeccion.resultado, func.count(Inspeccion.id)).group_by(Inspeccion.resultado),
            ).all())
            inspecciones = sesion.scalar(select(func.count(Inspeccion.id)))
            evidencias, tamano = sesion.execute(
                select(func.count(Evidencia.id), func.coalesce(func.sum(Evidencia.tamano_bytes), 0)),
            ).one()
            pendientes = sesion.scalar(select(func.count(OperacionPendiente.orden)))
        return {
            "tecnicos_activos": tecnicos, "equipos_activos": equipos["activo"],
            "equipos_por_estado": equipos, "inspecciones_totales": inspecciones,
            "inspecciones_por_resultado": resultados, "operaciones_pendientes": pendientes,
            "evidencias_almacenadas": evidencias, "evidencias_bytes": tamano,
        }
