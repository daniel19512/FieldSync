import os
import subprocess
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from struct import pack
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateSchema, DropSchema

from fieldsync.configuracion import url_postgres
from fieldsync.intercambio import Envio, aplicar_envio
from fieldsync.modelos import Equipo, Evidencia, HistorialSincronizacion, OperacionAplicada, TABLAS_NEGOCIO, Tecnico
from fieldsync.persistencia import crear_motor_postgres, crear_motor_sqlite, inicializar_postgres, inicializar_sqlite
from fieldsync.persistencia import ConexionPostgres
from fieldsync.servicios import ErrorNegocio, MAX_BYTES_FOTO, ServiciosLocales
from fieldsync.sincronizacion import MotorSincronizacion
from muestras import JPEG


# Imagen PNG sintética de 16 × 16 píxeles para la demostración.
FOTO = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000100000001008000000003a98a0bd00000043494441"
    "54789c758fdb0d002008036fa4ee3f0163f944b489fcd01c5080d013811e124237e9125d64085464"
    "264a2ecc29ee36723c8d7ec047dcd4d7fa617eba3fe7ef379b1d4301681df49d0000000049454e44"
    "ae426082"
)


@pytest.fixture
def clientes(tmp_path):
    if os.getenv("FIELDSYNC_TEST_POSTGRES") != "1":
        pytest.skip("Se requiere FIELDSYNC_TEST_POSTGRES=1.")
    esquema = "fieldsync_sync_" + uuid4().hex
    url = url_postgres()
    control = crear_motor_postgres(url)
    central = crear_motor_postgres(url.update_query_dict({"options": f"-csearch_path={esquema}"}))
    a, b = [MotorSincronizacion(crear_motor_sqlite(tmp_path / nombre), central) for nombre in ("a.db", "b.db")]
    with control.begin() as c:
        c.execute(CreateSchema(esquema))
    try:
        inicializar_postgres(central)
        for cliente in (a, b):
            inicializar_sqlite(cliente.local)
        yield a, b
    finally:
        for cliente in (a, b):
            cliente.detener()
            cliente.local.dispose()
        central.dispose()
        with control.begin() as c:
            c.execute(DropSchema(esquema, cascade=True))
        control.dispose()


def esperar(condicion, limite=15):
    fin = monotonic() + limite
    while not condicion():
        if monotonic() > fin:
            pytest.fail("El trabajador no alcanzó el estado esperado.")
        sleep(0.03)


def visita(servicio):
    tecnico = servicio.crear_tecnico("Técnico de planta")
    equipo = servicio.crear_equipo("B-01", "Bomba centrífuga", "Planta norte")
    inspeccion = servicio.registrar_inspeccion(tecnico, equipo, datetime.now(UTC), "operativo")
    return tecnico, equipo, inspeccion


def test_dependencias_versiones_fotografias_y_bajas(clientes):
    a, b = clientes
    sa, sb = ServiciosLocales(a.local), ServiciosLocales(b.local)
    tecnico, equipo, inspeccion = visita(sa)
    original = sa.adjuntar_evidencia(inspeccion, "bomba.png", "image/png", FOTO)
    sa.actualizar_equipo(equipo, "Bomba 1", "Norte")
    sa.actualizar_equipo(equipo, "Bomba 2", "Taller")
    sa.actualizar_tecnico(tecnico, "Técnico principal")
    sa.actualizar_inspeccion(inspeccion, "requiere_mantenimiento", "Fuga.")
    assert a.ciclo() == b.ciclo() == "completado"
    assert a.estado()["confirmadas"] == 8
    assert sb.consultar_equipo(equipo).version == 3
    assert sb.consultar_inspeccion(inspeccion).observaciones == "Fuga."
    assert sb.recuperar_fotografia(original) == FOTO
    nueva = sa.sustituir_evidencia(original, "motor.jpg", "image/jpeg", JPEG)
    sa.eliminar_equipo(equipo)
    sa.eliminar_tecnico(tecnico)
    sa.eliminar_inspeccion(inspeccion)
    assert a.ciclo() == b.ciclo() == "completado"
    assert sb.recuperar_fotografia(original, incluir_bajas=True) == FOTO
    assert sb.recuperar_fotografia(nueva, incluir_bajas=True) == JPEG
    assert sb.consultar_inspeccion(inspeccion) is None
    assert sb.consultar_equipo(equipo) is None
    assert sb.consultar_tecnico(tecnico) is None
    assert sb.consultar_evidencia(original, incluir_bajas=True).version == 2
    assert b.pendientes() == []


