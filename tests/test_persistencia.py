from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import URL, inspect, select, text
from sqlalchemy.exc import IntegrityError, OperationalError, StatementError
from muestras import PNG

from fieldsync.modelos import (
    Equipo,
    Evidencia,
    HistorialSincronizacion,
    Inspeccion,
    OperacionAplicada,
    OperacionPendiente,
    Tecnico,
)
from fieldsync.persistencia import (
    ConexionPostgres,
    crear_fabrica_sesiones,
    crear_motor_postgres,
    crear_motor_sqlite,
    inicializar_postgres,
    inicializar_sqlite,
    listar_tablas,
    verificar_conexion,
)


TABLAS_NEGOCIO = {"tecnicos", "equipos", "inspecciones", "evidencias"}


def crear_equipo(version, codigo=None):
    return Equipo(
        codigo_inventario=codigo or uuid4().hex,
        nombre="Compresor",
        ubicacion="Planta norte",
        version=version,
    )


def crear_inspeccion(version):
    return Inspeccion(
        tecnico=Tecnico(nombre_completo="Ana Pérez", version=version),
        equipo=crear_equipo(version),
        inspeccionada_en=datetime.now(UTC),
        resultado="operativo",
        version=version,
    )


def crear_evidencia(version, **cambios):
    datos = {
        "inspeccion": crear_inspeccion(version),
        "nombre_archivo": "tablero.png",
        "tipo_mime": "image/png",
        "tamano_bytes": len(PNG),
        "contenido": PNG,
        "version": version,
    }
    return Evidencia(**(datos | cambios))


def test_sqlite_inicializa_seis_tablas_y_configura_cada_conexion(sqlite):
    with sqlite.connect() as primera, sqlite.connect() as segunda:
        for conexion in (primera, segunda):
            assert conexion.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert conexion.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
            assert conexion.exec_driver_sql("PRAGMA busy_timeout").scalar_one() == 5000
    verificar_conexion(sqlite)
    assert Path(sqlite.url.database).is_file()
    assert set(listar_tablas(sqlite)) == TABLAS_NEGOCIO | {
        "cola_sincronizacion", "historial_sincronizacion",
    }


def test_postgres_inicializa_cinco_tablas(postgres):
    verificar_conexion(postgres)
    with postgres.connect() as conexion:
        assert conexion.scalar(text("SELECT current_schema()")).startswith("fieldsync_pruebas_")
    assert set(listar_tablas(postgres)) == TABLAS_NEGOCIO | {"operaciones_aplicadas"}


def test_inicializar_de_nuevo_conserva_los_datos(motor):
    sesiones = crear_fabrica_sesiones(motor)
    with sesiones.begin() as sesion:
        tecnico = Tecnico(nombre_completo="Ana Pérez", version=1)
        sesion.add(tecnico)
        sesion.flush()
        identificador = tecnico.id

    inicializar = inicializar_sqlite if motor.dialect.name == "sqlite" else inicializar_postgres
    inicializar(motor)
    with sesiones() as sesion:
        assert sesion.get(Tecnico, identificador).nombre_completo == "Ana Pérez"


def test_uuid_foto_fechas_y_relaciones_persisten_entre_sesiones(motor):
    sesiones = crear_fabrica_sesiones(motor)
    hora_colombia = datetime(2026, 12, 6, 9, 30, tzinfo=timezone(timedelta(hours=-5)))
    with sesiones.begin() as sesion:
        evidencia = crear_evidencia(
            1,
            creado_en=hora_colombia,
            nombre_archivo=r"C:\fotos\tablero.png",
        )
        sesion.add(evidencia)
        sesion.flush()
        identificador = evidencia.id
        assert isinstance(identificador, UUID)
        assert identificador.version == 4

    with sesiones() as sesion:
        guardada = sesion.get(Evidencia, identificador)
        assert "contenido" in inspect(guardada).unloaded
        assert guardada.id == identificador
        assert guardada.creado_en == guardada.modificado_en == hora_colombia.astimezone(UTC)
        assert guardada.creado_en.tzinfo is UTC
        assert guardada.contenido == PNG
        assert guardada.nombre_archivo == "tablero.png"
        assert guardada.inspeccion.equipo.nombre == "Compresor"
        assert guardada.inspeccion.tecnico.nombre_completo == "Ana Pérez"


