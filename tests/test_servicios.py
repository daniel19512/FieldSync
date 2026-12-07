import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import event, inspect, select

from fieldsync.demostracion import cargar_demostracion
from fieldsync.modelos import OperacionPendiente, Tecnico
from fieldsync.persistencia import crear_fabrica_sesiones, crear_motor_sqlite
from fieldsync.servicios import ErrorNegocio, ServiciosLocales
from muestras import JPEG, PNG


VISITA = datetime(2026, 11, 8, 15, tzinfo=UTC)


@pytest.fixture
def servicios(sqlite):
    return ServiciosLocales(sqlite)


def alta_visita(servicios):
    tecnico = servicios.crear_tecnico("Ángela PÉREZ")
    equipo = servicios.crear_equipo("bomba-01", "Bomba centrífuga", "Estación MÉNDEZ")
    inspeccion = servicios.registrar_inspeccion(tecnico, equipo, VISITA, "operativo")
    return tecnico, equipo, inspeccion


def cola(motor, identificador=None):
    consulta = select(OperacionPendiente).order_by(OperacionPendiente.orden)
    if identificador is not None:
        consulta = consulta.where(OperacionPendiente.registro_id == identificador)
    with crear_fabrica_sesiones(motor)() as sesion:
        return list(sesion.scalars(consulta))


def test_altas_consultas_y_foto_por_uuid(servicios, sqlite):
    tecnico, equipo, inspeccion = alta_visita(servicios)
    evidencia = servicios.adjuntar_evidencia(inspeccion, r"C:\evidencias\bomba.png", "image/png", PNG)

    assert servicios.consultar_tecnico(str(tecnico)).nombre_completo == "Ángela PÉREZ"
    assert servicios.consultar_equipo(equipo).codigo_inventario == "BOMBA-01"
    visita = servicios.consultar_inspeccion(inspeccion)
    assert (visita.equipo.id, visita.tecnico.id) == (equipo, tecnico)
    foto = servicios.consultar_evidencia(evidencia)
    assert foto.nombre_archivo == "bomba.png"
    assert foto.tamano_bytes == len(PNG)
    assert "contenido" in inspect(foto).unloaded
    assert servicios.recuperar_fotografia(str(evidencia)) == PNG
    assert [item.id for item in servicios.listar_evidencias(inspeccion)] == [evidencia]
    assert "contenido" in inspect(servicios.listar_evidencias(inspeccion)[0]).unloaded

    operaciones = cola(sqlite)
    assert [op.entidad for op in operaciones] == ["tecnicos", "equipos", "inspecciones", "evidencias"]
    assert all(op.tipo == "alta" and op.version_base == 0 and op.estado == "pendiente" for op in operaciones)
    assert all(op.operacion_id.version == 4 for op in operaciones)
    assert len({op.operacion_id for op in operaciones}) == 4
    assert operaciones[2].datos["tecnico_id"] == str(tecnico)
    assert operaciones[2].datos["inspeccionada_en"] == "2026-11-08T15:00:00.000000Z"
    assert operaciones[3].registro_id == evidencia
    assert "contenido" not in operaciones[3].datos
    assert operaciones[3].datos["inspeccion_id"] == str(inspeccion)


def test_ediciones_y_bajas_preservan_relaciones_e_historial(servicios, sqlite):
    tecnico, equipo, inspeccion = alta_visita(servicios)
    evidencia = servicios.adjuntar_evidencia(inspeccion, "bomba.png", "image/png", PNG)
    servicios.actualizar_tecnico(tecnico, "Ángela Pérez Torres")
    servicios.actualizar_equipo(equipo, "Bomba centrífuga", "Estación nueva")
    servicios.actualizar_inspeccion(inspeccion, "requiere_mantenimiento", "Revisar el sello.")

    servicios.eliminar_equipo(equipo)
    servicios.eliminar_tecnico(tecnico)
    assert servicios.consultar_tecnico(tecnico) is None
    assert servicios.consultar_equipo(equipo) is None
    assert servicios.consultar_equipo(equipo, incluir_bajas=True).codigo_inventario == "BOMBA-01"
    historica = servicios.listar_inspecciones(equipo_id=equipo)[0]
    assert historica.tecnico.nombre_completo == "Ángela Pérez Torres"
    assert historica.equipo.ubicacion == "Estación nueva"
    assert historica.resultado == "requiere_mantenimiento"
    assert historica.observaciones == "Revisar el sello."
    assert historica.version == 0
    servicios.eliminar_inspeccion(inspeccion)
    assert servicios.consultar_inspeccion(inspeccion) is None
    assert servicios.listar_inspecciones(equipo_id=equipo, incluir_bajas=True)[0].id == inspeccion
    assert servicios.consultar_evidencia(evidencia) is None
    assert servicios.listar_evidencias(inspeccion) == []
    assert servicios.recuperar_fotografia(evidencia, incluir_bajas=True) == PNG
    servicios.eliminar_evidencia(evidencia)
    assert servicios.consultar_evidencia(evidencia, incluir_bajas=True).eliminado_en is not None
    assert [op.tipo for op in cola(sqlite, equipo)] == ["alta", "actualizacion", "baja"]
    assert cola(sqlite, equipo)[1].datos.keys() == {"ubicacion", "modificado_en"}


