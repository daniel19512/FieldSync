import os
import subprocess
from datetime import date, timedelta
from hashlib import sha256
from struct import unpack_from
from time import monotonic, sleep
from tkinter import BooleanVar, TclError

import customtkinter as ctk
import pytest
from PIL import Image
from sqlalchemy import select

from fieldsync.gui.componentes import Formulario, fecha_filtro, imagen_reducida, leer_foto
from fieldsync.gui import Aplicacion
from fieldsync.modelos import Evidencia, Inspeccion
from fieldsync.servicios import ErrorNegocio, MAX_BYTES_FOTO
from fieldsync.sincronizacion import MotorSincronizacion


def test_formulario_captura_la_entrada_al_hacerse_visible_y_la_devuelve_al_cancelar(monkeypatch):
    try:
        app = ctk.CTk()
    except TclError as error:
        if "display" in str(error):
            pytest.skip("La prueba necesita una pantalla Tk accesible.")
        raise

    try:
        app.update()
        activado = BooleanVar(master=app, value=False)
        grab_set = Formulario.grab_set

        def capturar(formulario):
            assert formulario.winfo_viewable()
            assert formulario.entradas["nombre"].get() == "Ana Torres"
            grab_set(formulario)
            activado.set(True)

        monkeypatch.setattr(Formulario, "grab_set", capturar)
        guardados = []
        formulario = Formulario(app, "Registrar técnico", [("nombre", "Nombre completo", "Ana Torres", None)],
                                guardados.append)
        if not activado.get():
            espera = app.after(2000, lambda: activado.set(False))
            app.wait_variable(activado)
            app.after_cancel(espera)

        assert activado.get()
        assert app.grab_current() is formulario
        cancelar = next(control for marco in formulario.winfo_children() for control in marco.winfo_children()
                        if isinstance(control, ctk.CTkButton) and control.cget("text") == "Cancelar")
        cancelar.invoke()

        assert not formulario.winfo_exists()
        assert app.grab_current() is None
        assert guardados == []
    finally:
        app.destroy()


def test_filtro_selecciona_todo_el_dia_final_en_hora_local():
    inicio = fecha_filtro(" 2026-12-07 ")
    fin = fecha_filtro("2026-12-07", hasta=True)

    assert inicio.date() == date(2026, 12, 7)
    assert fin.date() == inicio.date() + timedelta(days=1)
    assert (inicio.hour, fin.hour) == (0, 0)
    assert inicio.utcoffset() is not None
    assert fecha_filtro(" ") is None


@pytest.mark.parametrize("valor", ["20261207", "2026-W50-1", "2026-02-29", "9999-12-31"])
def test_filtro_rechaza_formatos_alternativos_y_fechas_fuera_de_rango(valor):
    with pytest.raises(ErrorNegocio, match="AAAA-MM-DD"):
        fecha_filtro(valor, hasta=True)


@pytest.mark.parametrize(("formato", "mime"), [("JPEG", "image/jpeg"), ("PNG", "image/png")])
def test_foto_conserva_los_bytes_y_limita_la_vista_previa(tmp_path, formato, mime):
    ruta = tmp_path / "evidencia"
    Image.new("RGB", (1200, 800)).save(ruta, format=formato)
    contenido_original = ruta.read_bytes()

    nombre, tipo, contenido = leer_foto(ruta)
    imagen, tipo_vista = imagen_reducida(contenido)

    assert nombre == ruta.name
    assert tipo == tipo_vista == mime
    assert contenido == contenido_original
    assert imagen.width <= 740 and imagen.height <= 460