def test_integridad_referencial(motor):
    sesiones = crear_fabrica_sesiones(motor)
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(Inspeccion(
            tecnico_id=uuid4(), equipo_id=uuid4(),
            inspeccionada_en=datetime.now(UTC), resultado="operativo", version=1,
        ))
    with sesiones.begin() as sesion:
        inspeccion = crear_inspeccion(1)
        sesion.add(inspeccion)
        sesion.flush()
        id_equipo = inspeccion.equipo_id
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.delete(sesion.get(Equipo, id_equipo))


def test_codigo_de_inventario_unico_incluso_tras_baja(motor):
    sesiones = crear_fabrica_sesiones(motor)
    codigo = uuid4().hex
    with sesiones.begin() as sesion:
        equipo = crear_equipo(1, codigo)
        equipo.eliminado_en = datetime.now(UTC)
        sesion.add(equipo)

    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(crear_equipo(1, codigo.upper()))


@pytest.mark.parametrize("cambios", [
    {"tamano_bytes": 0},
    {"tamano_bytes": len(PNG) + 1},
    {"tamano_bytes": 5_000_001, "contenido": PNG.ljust(5_000_001, b"\x00")},
    {"tipo_mime": "image/gif"},
])
def test_restricciones_de_evidencias(motor, cambios):
    sesiones = crear_fabrica_sesiones(motor)
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        inspeccion = crear_inspeccion(1)
        sesion.add(inspeccion)
        sesion.flush()
        # Ejecutar el INSERT directamente para poner a prueba los CHECK del motor.
        datos = dict(inspeccion_id=inspeccion.id, nombre_archivo="tablero.png", tipo_mime="image/png",
                     contenido=PNG, tamano_bytes=len(PNG), version=1)
        sesion.execute(Evidencia.__table__.insert().values(**(datos | cambios)))


def test_firma_de_evidencia_debe_coincidir_con_mime():
    with pytest.raises(ValueError, match="firma binaria"):
        crear_evidencia(1, tipo_mime="image/jpeg")


def test_orm_conserva_binario_y_metadatos_de_la_evidencia(motor):
    sesiones = crear_fabrica_sesiones(motor)
    with sesiones.begin() as s:
        foto = crear_evidencia(1)
        s.add(foto)
        s.flush()
        identificador = foto.id
    for campo, otro in (("contenido", PNG + bytes(1)), ("nombre_archivo", "otra.png"),
                        ("inspeccion_id", uuid4()), ("tipo_mime", "image/jpeg"), ("tamano_bytes", 99)):
        with pytest.raises(ValueError, match="UUID nuevo"), sesiones.begin() as s:
            setattr(s.get(Evidencia, identificador), campo, otro)
    with sesiones() as s:
        assert s.get(Evidencia, identificador).contenido == PNG


def test_fecha_sin_zona_horaria_se_rechaza(sqlite):
    sesiones = crear_fabrica_sesiones(sqlite)
    with pytest.raises(StatementError, match="zona horaria"), sesiones.begin() as sesion:
        sesion.add(Tecnico(nombre_completo="Ana Pérez", creado_en=datetime(2026, 12, 6)))


def test_version_pendiente_local(sqlite):
    sesiones = crear_fabrica_sesiones(sqlite)
    with sesiones.begin() as sesion:
        tecnico = Tecnico(nombre_completo="Ana Pérez")
        sesion.add(tecnico)
        sesion.flush()
        assert tecnico.version == 0
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(Tecnico(nombre_completo="Ana Pérez", version=-1))


def test_postgres_exige_version_positiva(postgres):
    sesiones = crear_fabrica_sesiones(postgres)
    for version in (None, 0):
        with pytest.raises(IntegrityError), sesiones.begin() as sesion:
            sesion.add(Tecnico(nombre_completo="Ana Pérez", version=version))