def test_sustitucion_crea_uuid_nuevo_y_conserva_original(servicios, sqlite):
    _, _, visita = alta_visita(servicios)
    anterior = servicios.adjuntar_evidencia(visita, "bomba.png", "image/png", PNG)
    nuevo = servicios.sustituir_evidencia(anterior, "bomba.jpg", "image/jpeg", JPEG)
    assert anterior != nuevo
    assert servicios.recuperar_fotografia(nuevo) == JPEG
    assert servicios.recuperar_fotografia(anterior) is None
    assert servicios.recuperar_fotografia(anterior, incluir_bajas=True) == PNG
    assert [op.tipo for op in cola(sqlite, anterior)] == ["alta", "baja"]
    assert [op.tipo for op in cola(sqlite, nuevo)] == ["alta"]
    assert "contenido" not in cola(sqlite, nuevo)[0].datos


@pytest.mark.parametrize(("metodo", "datos", "opciones", "mensaje"), [
    ("crear_tecnico", (" ",), {}, "nombre del técnico"),
    ("crear_tecnico", ("x" * 121,), {}, "nombre del técnico"),
    ("crear_equipo", ("B1", "Bomba", None), {}, "ubicación"),
    ("crear_equipo", ("B/1", "Bomba", "Norte"), {}, "código de inventario"),
    ("consultar_equipo", ("no-es-uuid",), {}, "UUID"),
    ("listar_equipos", (), {"estado": "averiado"}, "estado"),
])
def test_validaciones_de_entrada(servicios, sqlite, metodo, datos, opciones, mensaje):
    with pytest.raises(ErrorNegocio, match=mensaje):
        getattr(servicios, metodo)(*datos, **opciones)
    assert cola(sqlite) == []


def test_validaciones_de_referencias_unicidad_y_resultados(servicios, sqlite):
    tecnico, equipo, visita = alta_visita(servicios)
    with pytest.raises(ErrorNegocio, match="ya existe"):
        servicios.crear_equipo(" BOMBA-01 ", "Otra bomba", "Norte")
    with pytest.raises(ErrorNegocio, match="tecnicos"):
        servicios.registrar_inspeccion(uuid4(), equipo, VISITA, "operativo")
    with pytest.raises(ErrorNegocio, match="resultado"):
        servicios.registrar_inspeccion(tecnico, equipo, VISITA, "desconocido")
    with pytest.raises(ErrorNegocio, match="zona horaria"):
        servicios.registrar_inspeccion(tecnico, equipo, VISITA.replace(tzinfo=None), "operativo")
    servicios.eliminar_equipo(equipo)
    with pytest.raises(ErrorNegocio, match="equipos"):
        servicios.registrar_inspeccion(tecnico, equipo, VISITA, "operativo")
    servicios.eliminar_inspeccion(visita)
    with pytest.raises(ErrorNegocio, match="inspecciones"):
        servicios.adjuntar_evidencia(visita, "bomba.png", "image/png", PNG)
    assert len(cola(sqlite)) == 5


@pytest.mark.parametrize(("mime", "contenido", "mensaje"), [
    ("image/gif", b"GIF89a", "JPEG y PNG"),
    ("image/png", JPEG, "firma binaria"),
    ("image/png", b"", "5 000 000"),
    ("image/png", b"\x89PNG\r\n\x1a\n", "dañada"),
    ("image/jpeg", JPEG[:-10], "dañada"),
    ("image/png", PNG[:-1], "dañada"),
    ("image/png", PNG[:-13] + bytes([PNG[-13] ^ 1]) + PNG[-12:], "dañada"),
    ("image/png", PNG.ljust(5_000_001, b"0"), "5 000 000"),
])
def test_fotografias_invalidas_no_escriben_en_la_cola(servicios, sqlite, mime, contenido, mensaje):
    _, _, visita = alta_visita(servicios)
    with pytest.raises(ErrorNegocio, match=mensaje):
        servicios.adjuntar_evidencia(visita, "foto.png", mime, contenido)
    assert servicios.listar_evidencias(visita) == []
    assert len(cola(sqlite)) == 3


