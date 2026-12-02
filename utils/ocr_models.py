"""Localización de los modelos de EasyOCR empaquetados con la aplicación.

EasyOCR descarga sus pesos (~100 MB) a ``~/.EasyOCR`` la primera vez que se usa.
En una máquina sin internet —o detrás de un proxy— eso deja la herramienta de
OCR inservible, así que los modelos se incluyen en la build y se leen de ahí.

El directorio se llama igual en el repo y dentro del .exe, de modo que
``docscan_pro.spec`` y el runtime comparten esta única definición.
"""
from __future__ import annotations

import sys
from pathlib import Path

DIR_NAME = "easyocr_models"

#: Pesos mínimos para los idiomas latinos (es/en): detector + reconocedor.
REQUIRED = ("craft_mlt_25k.pth", "latin_g2.pth")


def project_model_dir() -> Path:
    """Ruta del directorio de modelos en el árbol de fuentes (para el build)."""
    return Path(__file__).resolve().parent.parent / DIR_NAME


def bundled_model_dir() -> Path | None:
    """Directorio de modelos utilizable, o ``None`` si no hay ninguno completo.

    Devolver ``None`` deja que EasyOCR use su ruta y su descarga por defecto,
    que es el comportamiento correcto en desarrollo si aún no se han bajado.
    """
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys._MEIPASS) / DIR_NAME)
    candidates.append(project_model_dir())

    for path in candidates:
        if is_complete(path):
            return path
    return None


def is_complete(path: Path) -> bool:
    """True si están todos los pesos requeridos y ninguno vacío."""
    if not path.is_dir():
        return False
    return all((path / name).is_file() and (path / name).stat().st_size > 0
               for name in REQUIRED)


def missing(path: Path) -> list[str]:
    """Pesos que faltan en *path* (para mensajes de error del build)."""
    return [n for n in REQUIRED
            if not (path / n).is_file() or (path / n).stat().st_size == 0]