def test_una_excepcion_revierte_la_transaccion(motor):
    sesiones = crear_fabrica_sesiones(motor)
    identificador = uuid4()
    with pytest.raises(RuntimeError, match="Fallo simulado"), sesiones.begin() as sesion:
        sesion.add(Tecnico(id=identificador, nombre_completo="Ana Pérez", version=1))
        sesion.flush()
        raise RuntimeError("Fallo simulado")
    with sesiones() as sesion:
        assert sesion.get(Tecnico, identificador) is None


def test_cola_guarda_objetos_sin_binarios_y_versiones_validas(sqlite):
    sesiones = crear_fabrica_sesiones(sqlite)
    evidencia_id = uuid4()
    with sesiones.begin() as sesion:
        operacion = OperacionPendiente(
            entidad="evidencias", registro_id=evidencia_id, tipo="alta",
            version_base=0, datos={"nombre_archivo": "tablero.png"},
        )
        sesion.add(operacion)
        sesion.flush()
        assert operacion.operacion_id.version == 4
        assert operacion.estado == "pendiente"
    with sesiones() as sesion:
        assert sesion.scalar(select(OperacionPendiente)).datos == {"nombre_archivo": "tablero.png"}
    with pytest.raises(StatementError), sesiones.begin() as sesion:
        sesion.add(OperacionPendiente(
            entidad="evidencias", registro_id=evidencia_id, tipo="alta",
            version_base=0, datos={"contenido": PNG},
        ))
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(OperacionPendiente(
            entidad="evidencias", registro_id=evidencia_id, tipo="baja",
            version_base=None, datos={}, estado="en_envio", intentos=1,
        ))


def test_historial_exige_fecha_en_estados_terminales(sqlite):
    sesiones = crear_fabrica_sesiones(sqlite)
    with sesiones.begin() as sesion:
        ciclo = HistorialSincronizacion()
        sesion.add(ciclo)
        sesion.flush()
        assert ciclo.estado == "en_curso"
        assert ciclo.confirmadas == 0
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(HistorialSincronizacion(estado="completado"))


def test_recibo_central_exige_datos_del_resultado(postgres):
    sesiones = crear_fabrica_sesiones(postgres)
    id_operacion, id_registro = uuid4(), uuid4()
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(OperacionAplicada(
            operacion_id=id_operacion, entidad="equipos", registro_id=id_registro,
            resultado="aplicada", procesada_en=datetime.now(UTC),
        ))
    with sesiones.begin() as sesion:
        sesion.add(OperacionAplicada(
            operacion_id=id_operacion, entidad="equipos", registro_id=id_registro,
            resultado="aplicada", version_resultado=1, procesada_en=datetime.now(UTC),
        ))
    with pytest.raises(IntegrityError), sesiones.begin() as sesion:
        sesion.add(OperacionAplicada(operacion_id=id_operacion, entidad="equipos", registro_id=id_registro))


def test_sqlite_funciona_con_postgres_inaccesible(monkeypatch, tmp_path):
    intentos = []

    def sin_conexion(*args, **kwargs):
        intentos.append(True)
        raise psycopg.OperationalError("PostgreSQL inaccesible en la prueba")

    monkeypatch.setattr(ConexionPostgres, "connect", sin_conexion)
    central = crear_motor_postgres(URL.create("postgresql+psycopg", host="127.0.0.1"))
    local = crear_motor_sqlite(tmp_path / "sin_conexion.db")
    try:
        assert intentos == []
        with pytest.raises(OperationalError):
            verificar_conexion(central)
        inicializar_sqlite(local)
        sesiones = crear_fabrica_sesiones(local)
        with sesiones.begin() as sesion:
            sesion.add(Tecnico(nombre_completo="Ana Pérez"))
        with sesiones() as sesion:
            assert sesion.scalar(select(Tecnico)).nombre_completo == "Ana Pérez"
        assert intentos == [True]
    finally:
        local.dispose()
        central.dispose()