def test_fallo_previo_al_commit_central_revierte_cambio_y_recibo(clientes):
    a, _ = clientes
    tecnico = ServiciosLocales(a.local).crear_tecnico("Técnico")
    op = a.pendientes()[0]["operacion_id"]

    def fallo(_):
        raise OperationalError(None, None, psycopg.OperationalError("corte simulado"), connection_invalidated=True)

    event.listen(a.central, "commit", fallo)
    try:
        assert a.ciclo() == "sin_conexion"
    finally:
        event.remove(a.central, "commit", fallo)
    with a.central.connect() as c:
        assert c.scalar(select(Tecnico.id).where(Tecnico.id == tecnico)) is None
        assert c.scalar(select(OperacionAplicada.operacion_id)) is None
    assert a.pendientes()[0]["operacion_id"] == op
    assert a.ciclo() == "completado"


def test_reinicio_despues_del_commit_conserva_recibo_y_edicion_posterior(clientes, monkeypatch):
    a, b = clientes
    servicio = ServiciosLocales(a.local)
    _, _, inspeccion = visita(servicio)
    confirmar = a._confirmar

    def interrumpir(orden, envio, resultado, ciclo):
        if envio.entidad == "inspecciones":
            servicio.actualizar_inspeccion(inspeccion, "fuera_de_servicio", "Edición durante el envío.")
            raise SystemExit("Cierre simulado después del COMMIT")
        confirmar(orden, envio, resultado, ciclo)

    monkeypatch.setattr(a, "_confirmar", interrumpir)
    with pytest.raises(SystemExit):
        a.ciclo()
    primera, segunda = a.pendientes()
    assert primera["estado"] == "en_envio" and segunda["base"] is None
    a.local.dispose()
    reinicio = MotorSincronizacion(a.local, a.central)
    assert reinicio.ciclo() == "completado"
    assert reinicio.pendientes() == []
    with a.central.connect() as c:
        assert c.scalar(select(func.count()).select_from(OperacionAplicada)) == 4
        assert c.scalar(select(OperacionAplicada.version_resultado).where(
            OperacionAplicada.operacion_id == primera["operacion_id"])) == 1
    with a.lecturas() as s:
        assert s.scalar(select(HistorialSincronizacion.id).where(HistorialSincronizacion.estado == "interrumpido"))
    assert b.ciclo() == "completado"
    recibida = ServiciosLocales(b.local).consultar_inspeccion(inspeccion)
    assert recibida.version == 2
    assert recibida.observaciones == "Edición durante el envío."


def test_reintentos_del_mismo_uuid_y_escrituras_condicionales_concurrentes(clientes):
    a, _ = clientes
    tecnico = ServiciosLocales(a.local).crear_tecnico("Técnico")
    _, limite = a._iniciar_ciclo()
    alta = a._reclamar(limite)

    def dos_envios(envios):
        barrera = Barrier(2)
        def enviar(envio):
            barrera.wait(timeout=5)
            return aplicar_envio(a.central, envio)
        with ThreadPoolExecutor(2) as hilos:
            return list(hilos.map(enviar, envios))

    assert [r.version for r in dos_envios([alta, alta])] == [1, 1]
    ediciones = [Envio(uuid4(), "tecnicos", tecnico, "actualizacion", 1, {
        "nombre_completo": nombre, "modificado_en": datetime.now(UTC).isoformat(),
    }) for nombre in ("Cambio A", "Cambio B")]
    assert sorted(r.estado for r in dos_envios(ediciones)) == ["aplicada", "conflicto_version"]
    with a.central.connect() as c:
        assert c.scalar(select(Tecnico.version)) == 2
        assert c.scalar(select(func.count()).select_from(OperacionAplicada)) == 3


