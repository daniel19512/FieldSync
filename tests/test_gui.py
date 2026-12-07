from datetime import date, timedelta

import pytest
from PIL import Image

from fieldsync.gui.componentes import fecha_filtro, imagen_reducida, leer_foto
from fieldsync.servicios import ErrorNegocio, MAX_BYTES_FOTO
from fieldsync.sincronizacion import MotorSincronizacion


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
