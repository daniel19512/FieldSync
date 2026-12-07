from datetime import date, timedelta
from struct import unpack_from
from tkinter import BooleanVar, TclError

import customtkinter as ctk
import pytest
from PIL import Image

from fieldsync.gui.componentes import Formulario, fecha_filtro, imagen_reducida, leer_foto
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