@pytest.mark.parametrize("eleccion", ["local", "central"])
def test_conflicto_preserva_trabajo_y_solo_bloquea_dependientes(clientes, eleccion):
    a, b = clientes
    sa, sb = ServiciosLocales(a.local), ServiciosLocales(b.local)
    tecnico, equipo, _ = visita(sa)
    assert a.ciclo() == b.ciclo() == "completado"
    sa.actualizar_equipo(equipo, "Bomba", "Central")
    sb.actualizar_equipo(equipo, "Bomba", "Campo")
    sb.actualizar_equipo(equipo, "Bomba auxiliar", "Campo")
    hija = sb.registrar_inspeccion(tecnico, equipo, datetime.now(UTC), "operativo")
    independiente = sb.crear_tecnico("Otro técnico")
    assert a.ciclo() == "completado"
    assert b.ciclo() == "con_incidencias"
    assert sb.consultar_inspeccion(hija).version == 0
    assert sb.consultar_tecnico(independiente).version == 1
    conflicto, = b.pendientes(conflictos=True)
    id_op = conflicto["operacion_id"]
    detalle = b.consultar_conflicto(id_op)
    assert detalle["central"]["ubicacion"] == "Central"
    assert detalle["local"]["ubicacion"] == "Campo"
    assert len(detalle["afectadas"]) == 2
    with pytest.raises(ErrorNegocio, match="versión central"):
        b.resolver(id_op, eleccion, 1)
    b.resolver(id_op, eleccion, 2)
    if eleccion == "local":
        nueva, = [op for op in b.pendientes() if op["registro_id"] == equipo]
        assert nueva["operacion_id"] != id_op and nueva["base"] == 2
    assert b.ciclo() == a.ciclo() == "completado"
    assert sa.consultar_inspeccion(hija).version == 1
    esperado = "Campo" if eleccion == "local" else "Central"
    assert sa.consultar_equipo(equipo).ubicacion == sb.consultar_equipo(equipo).ubicacion == esperado
    with b.lecturas() as s:
        assert eleccion in s.scalar(select(HistorialSincronizacion.detalle_resolucion).where(
            HistorialSincronizacion.detalle_resolucion.is_not(None)))


def test_colision_de_codigo_permanece_visible(clientes):
    a, b = clientes
    for cliente in (a, b):
        ServiciosLocales(cliente.local).crear_equipo("DUP-01", "Compresor", "Taller")
    a.ciclo()
    assert b.ciclo() == "con_incidencias"
    op = b.pendientes(conflictos=True)[0]["operacion_id"]
    assert b.consultar_conflicto(op)["equipo_con_el_mismo_codigo"]["codigo_inventario"] == "DUP-01"
    for decision in ("local", "central"):
        with pytest.raises(ErrorNegocio, match="ausente"):
            b.resolver(op, decision, 0)
    assert b.pendientes(conflictos=True)[0]["operacion_id"] == op


def test_edicion_mientras_llega_descarga_queda_protegida(clientes, monkeypatch):
    a, b = clientes
    sa, sb = ServiciosLocales(a.local), ServiciosLocales(b.local)
    tec = sa.crear_tecnico("Inicial")
    a.ciclo()
    b.ciclo()
    sa.actualizar_tecnico(tec, "Central")
    a.ciclo()
    aplicar = b._aplicar_descarga
    def editar_antes_de_aplicar(modelo, datos, ciclo):
        sb.actualizar_tecnico(tec, "Edición local")
        aplicar(modelo, datos, ciclo)
    monkeypatch.setattr(b, "_aplicar_descarga", editar_antes_de_aplicar)
    assert b.ciclo() == "con_incidencias"
    assert sb.consultar_tecnico(tec).nombre_completo == "Edición local"
    assert b.pendientes()[0]["base"] == 1


