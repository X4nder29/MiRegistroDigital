"""Servicios de la aplicación — lógica aislada sin UI ni Qt.

Por ahora solo contiene ``actualizacion``: la única pieza del programa que toca
la red. Mantenerla en su propio paquete deja claro que ninguna otra parte debe
depender de la red por arrastre.
"""
from __future__ import annotations
