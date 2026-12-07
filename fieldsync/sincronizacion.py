"""Coordinación local de Push, Pull y resolución de conflictos."""

import fcntl
import math
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Lock, Thread

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError

from .configuracion import intervalo_sincronizacion
from .intercambio import EDITABLES, MODELOS, Envio, aplicar_envio, leer_fila
from .modelos import Equipo, Evidencia, HistorialSincronizacion, Inspeccion, OperacionPendiente, Tecnico
from .multimedia import verificar_fotografia
from .persistencia import crear_fabrica_sesiones, crear_motor_postgres, inicializar_sqlite, verificar_conexion
from .servicios import ErrorNegocio, ServiciosLocales, _uuid
from .tipos import ahora_utc


Cola = OperacionPendiente
Historial = HistorialSincronizacion


def operaciones_de(entidad, registro_id):
    return select(Cola).where(Cola.entidad == entidad, Cola.registro_id == registro_id).order_by(Cola.orden)


def padres_listos(sesion, registro):
    if isinstance(registro, Evidencia):
        referencias = [(Inspeccion, registro.inspeccion_id)]
    elif isinstance(registro, Inspeccion):
        referencias = [(Tecnico, registro.tecnico_id), (Equipo, registro.equipo_id)]
    else:
        return True
    for modelo, identificador in referencias:
        padre = sesion.get(modelo, identificador)
        if padre is None or padre.version == 0 or sesion.scalar(operaciones_de(modelo.__tablename__, identificador).limit(1)):
            return False
        if not padres_listos(sesion, padre):
            return False
    return True


def diagnostico(error):
    """Devuelve solo diagnósticos aptos para historial, sin DSN ni parámetros."""
    if isinstance(error, DBAPIError):
        codigo = getattr(error.orig, "sqlstate", None) or ""
        mensaje = str(error.orig).lower()
        if codigo.startswith("28") or codigo == "3D000" or any(
            marca in mensaje for marca in ("authentication failed", "no password supplied", "does not exist")
        ):
            return "con_incidencias", "Revisa las credenciales, la base y el esquema configurados."
        if error.connection_invalidated or codigo.startswith("08") or codigo in ("57P01", "57P02", "57P03"):
            return "sin_conexion", "PostgreSQL inaccesible."
        if not codigo and error.orig.__class__.__module__.startswith("psycopg"):
            return "sin_conexion", "PostgreSQL inaccesible."
    return "con_incidencias", "Error de configuración, persistencia o espera de la base."