def test_trabajador_permite_crud_y_excluye_otro_ciclo(clientes, monkeypatch):
    a, _ = clientes
    servicio = ServiciosLocales(a.local)
    tecnico = servicio.crear_tecnico("Inicial")
    listo, continuar = Event(), Event()
    confirmar = a._confirmar
    def esperar_confirmacion(*args):
        listo.set()
        assert continuar.wait(6)
        confirmar(*args)
    monkeypatch.setattr(a, "_confirmar", esperar_confirmacion)
    a.iniciar(0.1)
    try:
        assert listo.wait(5)
        assert a.estado()["en_curso"]
        with pytest.raises(ErrorNegocio, match="en curso"):
            a.ciclo()
        servicio.actualizar_tecnico(tecnico, "Durante el ciclo")
        assert len(a.pendientes()) == 2
        continuar.set()
        esperar(lambda: not a.pendientes())
    finally:
        continuar.set()
        a.detener()
    assert servicio.consultar_tecnico(tecnico).version == 2


def test_demostracion_con_corte_real(clientes):
    if os.getenv("FIELDSYNC_TEST_CORTE_REAL") != "1":
        pytest.skip("Activa FIELDSYNC_TEST_CORTE_REAL=1 para detener y restaurar el contenedor del proyecto.")
    a, b = clientes
    sa, sb = ServiciosLocales(a.local), ServiciosLocales(b.local)
    tecnico, equipo, _ = visita(sa)
    assert a.ciclo() == b.ciclo() == "completado"
    print("A envió una visita y B descargó el equipo", sb.consultar_equipo(equipo).codigo_inventario)
    try:
        subprocess.run(["docker", "compose", "stop", "postgres"], check=True, timeout=45)
        assert a.ciclo() == "sin_conexion"
        assert a.ciclo() == "sin_conexion"
        with a.lecturas() as s:
            assert s.scalar(select(func.count()).select_from(HistorialSincronizacion).where(
                HistorialSincronizacion.estado == "sin_conexion")) == 1
        inspeccion = sa.registrar_inspeccion(tecnico, equipo, datetime.now(UTC), "requiere_mantenimiento")
        foto = sa.adjuntar_evidencia(inspeccion, "sello.png", "image/png", FOTO)
        print("PostgreSQL detenido. A guardó inspección y foto. Operaciones pendientes:", len(a.pendientes()))
        a.iniciar(0.2)
        b.iniciar(0.2)
        esperar(lambda: b.estado()["ultima_conectividad"] == "offline")
    finally:
        subprocess.run(["docker", "compose", "up", "-d", "--wait", "postgres"], check=True, timeout=90)
    esperar(lambda: sb.recuperar_fotografia(foto) == FOTO)
    a.detener()
    b.detener()
    assert a.pendientes() == b.pendientes() == []
    print("PostgreSQL restablecido. Los trabajadores intercambiaron", len(FOTO), "bytes idénticos.")
    sa.actualizar_equipo(equipo, "Bomba", "Sector A")
    sb.actualizar_equipo(equipo, "Bomba", "Sector B")
    a.ciclo()
    assert b.ciclo() == "con_incidencias"
    op = b.pendientes(conflictos=True)[0]["operacion_id"]
    detalle = b.consultar_conflicto(op)
    print("Conflicto de ubicación:", detalle["local"]["ubicacion"], "/", detalle["central"]["ubicacion"])
    b.resolver(op, "local", detalle["central"]["version"])
    assert b.ciclo() == a.ciclo() == "completado"
    assert sa.consultar_equipo(equipo).ubicacion == sb.consultar_equipo(equipo).ubicacion == "Sector B"
    with a.local.connect() as ca, b.local.connect() as cb, a.central.connect() as servidor:
        for tabla in TABLAS_NEGOCIO:
            consulta = select(tabla).order_by(tabla.c.id)
            assert ca.execute(consulta).all() == cb.execute(consulta).all() == servidor.execute(consulta).all()
    print("A, B y PostgreSQL convergieron en las cuatro tablas, incluidas las fotografías.")


