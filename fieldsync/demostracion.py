from base64 import b64decode
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from .servicios import ServiciosLocales


PNG_SINTETICO = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


def cargar_demostracion(servicios: ServiciosLocales) -> None:
    """Registra datos ficticios con identidades estables para que la carga se pueda repetir."""

    def registrar(clave, consultar, crear, *datos):
        identificador = uuid5(NAMESPACE_URL, f"fieldsync/demostracion/{clave}")
        if consultar(identificador, incluir_bajas=True) is None:
            crear(*datos, identificador=identificador)
        return identificador

    tecnicos = {
        sector: registrar(
            f"tecnico/{sector}", servicios.consultar_tecnico, servicios.crear_tecnico,
            f"Técnico de demostración {sector}",
        )
        for sector in ("Norte", "Sur")
    }
    equipos = (
        ("DEMO-BOMBA", "Bomba centrífuga", "Estación rural norte", "Norte",
         "operativo", "Presión y caudal dentro del intervalo esperado."),
        ("DEMO-MOTOR", "Motor eléctrico", "Planta de procesamiento sur", "Sur",
         "requiere_mantenimiento", "Se observó vibración en el soporte."),
        ("DEMO-COMPRESOR", "Compresor de aire", "Taller industrial norte", "Norte",
         "fuera_de_servicio", "Se identificó una fuga en la línea de descarga."),
    )
    for dia, (codigo, nombre, ubicacion, sector, resultado, observaciones) in enumerate(equipos, start=1):
        equipo = registrar(f"equipo/{codigo}", servicios.consultar_equipo, servicios.crear_equipo,
                           codigo, nombre, ubicacion)
        inspeccion = registrar(
            f"inspeccion/{codigo}", servicios.consultar_inspeccion, servicios.registrar_inspeccion,
            tecnicos[sector], equipo, datetime(2026, 11, dia, 15, tzinfo=UTC), resultado, observaciones,
        )
        if codigo == "DEMO-BOMBA":
            # Mantener las muestras ya registradas con su UUID y sus bytes originales.
            anterior = uuid5(NAMESPACE_URL, f"fieldsync/demostracion/evidencia/{codigo}")
            if servicios.consultar_evidencia(anterior, incluir_bajas=True) is not None:
                continue
            registrar(
                f"evidencia/{codigo}/2", servicios.consultar_evidencia, servicios.adjuntar_evidencia,
                inspeccion, "ejemplo-sintetico.png", "image/png", b64decode(PNG_SINTETICO),
            )
