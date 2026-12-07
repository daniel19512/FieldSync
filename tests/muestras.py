"""Fotografías pequeñas con estructura válida para las pruebas de integración."""

from io import BytesIO

from PIL import Image


def imagen(formato):
    with BytesIO() as archivo:
        Image.new("RGB", (8, 6), "green").save(archivo, format=formato)
        return archivo.getvalue()


PNG = imagen("PNG")
JPEG = imagen("JPEG")