def test_rebase_detecta_otro_cambio_y_restaura_baja_solo_por_decision(clientes):
    a, b = clientes
    sa, sb = ServiciosLocales(a.local), ServiciosLocales(b.local)
    equipo = sa.crear_equipo("B-02", "Bomba", "Norte")
    a.ciclo()
    b.ciclo()
    sb.actualizar_equipo(equipo, "Bomba", "Campo")
    sa.actualizar_equipo(equipo, "Bomba", "Taller")
    a.ciclo()
    b.ciclo()
    op = b.pendientes(conflictos=True)[0]["operacion_id"]
    b.resolver(op, "local", 2)
    sa.eliminar_equipo(equipo)
    a.ciclo()
    assert b.ciclo() == "con_incidencias"
    nuevo = b.pendientes(conflictos=True)[0]["operacion_id"]
    assert nuevo != op
    assert b.consultar_conflicto(nuevo)["central"]["eliminado_en"] is not None
    b.resolver(nuevo, "local", 3)
    assert b.pendientes()[0]["tipo"] == "restauracion"
    assert b.ciclo() == a.ciclo() == "completado"
    assert sa.consultar_equipo(equipo).ubicacion == "Campo"
    assert sa.consultar_equipo(equipo).version == 4


def test_formulario_antiguo_requiere_revision_tras_pull(clientes):
    a, b = clientes
    sa, sb = ServiciosLocales(a.local), ServiciosLocales(b.local)
    tecnico = sa.crear_tecnico("Inicial")
    a.ciclo()
    b.ciclo()
    _, revision = sb.leer_para_edicion("tecnicos", tecnico)
    sa.actualizar_tecnico(tecnico, "Nueva central")
    a.ciclo()
    b.ciclo()
    with pytest.raises(ErrorNegocio, match="registro cambió"):
        sb.actualizar_tecnico(tecnico, "Edición antigua", revision_esperada=revision)
    assert b.pendientes() == []


def test_solo_sucesora_inmediata_recibe_version(clientes, monkeypatch):
    a, _ = clientes
    s = ServiciosLocales(a.local)
    tecnico = s.crear_tecnico("Inicial")
    s.actualizar_tecnico(tecnico, "Segunda")
    s.actualizar_tecnico(tecnico, "Tercera")
    original = a._confirmar
    bases = []
    def observar(*args):
        original(*args)
        bases.append([o["base"] for o in a.pendientes()])
    monkeypatch.setattr(a, "_confirmar", observar)
    assert a.ciclo() == "completado"
    assert bases == [[1, None], [2], []]


def test_cli_real_manual_y_automatico(clientes):
    import json
    import sys

    a, _ = clientes
    with a.central.connect() as c:
        esquema = c.exec_driver_sql("SELECT current_schema()").scalar_one()
    entorno = dict(os.environ, SQLITE_PATH=a.local.url.database, PGOPTIONS=f"-csearch_path={esquema}")
    comando = [sys.executable, "-m", "fieldsync", "sync"]
    def ejecutar(*argumentos):
        return subprocess.check_output(comando + list(argumentos), env=entorno, text=True, timeout=10)

    ServiciosLocales(a.local).crear_tecnico("Prueba CLI")
    assert len(json.loads(ejecutar("pendientes"))) == 1
    assert ejecutar("ciclo").strip() == "completado"
    assert json.loads(ejecutar("estado", "--verificar"))["comprobacion_actual"]["conexion"] == "online"
    assert json.loads(ejecutar("conflictos")) == []
    ServiciosLocales(a.local).crear_tecnico("Prueba automática")
    proceso = subprocess.Popen(comando + ["automatico", "--intervalo", "0.2"], env=entorno)
    try:
        esperar(lambda: not a.pendientes())
    finally:
        proceso.terminate()
        assert proceso.wait(timeout=20) == 0


def test_configuracion_invalida_se_distingue_de_desconexion(sqlite, monkeypatch):
    a = MotorSincronizacion(sqlite)
    monkeypatch.setenv("POSTGRES_PASSWORD", "")
    assert a.disponibilidad()["conexion"] == "error"
    assert a.ciclo() == "con_incidencias"
    assert "configuración" in a.estado()["ultimo_error"]