def test_foto_rechaza_el_archivo_excedido_y_el_contenido_invalido(tmp_path):
    ruta = tmp_path / "evidencia.png"
    ruta.write_bytes(b"x" * (MAX_BYTES_FOTO + 1))
    with pytest.raises(ErrorNegocio, match="límite de 5 MB"):
        leer_foto(ruta)

    ruta.write_bytes(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(ErrorNegocio, match="dañada"):
        leer_foto(ruta)


def test_adjunto_png_rechaza_un_crc_invalido_aunque_pueda_mostrar_los_pixeles(tmp_path):
    ruta = tmp_path / "crc.png"
    Image.new("RGB", (32, 32)).save(ruta)
    contenido = bytearray(ruta.read_bytes())
    inicio = contenido.index(b"IDAT")
    longitud, = unpack_from(">I", contenido, inicio - 4)
    contenido[inicio + 4 + longitud] ^= 0xFF
    ruta.write_bytes(contenido)

    assert imagen_reducida(contenido)[0].size == (32, 32)
    with pytest.raises(ErrorNegocio, match="dañada"):
        imagen_reducida(bytes(contenido), verificar=True)
    with pytest.raises(ErrorNegocio, match="dañada"):
        leer_foto(ruta)


def test_historial_muestra_el_ciclo_local_sin_conectar_al_servidor(sqlite, tmp_path, monkeypatch):
    monkeypatch.setenv("POSTGRES_HOST", str(tmp_path))
    monkeypatch.setenv("POSTGRES_USER", "pruebas")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pruebas")
    sync = MotorSincronizacion(sqlite)
    try:
        assert sync.historial() == []
        assert sync.estado()["resultado_ultimo_ciclo"] is None
        assert sync.ciclo() == "sin_conexion"
        ciclo, = sync.historial()
        assert ciclo.estado == sync.estado()["resultado_ultimo_ciclo"] == "sin_conexion"
        assert ciclo.finalizado_en >= ciclo.iniciado_en
    finally:
        sync.cerrar()


def test_una_ventana_con_corte_y_reconexion_automatica(sqlite, postgres, tmp_path, monkeypatch):
    if os.getenv("FIELDSYNC_TEST_CORTE_REAL") != "1":
        pytest.skip("Requiere autorización para detener el servicio Compose de FieldSync.")
    sync = MotorSincronizacion(sqlite, postgres)
    monkeypatch.setenv("SYNC_INTERVALO", "0.4")
    try:
        app = Aplicacion(sqlite, sync)
    except TclError as error:
        if "display" in str(error):
            pytest.skip("La prueba necesita una pantalla Tk accesible.")
        raise

    def esperar(condicion, segundos=35):
        fin = monotonic() + segundos
        while not condicion():
            assert monotonic() < fin, "Tiempo agotado esperando la transición"
            app.update()
            sleep(0.015)

    monkeypatch.setattr(app, "_mostrar_error", lambda error, padre=None: pytest.fail(str(error)))

    def compose(*argumentos):
        with subprocess.Popen(["docker", "compose", *argumentos, "postgres"]) as proceso:
            esperar(lambda: proceso.poll() is not None, 90)
            assert proceso.returncode == 0

    def inspeccion(observaciones):
        formulario = app.pagina.formulario()
        formulario.entradas["observaciones"].insert("1.0", observaciones)
        formulario.guardar()
        return next(i.id for i in app.servicios.listar_inspecciones() if i.observaciones == observaciones)

    pulsos = []
    def pulso():
        pulsos.append(monotonic())
        if not app._cerrando:
            app.after(80, pulso)

    try:
        app.update()
        ventana = app.winfo_id()
        app.servicios.crear_tecnico("Técnica")
        app.servicios.crear_equipo("GUI-07", "Compresor", "Taller")
        esperar(lambda: app.indicadores["postgres"].cget("text") == "PostgreSQL disponible" and not sync.pendientes())
        app.abrir("Inspecciones")
        conectada = inspeccion("Inspección con servidor")
        esperar(lambda: app.servicios.consultar_inspeccion(conectada).version == 1)
        with postgres.connect() as c:
            assert c.scalar(select(Inspeccion.observaciones).where(Inspeccion.id == conectada)) == "Inspección con servidor"
        app.after(0, pulso)
        try:
            compose("stop")
            esperar(lambda: app.indicadores["postgres"].cget("text") == "PostgreSQL sin conexión")
            local = inspeccion("Inspección sin servidor")
            assert app.servicios.consultar_inspeccion(local).version == 0
            app.pagina.tabla.lista.selection_set(str(local))
            app.pagina.fotos()
            ruta = tmp_path / "bomba.png"
            Image.new("RGB", (60, 40), "green").save(ruta)
            huella = sha256(ruta.read_bytes()).hexdigest()
            monkeypatch.setattr("fieldsync.gui.registros.filedialog.askopenfilename", lambda **_: str(ruta))
            app.pagina.adjuntar()
            ruta.unlink()
            foto, = app.servicios.listar_evidencias(local)
            assert sha256(app.servicios.recuperar_fotografia(foto.id)).hexdigest() == huella
            app.abrir("Inspecciones")
            app.pagina.tabla.lista.selection_set(str(local))
            form = app.pagina.editar()
            form.entradas["observaciones"].insert("end", " revisada")
            form.guardar()
            app.abrir("Sincronización")
            assert len(app.pagina.tabla.lista.get_children()) == 3
            app.abrir("Inspecciones")
            borrador = app.pagina.formulario()
            borrador.entradas["observaciones"].insert("1.0", "Borrador abierto")
        finally:
            compose("up", "-d", "--wait")
        esperar(lambda: app.indicadores["postgres"].cget("text") == "PostgreSQL disponible" and not sync.pendientes())
        assert borrador.entradas["observaciones"].get("1.0", "end-1c") == "Borrador abierto"
        assert app.winfo_id() == ventana and app.winfo_viewable()
        with postgres.connect() as c:
            assert c.scalar(select(Inspeccion.observaciones).where(Inspeccion.id == local)) == "Inspección sin servidor revisada"
            assert sha256(c.scalar(select(Evidencia.contenido).where(Evidencia.id == foto.id))).hexdigest() == huella
        pausa = max(b - a for a, b in zip(pulsos, pulsos[1:]))
        assert pausa < 2, "El bucle de Tk dejó de responder durante la transición"
        print(f"Ventana {ventana}, 3 pendientes → 0, SHA-256 {huella}, "
              f"{len(pulsos)} pulsos Tk, pausa máxima {pausa:.3f} s.")
    finally:
        app.cerrar()
        app.mainloop()