def test_rollback_del_registro_si_falla_la_cola(servicios, sqlite):
    with sqlite.begin() as conexion:
        conexion.exec_driver_sql(
            "CREATE TRIGGER fallo_cola BEFORE INSERT ON cola_sincronizacion "
            "BEGIN SELECT RAISE(ABORT, 'fallo inducido de cola'); END"
        )
    with pytest.raises(ErrorNegocio, match="integridad"):
        servicios.crear_tecnico("Técnico de prueba")
    assert servicios.listar_tecnicos() == []
    assert cola(sqlite) == []


def test_rollback_de_cola_si_falla_el_negocio_al_confirmar(servicios, sqlite):
    _, equipo, _ = alta_visita(servicios)
    with sqlite.begin() as conexion:
        conexion.exec_driver_sql(
            "CREATE TABLE prueba_integridad (tecnico_id CHAR(32) "
            "REFERENCES tecnicos(id) DEFERRABLE INITIALLY DEFERRED)"
        )
        conexion.exec_driver_sql(
            "CREATE TRIGGER fallo_equipo AFTER UPDATE ON equipos "
            "BEGIN INSERT INTO prueba_integridad VALUES ('tecnico inexistente'); END"
        )
    with pytest.raises(ErrorNegocio, match="integridad"):
        servicios.actualizar_equipo(equipo, "Cambio rechazado", "Estación MÉNDEZ")
    assert servicios.consultar_equipo(equipo).nombre == "Bomba centrífuga"
    assert [op.tipo for op in cola(sqlite, equipo)] == ["alta"]


def test_sustitucion_revierte_ambas_evidencias_si_falla_la_baja(servicios, sqlite):
    _, _, visita = alta_visita(servicios)
    anterior = servicios.adjuntar_evidencia(visita, "original.png", "image/png", PNG)
    with sqlite.begin() as conexion:
        conexion.exec_driver_sql(
            "CREATE TRIGGER fallo_baja BEFORE INSERT ON cola_sincronizacion WHEN NEW.tipo = 'baja' "
            "BEGIN SELECT RAISE(ABORT, 'fallo inducido de baja'); END"
        )
    with pytest.raises(ErrorNegocio, match="integridad"):
        servicios.sustituir_evidencia(anterior, "sustituta.jpg", "image/jpeg", JPEG)
    assert [item.id for item in servicios.listar_evidencias(visita, incluir_bajas=True)] == [anterior]
    assert len(cola(sqlite)) == 4


def test_ediciones_con_base_central_e_inmutabilidad_del_envio(servicios, sqlite):
    identificador = uuid4()
    sesiones = crear_fabrica_sesiones(sqlite)
    with sesiones.begin() as sesion:
        sesion.add(Tecnico(id=identificador, nombre_completo="Nombre central", version=4))
    servicios.actualizar_tecnico(identificador, "Primera edición")
    primera = cola(sqlite, identificador)[0]
    with sesiones.begin() as sesion:
        envio = sesion.get(OperacionPendiente, primera.orden)
        envio.estado = "en_envio"
        envio.intentos = 1
    servicios.actualizar_tecnico(identificador, "Segunda edición")
    servicios.actualizar_tecnico(identificador, "Segunda edición")
    servicios.actualizar_tecnico(identificador, "Tercera edición")
    operaciones = cola(sqlite, identificador)
    assert [op.version_base for op in operaciones] == [4, None, None]
    assert [op.datos["nombre_completo"] for op in operaciones] == [
        "Primera edición", "Segunda edición", "Tercera edición",
    ]
    assert operaciones[0].operacion_id == primera.operacion_id
    assert operaciones[0].datos == primera.datos
    assert operaciones[0].estado == "en_envio"
    assert operaciones[0].intentos == 1
    assert servicios.consultar_tecnico(identificador).version == 4
    with sesiones.begin() as sesion:
        sesion.get(OperacionPendiente, primera.orden).estado = "en_conflicto"
    with pytest.raises(ErrorNegocio, match="conflicto"):
        servicios.actualizar_tecnico(identificador, "Cuarta edición")
    assert len(cola(sqlite, identificador)) == 3