def test_pull_reutiliza_foto_existente_para_baja(clientes):
    a, b = clientes
    sa = ServiciosLocales(a.local)
    _, _, inspeccion = visita(sa)
    foto = sa.adjuntar_evidencia(inspeccion, "sello.png", "image/png", FOTO)
    a.ciclo()
    b.ciclo()
    sa.eliminar_evidencia(foto)
    a.ciclo()
    sentencias = []
    def observar(_c, _cursor, sql, _params, _ctx, _multiple):
        sentencias.append(sql.lower())
    event.listen(b.central, "before_cursor_execute", observar)
    try:
        assert b.ciclo() == "completado"
    finally:
        event.remove(b.central, "before_cursor_execute", observar)
    assert all("evidencias.contenido" not in sql for sql in sentencias)
    assert ServiciosLocales(b.local).recuperar_fotografia(foto, incluir_bajas=True) == FOTO


def test_actualizacion_del_historial_existente_conserva_filas(sqlite, tmp_path):
    with sqlite.connect() as c:
        ddl = c.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE name='historial_sincronizacion'"
        ).scalar_one()
    anterior = crear_motor_sqlite(tmp_path / "fase4.db")
    try:
        with anterior.begin() as c:
            c.exec_driver_sql("\n".join(linea for linea in ddl.splitlines() if "detalle_resolucion" not in linea))
            c.exec_driver_sql("INSERT INTO historial_sincronizacion (iniciado_en) VALUES ('2026-01-01T00:00:00Z')")
        motor = MotorSincronizacion(anterior)
        with motor.lecturas() as s:
            ciclo = s.get(HistorialSincronizacion, 1)
            assert ciclo.detalle_resolucion is None
            assert ciclo.iniciado_en.year == 2026
    finally:
        anterior.dispose()


def test_referencia_central_ausente_genera_conflicto_independiente(clientes):
    a, _ = clientes
    servicio = ServiciosLocales(a.local)
    tecnico = servicio.crear_tecnico("Confirmado")
    a.ciclo()
    identificador = uuid4()
    with a.escrituras.begin() as s:
        s.add(Equipo(id=identificador, nombre="Referencia inconsistente", ubicacion="Taller",
                     codigo_inventario="PRUEBA-FK", version=1))
    hija = servicio.registrar_inspeccion(tecnico, identificador, datetime.now(UTC), "operativo")
    assert a.ciclo() == "con_incidencias"
    conflicto, = a.pendientes(conflictos=True)
    assert conflicto["registro_id"] == hija
    assert conflicto["error"] == "referencia"
    assert servicio.consultar_inspeccion(hija).version == 0


def test_recibo_vinculado_a_la_solicitud_completa(clientes):
    a, _ = clientes
    s = ServiciosLocales(a.local)
    _, _, inspeccion = visita(s)
    assert a.ciclo() == "completado"
    foto = s.adjuntar_evidencia(inspeccion, "sello.png", "image/png", FOTO)
    _, orden = a._iniciar_ciclo()
    alta = a._reclamar(orden)
    original = aplicar_envio(a.central, alta)
    assert original.estado == "aplicada"
    for cambio in (dict(datos=dict(alta.datos, nombre_archivo="otra.png")), dict(base=8),
                   dict(foto=JPEG), dict(tipo="baja"), dict(registro_id=uuid4())):
        assert aplicar_envio(a.central, replace(alta, **cambio)).error == "recibo_incompatible"
    mismos_campos = dict(reversed(list(alta.datos.items())))
    assert aplicar_envio(a.central, replace(alta, datos=mismos_campos)) == original
    with a.central.connect() as c:
        assert c.execute(select(Evidencia.version, Evidencia.contenido).where(Evidencia.id == foto)).one() == (1, FOTO)