class MotorSincronizacion:
    def __init__(self, local, central=None):
        if local.dialect.name != "sqlite" or (central is not None and central.dialect.name != "postgresql"):
            raise ValueError("Se requieren SQLite local y PostgreSQL central.")
        self.local = local
        inicializar_sqlite(local)
        self._central = central
        self._central_propio = central is None
        self.lecturas = crear_fabrica_sesiones(local)
        self.escrituras = crear_fabrica_sesiones(local.execution_options(sqlite_escritura=True))
        self.archivo_control = Path(str(Path(local.url.database).resolve()) + "-sync.lock")
        self._parada = Event()
        self._hilo = None
        self._control_hilo = Lock()

    @property
    def central(self):
        if self._central is None:
            self._central = crear_motor_postgres()
        return self._central

    @contextmanager
    def _exclusivo(self):
        # flock también coordina un comando manual con un trabajador de otro proceso WSL.
        with self.archivo_control.open("a") as archivo:
            try:
                fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ErrorNegocio("El dispositivo ya tiene una sincronización o resolución en curso.") from None
            yield

    def _iniciar_ciclo(self):
        with self.escrituras.begin() as s:
            s.execute(update(Historial).where(Historial.estado == "en_curso").values(
                estado="interrumpido", finalizado_en=ahora_utc(), ultimo_error="Ciclo interrumpido.",
            ))
            s.execute(update(Cola).where(Cola.estado == "en_envio").values(estado="pendiente"))
            ciclo = Historial()
            s.add(ciclo)
            s.flush()
            return ciclo.id, s.scalar(select(func.max(Cola.orden))) or 0

    def _cerrar_ciclo(self, ciclo_id, estado, error):
        with self.escrituras.begin() as s:
            ciclo = s.get(Historial, ciclo_id)
            if estado == "completado" and (ciclo.descargas_diferidas or s.scalar(
                select(Cola.orden).where(Cola.estado == "en_conflicto").limit(1)
            )):
                estado = "con_incidencias"
            ciclo.estado = estado
            ciclo.finalizado_en = ahora_utc()
            if error:
                ciclo.ultimo_error = error
                s.execute(update(Cola).where(Cola.estado == "en_envio").values(estado="pendiente", ultimo_error=error))
            if error and estado in ("sin_conexion", "con_incidencias") and not any((
                ciclo.confirmadas, ciclo.descargadas, ciclo.conflictos, ciclo.descargas_diferidas,
            )):
                anterior = s.scalar(select(Historial).where(Historial.id < ciclo_id).order_by(Historial.id.desc()).limit(1))
                if anterior and anterior.estado == estado and anterior.ultimo_error == error:
                    anterior.finalizado_en = ciclo.finalizado_en
                    s.delete(ciclo)
        return estado

    def ciclo(self, cancelar=None):
        with self._exclusivo():
            ciclo_id, limite = self._iniciar_ciclo()
            estado, error = "completado", None
            try:
                verificar_conexion(self.central)
                self._push(ciclo_id, limite, cancelar)
                self._pull(ciclo_id, cancelar)
            except InterruptedError:
                estado, error = "interrumpido", "Parada solicitada."
            except (SQLAlchemyError, ValueError) as fallo:
                estado, error = diagnostico(fallo)
            return self._cerrar_ciclo(ciclo_id, estado, error)

    def _reclamar(self, orden):
        with self.escrituras.begin() as s:
            op = s.get(Cola, orden)
            if not op or op.estado != "pendiente" or op.version_base is None:
                return None
            primera = s.scalar(operaciones_de(op.entidad, op.registro_id).limit(1))
            registro = s.get(MODELOS[op.entidad], op.registro_id)
            if registro is None:
                raise ValueError("Falta el registro local de una operación.")
            if primera.orden != orden or not padres_listos(s, registro):
                return None
            op.estado = "en_envio"
            op.intentos += 1
            op.ultimo_error = None
            foto = registro.contenido if op.tipo == "alta" and isinstance(registro, Evidencia) else None
            return Envio(op.operacion_id, op.entidad, op.registro_id, op.tipo, op.version_base, op.datos, foto)

    def _confirmar(self, orden, envio, resultado, ciclo_id):
        with self.escrituras.begin() as s:
            op = s.get(Cola, orden)
            if not op or op.operacion_id != envio.operacion_id or op.estado != "en_envio":
                raise ValueError("Operación local inesperada.")
            ciclo = s.get(Historial, ciclo_id)
            if resultado.estado != "aplicada":
                op.estado = "en_conflicto"
                op.ultimo_error = resultado.error or f"Conflicto con versión central {resultado.version}."
                ciclo.conflictos += 1
                ciclo.ultimo_error = op.ultimo_error
                return
            s.get(MODELOS[op.entidad], op.registro_id).version = resultado.version
            sucesora = s.scalar(operaciones_de(op.entidad, op.registro_id).where(Cola.orden > orden).limit(1))
            if sucesora:
                if sucesora.version_base is not None or sucesora.intentos:
                    raise ValueError("La operación sucesora ya tiene un envío.")
                sucesora.version_base = resultado.version
            s.delete(op)
            ciclo.confirmadas += 1

    def _push(self, ciclo_id, limite, cancelar):
        for entidad in MODELOS:
            with self.lecturas() as s:
                ordenes = list(s.scalars(select(Cola.orden).where(
                    Cola.entidad == entidad, Cola.orden <= limite, Cola.estado == "pendiente",
                ).order_by(Cola.orden)))
            for orden in ordenes:
                self._comprobar_parada(cancelar)
                envio = self._reclamar(orden)
                if envio:
                    resultado = aplicar_envio(self.central, envio)
                    self._confirmar(orden, envio, resultado, ciclo_id)

    @staticmethod
    def _comprobar_parada(cancelar):
        if cancelar is not None and cancelar.is_set():
            raise InterruptedError

    def _aplicar_descarga(self, modelo, datos, ciclo_id):
        tabla = modelo.__table__
        identificador = datos["id"]
        if modelo is Evidencia and "contenido" in datos:
            try:
                verificar_fotografia(datos["contenido"], datos["tipo_mime"])
            except ValueError:
                with self.escrituras.begin() as s:
                    ciclo = s.get(Historial, ciclo_id)
                    ciclo.descargas_diferidas += 1
                    ciclo.ultimo_error = f"Fotografía central inválida. Revisar evidencia {identificador}."
                return
        with self.escrituras.begin() as s:
            ciclo = s.get(Historial, ciclo_id)
            if s.scalar(operaciones_de(tabla.name, identificador).limit(1)):
                ciclo.descargas_diferidas += 1
                return
            version = s.scalar(select(modelo.version).where(modelo.id == identificador))
            if version is not None and version >= datos["version"]:
                return
            try:
                with s.begin_nested():
                    if version is None:
                        s.execute(insert(tabla).values(**datos))
                    else:
                        s.execute(update(tabla).where(tabla.c.id == identificador).values(**datos))
            except IntegrityError:
                ciclo.descargas_diferidas += 1
                ciclo.ultimo_error = "Descarga diferida por una referencia o restricción local."
                return
            ciclo.descargadas += 1

    def _pull(self, ciclo_id, cancelar):
        for entidad, modelo in MODELOS.items():
            ultimo = None
            while True:
                self._comprobar_parada(cancelar)
                consulta = select(modelo.id, modelo.version).order_by(modelo.id).limit(128)
                if ultimo is not None:
                    consulta = consulta.where(modelo.id > ultimo)
                with self.central.connect() as c:
                    pagina = c.execute(consulta).all()
                if not pagina:
                    break
                for identificador, version in pagina:
                    self._comprobar_parada(cancelar)
                    with self.lecturas() as s:
                        conocida = s.scalar(select(modelo.version).where(modelo.id == identificador))
                        if conocida is not None and conocida >= version:
                            continue
                        pendiente = s.scalar(operaciones_de(entidad, identificador).limit(1)) is not None
                    if pendiente:
                        with self.escrituras.begin() as s:
                            s.get(Historial, ciclo_id).descargas_diferidas += 1
                        continue
                    with self.central.connect() as c:
                        datos = leer_fila(c, modelo, identificador, con_foto=not conocida)
                    if datos:
                        self._aplicar_descarga(modelo, datos, ciclo_id)
                ultimo = pagina[-1].id

    def pendientes(self, *, conflictos=False):
        consulta = select(Cola).order_by(Cola.orden)
        if conflictos:
            consulta = consulta.where(Cola.estado == "en_conflicto")
        with self.lecturas() as s:
            return [dict(orden=o.orden, operacion_id=o.operacion_id, entidad=o.entidad,
                         registro_id=o.registro_id, tipo=o.tipo, estado=o.estado, base=o.version_base,
                         intentos=o.intentos, error=o.ultimo_error) for o in s.scalars(consulta)]

    def disponibilidad(self):
        try:
            verificar_conexion(self.central)
        except (SQLAlchemyError, ValueError) as error:
            estado, motivo = diagnostico(error)
            return {"conexion": "offline" if estado == "sin_conexion" else "error", "error": motivo}
        return {"conexion": "online", "error": None}

    def historial(self):
        consulta = select(Historial).order_by(Historial.id.desc())
        with self.lecturas() as sesion:
            return list(sesion.scalars(consulta))

    def estado(self):
        try:
            with self._exclusivo():
                ocupado = False
        except ErrorNegocio:
            ocupado = True
        with self.lecturas() as s:
            ultimo = s.scalar(select(Historial).where(
                Historial.estado != "en_curso", Historial.detalle_resolucion.is_(None),
            ).order_by(Historial.id.desc()).limit(1))
            conexion = "desconocida"
            if ultimo:
                if ultimo.estado == "sin_conexion":
                    conexion = "offline"
                elif ultimo.estado == "completado" or ultimo.estado == "con_incidencias" and (
                    ultimo.conflictos or ultimo.descargas_diferidas or not ultimo.ultimo_error
                ):
                    conexion = "online"
            return dict(
                ultima_conectividad=conexion, en_curso=ocupado,
                resultado_ultimo_ciclo=ultimo.estado if ultimo else None,
                pendientes=s.scalar(select(func.count(Cola.orden))),
                conflictos=s.scalar(select(func.count(Cola.orden)).where(Cola.estado == "en_conflicto")),
                confirmadas=s.scalar(select(func.coalesce(func.sum(Historial.confirmadas), 0))),
                ultima_exitosa=s.scalar(select(func.max(Historial.finalizado_en)).where(
                    Historial.estado == "completado", Historial.detalle_resolucion.is_(None))),
                ultimo_error=s.scalar(select(Historial.ultimo_error).where(
                    Historial.ultimo_error.is_not(None)).order_by(Historial.id.desc()).limit(1)),
            )

    def iniciar(self, intervalo=None):
        if intervalo is None:
            intervalo = intervalo_sincronizacion()
        if not math.isfinite(intervalo) or intervalo <= 0:
            raise ValueError("El intervalo debe ser positivo y finito.")
        with self._control_hilo:
            if self._hilo and self._hilo.is_alive():
                return
            self._parada.clear()
            self._hilo = Thread(target=self._trabajar, args=(intervalo,), name="FieldSync")
            self._hilo.start()

    def _trabajar(self, intervalo):
        while not self._parada.is_set():
            espera = max(1.0, intervalo)
            try:
                if self.ciclo(self._parada) == "completado":
                    espera = intervalo
            except ErrorNegocio:
                pass  # Otro proceso tiene el turno del dispositivo.
            except (OSError, SQLAlchemyError):
                # Si SQLite tampoco está disponible, el siguiente ciclo vuelve a abrirla.
                pass
            self._parada.wait(espera)

    def detener(self, espera=25):
        with self._control_hilo:
            self._parada.set()
            if self._hilo:
                self._hilo.join(espera)
                if self._hilo.is_alive():
                    raise ErrorNegocio("El trabajador todavía está terminando una operación.")

    def _conflicto_local(self, operacion_id):
        with self.lecturas() as s:
            op = s.scalar(select(Cola).where(Cola.operacion_id == _uuid(operacion_id), Cola.estado == "en_conflicto"))
            if op is None:
                raise ErrorNegocio("La operación ya no está en conflicto.")
            modelo = MODELOS[op.entidad]
            local = leer_fila(s, modelo, op.registro_id)
            afectadas = [o.operacion_id for o in s.scalars(operaciones_de(op.entidad, op.registro_id))]
            return dict(operacion_id=op.operacion_id, entidad=op.entidad, registro_id=op.registro_id,
                        base=op.version_base, motivo=op.ultimo_error, local=local, afectadas=afectadas)

    def consultar_conflicto(self, operacion_id):
        detalle = self._conflicto_local(operacion_id)
        modelo = MODELOS[detalle["entidad"]]
        try:
            with self.central.connect() as c:
                detalle["central"] = leer_fila(c, modelo, detalle["registro_id"])
                if detalle["central"] is None and modelo is Equipo:
                    otro = c.scalar(select(Equipo.id).where(Equipo.codigo_inventario == detalle["local"]["codigo_inventario"]))
                    if otro:
                        detalle["equipo_con_el_mismo_codigo"] = leer_fila(c, Equipo, otro)
        except (SQLAlchemyError, ValueError) as error:
            detalle["error_consulta_central"] = diagnostico(error)[1]
        return detalle

    def resolver(self, operacion_id, preferencia, version_revisada):
        if preferencia not in ("local", "central"):
            raise ErrorNegocio("Selecciona local o central.")
        with self._exclusivo():
            detalle = self._conflicto_local(operacion_id)
            entidad, identificador = detalle["entidad"], detalle["registro_id"]
            modelo = MODELOS[entidad]
            local = detalle["local"]
            with self.central.connect() as c:
                central = leer_fila(c, modelo, identificador, con_foto=local["version"] == 0)
            if central is None:
                raise ErrorNegocio("El UUID está ausente en PostgreSQL. Revisa la integridad o el código de inventario. Se conserva el conflicto.")
            if central["version"] != version_revisada:
                raise ErrorNegocio("La versión central cambió. Revisa el conflicto nuevamente.")
            if preferencia == "central" and "contenido" in central:
                try:
                    verificar_fotografia(central["contenido"], central["tipo_mime"])
                except ValueError as error:
                    raise ErrorNegocio(str(error)) from None
            with self.escrituras.begin() as s:
                operaciones = list(s.scalars(operaciones_de(entidad, identificador)))
                if (not operaciones or operaciones[0].operacion_id != detalle["operacion_id"]
                        or operaciones[0].estado != "en_conflicto"
                        or [op.operacion_id for op in operaciones] != detalle["afectadas"]):
                    raise ErrorNegocio("Volvieron a cambiar las operaciones locales.")
                registro = s.get(modelo, identificador)
                if preferencia == "central":
                    s.execute(update(modelo.__table__).where(modelo.id == identificador).values(**central))
                else:
                    if detalle["motivo"] in ("unicidad", "integridad", "referencia", "restriccion", "datos_invalidos"):
                        raise ErrorNegocio("El cambio requiere corregir sus datos antes de reenviarlo.")
                    editables = EDITABLES[entidad]
                    inmutables = set(local) - set(editables) - {"creado_en", "modificado_en", "eliminado_en", "version"}
                    if any(local[campo] != central[campo] for campo in inmutables) or (
                        "contenido" in central and registro.contenido != central["contenido"]
                    ):
                        raise ErrorNegocio("Los datos inmutables difieren. Se conserva el conflicto.")
                    registro.version = central["version"]
                    registro.creado_en = central["creado_en"]
                    registro.modificado_en = ahora_utc()
                    datos = {campo: getattr(registro, campo) for campo in editables}
                    datos["modificado_en"] = registro.modificado_en
                    tipo = "actualizacion"
                    if registro.eliminado_en is not None:
                        tipo = "baja"
                        datos["eliminado_en"] = registro.eliminado_en
                    elif central["eliminado_en"] is not None or modelo is Evidencia:
                        tipo = "restauracion"
                        datos["eliminado_en"] = None
                    ServiciosLocales._encolar(s, registro, tipo, registro.version, datos)
                for op in operaciones:
                    s.delete(op)
                instante = ahora_utc()
                s.add(Historial(
                    iniciado_en=instante, finalizado_en=instante, estado="completado",
                    detalle_resolucion=f"{preferencia}: {entidad} {identificador}, operación {operacion_id}, "
                                      f"versión {version_revisada}, {len(operaciones)} operación(es).",
                ))

    def cerrar(self):
        self.detener()
        if self._central is not None and self._central_propio:
            self._central.dispose()
