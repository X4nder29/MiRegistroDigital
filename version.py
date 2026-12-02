"""Fuente única de la versión de la aplicación.

Este módulo es la **única** definición de la versión en runtime. Lo importan
``main.py`` (para ``setApplicationVersion`` y el chequeo de actualizaciones),
el servicio de actualización (para comparar contra la versión publicada) y el
guion de publicación ``installer/publicar.py`` (que la lee y se la pasa a Inno
Setup con ``/DMyAppVersion``).

Está commiteado (no se ignora en git) y, como ``main.py`` lo importa a nivel de
módulo, PyInstaller lo empaqueta automáticamente: funciona igual en desarrollo
y dentro del ``.exe`` sin necesidad de hornear nada.

Reglas de evolución (ver el contrato del manifiesto):
  * Formato ``x.y.z`` sin prefijo ``v``.
  * Subir aquí la versión es el único punto de verdad; el guion la propaga al
    instalador y al tag ``v{version}`` del release.
"""
from __future__ import annotations

__version__ = "1.0.0"