def test_actualizar_esquema_antiguo_conserva_recibo_y_aisla_su_reintento(clientes):
    a, _ = clientes
    s = ServiciosLocales(a.local)
    tecnico = s.crear_tecnico("Cliente anterior")
    _, orden = a._iniciar_ciclo()
    alta = a._reclamar(orden)
    assert aplicar_envio(a.central, alta).version == 1
    with a.central.begin() as c:
        c.exec_driver_sql("ALTER TABLE operaciones_aplicadas DROP COLUMN huella_envio")
    inicializar_postgres(a.central)
    inicializar_postgres(a.central)
    otro = s.crear_tecnico("Independiente")
    assert a.ciclo() == "con_incidencias"
    op, = a.pendientes()
    assert (op["operacion_id"], op["estado"], op["error"]) == (alta.operacion_id, "en_conflicto", "recibo_sin_huella")
    assert s.consultar_tecnico(tecnico).version == 0
    assert s.consultar_tecnico(otro).version == 1
    assert a.consultar_conflicto(alta.operacion_id)["central"]["nombre_completo"] == "Cliente anterior"
    with a.central.connect() as c:
        assert c.execute(select(OperacionAplicada.huella_envio, OperacionAplicada.version_resultado)
                         .where(OperacionAplicada.operacion_id == alta.operacion_id)).one() == (None, 1)


def test_envios_invalidos_no_modifican_el_negocio(clientes):
    a, _ = clientes
    s = ServiciosLocales(a.local)
    tecnico, _, inspeccion = visita(s)
    assert a.ciclo() == "completado"
    s.adjuntar_evidencia(inspeccion, "f.png", "image/png", FOTO)
    _, orden = a._iniciar_ciclo()
    alta = a._reclamar(orden)
    rota = replace(alta, foto=FOTO[:-1], datos=dict(alta.datos, tamano_bytes=len(FOTO)-1))
    tipo_invalido = Envio(uuid4(), "tecnicos", tecnico, "desconocida", 1, {"modificado_en": alta.datos["creado_en"]})
    for envio in (rota, tipo_invalido):
        resultado = aplicar_envio(a.central, envio)
        assert resultado.error == "datos_invalidos"
        assert aplicar_envio(a.central, envio) == resultado
    with a.central.connect() as c:
        assert c.scalar(select(Evidencia.id)) is None
        assert c.scalar(select(Tecnico.version).where(Tecnico.id == tecnico)) == 1


def test_intercambio_respeta_codigo_canonico_entre_uuid_distintos(clientes):
    a, _ = clientes
    ServiciosLocales(a.local).crear_equipo("B-07", "Bomba", "Taller")
    _, orden = a._iniciar_ciclo()
    alta = a._reclamar(orden)
    assert aplicar_envio(a.central, alta).estado == "aplicada"
    segundo = replace(alta, registro_id=uuid4(), operacion_id=uuid4(),
                      datos=dict(alta.datos, codigo_inventario="b-07"))
    assert aplicar_envio(a.central, segundo).error == "unicidad"
    with a.central.connect() as c:
        assert c.execute(select(Equipo.id, Equipo.codigo_inventario)).all() == [(alta.registro_id, "B-07")]


def test_pull_difiere_foto_historica_invalida_y_descarga_las_demas(clientes):
    a, b = clientes
    s = ServiciosLocales(a.local)
    _, _, inspeccion = visita(s)
    rota, buena = [s.adjuntar_evidencia(inspeccion, nombre, "image/png", FOTO) for nombre in ("1.png", "2.png")]
    assert a.ciclo() == "completado"
    with a.central.begin() as c:
        c.execute(Evidencia.__table__.update().where(Evidencia.id == rota)
                  .values(contenido=FOTO[:-1], tamano_bytes=len(FOTO) - 1))
    assert b.ciclo() == "con_incidencias"
    assert b.pendientes() == []
    assert str(rota) in b.estado()["ultimo_error"]
    assert ServiciosLocales(b.local).recuperar_fotografia(rota) is None
    assert ServiciosLocales(b.local).recuperar_fotografia(buena) == FOTO


