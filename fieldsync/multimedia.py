"""Validación de los bytes originales en las entradas de FieldSync."""

from io import BytesIO
from struct import error as ErrorEstructura

from PIL import Image


MAX_BYTES_FOTO = 5_000_000


def verificar_fotografia(contenido: bytes, tipo_mime: str | None = None) -> str:
    if not isinstance(contenido, bytes) or not 1 <= len(contenido) <= MAX_BYTES_FOTO:
        raise ValueError("La fotografía debe contener entre 1 y 5 000 000 bytes.")
    try:
        with BytesIO(contenido) as flujo, Image.open(flujo, formats=("JPEG", "PNG")) as archivo:
            mime = Image.MIME[archivo.format]
            archivo.verify()
            # Pillow verifica los bloques PNG hasta encontrar la cabecera IEND.
            if mime == "image/png":
                flujo.seek(-8, 1)
                if flujo.read(12) != b"\0\0\0\0IEND\xae\x42\x60\x82":
                    raise ValueError
        with Image.open(BytesIO(contenido), formats=("JPEG", "PNG")) as archivo:
            archivo.load()
    except (OSError, ValueError, SyntaxError, ErrorEstructura, Image.DecompressionBombError):
        raise ValueError("La fotografía está dañada o su formato no es JPEG o PNG.") from None
    if tipo_mime is not None and mime != tipo_mime:
        raise ValueError("La firma binaria de la fotografía no coincide con su tipo MIME.")
    return mime
