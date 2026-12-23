"""Abre imágenes de casi cualquier formato, mirando su contenido y no su extensión."""
import warnings

import numpy as np
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()  # fotos de iPhone
warnings.simplefilter("ignore", Image.DecompressionBombWarning)  # el límite de verdad (178 Mpx) da error

# EPS y WMF quedan fuera a propósito: abrirlos ejecuta otros programas
ABRIBLES = ["JPEG", "PNG", "WEBP", "HEIF", "AVIF", "GIF", "BMP", "DIB", "TIFF", "JPEG2000", "PSD", "ICO", "ICNS",
            "PPM", "PCX", "QOI", "DDS", "SGI"]
EXTENSIONES = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".apng", ".webp", ".heic", ".heif", ".hif", ".avif", ".gif",
               ".bmp", ".dib", ".tif", ".tiff", ".jp2", ".j2k", ".jpx", ".psd", ".ico", ".icns", ".ppm", ".pgm", ".pbm",
               ".pcx", ".qoi", ".dds", ".tga"}
# por dentro parecen TIFF, pero solo se leería su miniatura
RAW = {".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf", ".pef", ".srw"}
# los que el navegador muestra tal cual; el resto se le entrega convertido a JPG
DIRECTOS = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "GIF": "image/gif",
            "BMP": "image/bmp", "AVIF": "image/avif", "ICO": "image/x-icon"}


class ImagenIlegible(Exception):
    """No se pudo abrir; el mensaje se muestra al usuario."""


def _abrir(ruta):
    # TGA no tiene marca propia: solo se intenta si la extensión lo dice
    return Image.open(ruta, formats=ABRIBLES + (["TGA"] if ruta.suffix.lower() == ".tga" else []))


def identificar(ruta):
    """Formato real del archivo, o None si no es una imagen que se pueda abrir."""
    if ruta.suffix.lower() in RAW:
        return None
    try:
        with _abrir(ruta) as f:
            return f.format
    except Exception:  # cada formato falla a su manera ante un archivo ajeno o dañado
        return None


def abrir(ruta, lado=None):
    """La imagen en RGB, derecha y sin transparencia. `lado` limita su tamaño."""
    try:
        img = _decodificar(ruta)
    except Image.DecompressionBombError as e:
        raise ImagenIlegible("es demasiado grande (más de 178 megapíxeles)") from e
    except FileNotFoundError as e:
        raise ImagenIlegible("ya no está en la carpeta") from e
    except Exception as e:  # cada formato falla a su manera ante un archivo dañado
        raise ImagenIlegible("está dañada o no es una imagen") from e
    if lado:
        img.thumbnail((lado, lado))
    return img


def _decodificar(ruta):
    with _abrir(ruta) as f:
        if getattr(f, "is_animated", False) and f.format in ("GIF", "WEBP", "PNG", "AVIF"):
            f.seek(f.n_frames // 2)  # el primer fotograma de una animación suele estar vacío
        img = ImageOps.exif_transpose(f)
        if img.mode.startswith(("I", "F")):  # 16 y 32 bits: sin ajustar el rango saldría en blanco
            a = np.asarray(img, dtype=np.float32)
            img = Image.fromarray(((a - a.min()) / max(float(a.max() - a.min()), 1e-6) * 255).astype(np.uint8))
        if "A" in img.getbands() or "transparency" in img.info:
            img = _sin_transparencia(img.convert("RGBA"))
        return img.convert("RGB")


def _sin_transparencia(img):
    """Fondo claro u oscuro, el que contraste: un texto blanco sobre blanco no se leería."""
    a = np.asarray(img)
    visibles = a[a[..., 3] > 128][:, :3]
    claro = len(visibles) and visibles.mean() > 160
    fondo = Image.new("RGBA", img.size, (40, 40, 40, 255) if claro and len(visibles) < a.shape[0] * a.shape[1] else (255, 255, 255, 255))
    return Image.alpha_composite(fondo, img)