def test_espera_del_cliente_descarta_la_conexion_y_reintenta_sin_perdida(clientes, monkeypatch):
    a, _ = clientes
    s = ServiciosLocales(a.local)
    tecnico = s.crear_tecnico("Pendiente")
    op, = a.pendientes()
    with a.central.begin() as c:
        c.exec_driver_sql("""CREATE FUNCTION retrasar() RETURNS trigger LANGUAGE plpgsql AS
                           $$ BEGIN PERFORM pg_sleep(1); RETURN NEW; END $$""")
        c.exec_driver_sql("CREATE TRIGGER retraso BEFORE INSERT ON tecnicos FOR EACH ROW EXECUTE FUNCTION retrasar()")
    monkeypatch.setattr(ConexionPostgres, "espera_respuesta", 0.2)
    assert a.ciclo() == "sin_conexion"
    assert a.pendientes()[0]["operacion_id"] == op["operacion_id"]
    assert s.consultar_tecnico(tecnico).version == 0
    monkeypatch.undo()
    with a.central.begin() as c:
        c.exec_driver_sql("DROP TRIGGER retraso ON tecnicos")
    assert a.ciclo() == "completado"
    assert s.consultar_tecnico(tecnico).version == 1
    assert a.pendientes() == []


def test_foto_en_el_limite_conserva_hash_en_tres_bases(clientes):
    a, b = clientes
    s = ServiciosLocales(a.local)
    _, _, inspeccion = visita(s)
    # Un bloque auxiliar PNG permite alcanzar exactamente el límite sin alterar los píxeles.
    relleno = bytes(MAX_BYTES_FOTO - len(FOTO) - 12)
    bloque = b"fsYn" + relleno
    contenido = FOTO[:-12] + pack(">I", len(relleno)) + bloque + pack(">I", zlib.crc32(bloque)) + FOTO[-12:]
    assert len(contenido) == MAX_BYTES_FOTO
    foto = s.adjuntar_evidencia(inspeccion, "limite.png", "image/png", contenido)
    assert a.ciclo() == b.ciclo() == "completado"
    with a.central.connect() as c:
        central = c.scalar(select(Evidencia.contenido).where(Evidencia.id == foto))
    for copia in (s.recuperar_fotografia(foto), central, ServiciosLocales(b.local).recuperar_fotografia(foto)):
        assert sha256(copia).digest() == sha256(contenido).digest()


def test_cierre_con_sqlite_ocupado_tras_commit_recupera_la_confirmacion(clientes, monkeypatch):
    a, _ = clientes
    s = ServiciosLocales(a.local)
    tecnico = s.crear_tecnico("Guardado antes del cierre")
    original, = a.pendientes()
    central_confirmada, permitir, ocupado = Event(), Event(), Event()
    confirmar = a._confirmar

    def confirmar_con_contencion(*args):
        central_confirmada.set()
        assert permitir.wait(5)
        try:
            confirmar(*args)
        except OperationalError:
            ocupado.set()
            raise

    def espera_corta(conexion, *_):
        conexion.execute("PRAGMA busy_timeout = 100")

    monkeypatch.setattr(a, "_confirmar", confirmar_con_contencion)
    event.listen(a.local, "checkout", espera_corta)
    try:
        a.iniciar(1)
        assert central_confirmada.wait(5)
        with a.local.execution_options(sqlite_escritura=True).begin():
            permitir.set()
            assert ocupado.wait(5)
            a.detener(5)
    finally:
        permitir.set()
        a.detener()
        event.remove(a.local, "checkout", espera_corta)
    assert a.pendientes()[0]["operacion_id"] == original["operacion_id"]
    assert s.consultar_tecnico(tecnico).version == 0
    a.local.dispose()
    reiniciado = MotorSincronizacion(a.local, a.central)
    assert reiniciado.ciclo() == "completado"
    assert s.consultar_tecnico(tecnico).version == 1
    assert reiniciado.pendientes() == []
    with a.central.connect() as c:
        assert c.scalar(select(func.count()).select_from(OperacionAplicada)) == 1
