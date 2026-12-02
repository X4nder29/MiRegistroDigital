"""Descarga los pesos de EasyOCR al repo para que el build los empaquete.

Se ejecuta desde ``installer\build.bat`` antes de PyInstaller. Es idempotente:
si los modelos ya están, no descarga nada.

    python installer/fetch_easyocr_models.py [--langs es en]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.ocr_models import REQUIRED, is_complete, missing, project_model_dir


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--langs", nargs="+", default=["es", "en"],
                    help="Idiomas a preparar (por defecto: es en)")
    ap.add_argument("--force", action="store_true",
                    help="Volver a descargar aunque ya estén")
    args = ap.parse_args()

    dest = project_model_dir()
    dest.mkdir(parents=True, exist_ok=True)

    if is_complete(dest) and not args.force:
        print(f"[OK] Modelos EasyOCR ya presentes en {dest}")
        for name in REQUIRED:
            print(f"     {name}  ({(dest / name).stat().st_size / 1e6:.1f} MB)")
        return 0

    try:
        import easyocr
    except ImportError:
        print("[ERROR] easyocr no está instalado: pip install -r requirements.txt",
              file=sys.stderr)
        return 1

    print(f"[..] Descargando modelos EasyOCR ({' '.join(args.langs)}) en {dest}")
    print("     Son ~100 MB; sólo ocurre la primera vez.")
    # Construir el Reader es lo que dispara la descarga de detector+reconocedor,
    # y garantiza que bajan exactamente los pesos que el runtime pedirá.
    easyocr.Reader(args.langs, gpu=False, verbose=False,
                   model_storage_directory=str(dest), download_enabled=True)

    if not is_complete(dest):
        print(f"[ERROR] Faltan pesos tras la descarga: {', '.join(missing(dest))}",
              file=sys.stderr)
        return 1

    print(f"[OK] Modelos listos en {dest}")
    for name in REQUIRED:
        print(f"     {name}  ({(dest / name).stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