def test_escrituras_concurrentes_agregan_operaciones_sin_perder_ediciones(servicios, sqlite):
    tecnico = servicios.crear_tecnico("Técnico inicial")
    with ThreadPoolExecutor(max_workers=2) as hilos:
        list(hilos.map(lambda nombre: servicios.actualizar_tecnico(tecnico, nombre), ("Edición A", "Edición B")))
    operaciones = cola(sqlite, tecnico)
    assert [op.version_base for op in operaciones] == [0, None, None]
    assert {op.datos["nombre_completo"] for op in operaciones[1:]} == {"Edición A", "Edición B"}
    assert servicios.consultar_tecnico(tecnico).nombre_completo == operaciones[-1].datos["nombre_completo"]


def test_filtros_join_estadisticas_y_lecturas_sin_encolar(servicios, sqlite):
    tecnico, equipo, inicial = alta_visita(servicios)
    otro = servicios.crear_tecnico("Técnico de prueba")
    baja = servicios.crear_equipo("motor-02", "Motor eléctrico", "Taller")
    siguiente = servicios.registrar_inspeccion(otro, equipo, VISITA + timedelta(days=1), "fuera_de_servicio")
    foto = servicios.adjuntar_evidencia(inicial, "foto.jpg", "image/jpeg", JPEG)
    servicios.eliminar_equipo(baja)
    servicios.eliminar_inspeccion(inicial)
    servicios.eliminar_evidencia(foto)
    cantidad = len(cola(sqlite))
    sentencias = []

    def capturar(_conexion, _cursor, sql, _parametros, _contexto, _multiple):
        sentencias.append(sql.upper())

    event.listen(sqlite, "before_cursor_execute", capturar)
    try:
        assert [item.id for item in servicios.listar_tecnicos(busqueda="ángela pérez")] == [tecnico]
        assert servicios.listar_equipos(busqueda="%") == []
        for termino in ("bomba-01", "CENTRÍFUGA", "méndez"):
            assert [item.id for item in servicios.listar_equipos(busqueda=termino)] == [equipo]
        assert [item.id for item in servicios.listar_equipos(estado="de_baja")] == [baja]
        assert [item.id for item in servicios.listar_inspecciones(
            tecnico_id=otro, desde=VISITA, hasta=VISITA + timedelta(days=2), resultado="fuera_de_servicio",
        )] == [siguiente]
        assert servicios.listar_inspecciones(hasta=VISITA) == []
        assert servicios.listar_inspecciones(limite=1)[0].id == siguiente
        assert [item.id for item in servicios.listar_inspecciones(equipo_id=equipo, incluir_bajas=True)] == [
            siguiente, inicial,
        ]
        estadisticas = servicios.estadisticas()
    finally:
        event.remove(sqlite, "before_cursor_execute", capturar)
    assert estadisticas == {
        "tecnicos_activos": 2, "equipos_activos": 1, "equipos_por_estado": {"activo": 1, "de_baja": 1},
        "inspecciones_totales": 2,
        "inspecciones_por_resultado": {"operativo": 1, "requiere_mantenimiento": 0, "fuera_de_servicio": 1},
        "operaciones_pendientes": cantidad, "evidencias_almacenadas": 1, "evidencias_bytes": len(JPEG),
    }
    assert any("JOIN " in sql for sql in sentencias)
    assert any("SUM(" in sql and "CONTENIDO" not in sql for sql in sentencias)
    assert any("GROUP BY" in sql for sql in sentencias)
    assert len(cola(sqlite)) == cantidad


def test_demostracion_y_cola_persisten_al_reabrir(servicios, sqlite):
    cargar_demostracion(servicios)
    operaciones = [op.operacion_id for op in cola(sqlite)]
    sqlite.dispose()
    reabierto = crear_motor_sqlite(Path(sqlite.url.database))
    try:
        local = ServiciosLocales(reabierto)
        cargar_demostracion(local)
        assert [op.operacion_id for op in cola(reabierto)] == operaciones
        assert len(operaciones) == 9
        assert local.estadisticas()["inspecciones_totales"] == 3
    finally:
        reabierto.dispose()


def test_crud_local_no_intenta_conectar_a_postgres_ni_a_red(servicios, sqlite, monkeypatch):
    def conexion_prohibida(*args, **kwargs):
        pytest.fail("El CRUD local intentó usar la red.")

    monkeypatch.setattr(psycopg, "connect", conexion_prohibida)
    monkeypatch.setattr(socket, "socket", conexion_prohibida)
    tecnico, equipo, visita = alta_visita(servicios)
    foto = servicios.adjuntar_evidencia(visita, "foto.png", "image/png", PNG)
    assert servicios.recuperar_fotografia(foto) == PNG
    servicios.actualizar_tecnico(tecnico, "Otro nombre")
    servicios.eliminar_equipo(equipo)
    assert servicios.listar_inspecciones(equipo_id=equipo)[0].id == visita
    assert len(cola(sqlite)) == 6
