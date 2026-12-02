"""Servicio de actualización por red — la única pieza del programa con red.

Sin Qt, sin UI, sin estado global: funciones puras más dos dataclasses. Es
testeable en aislamiento (``python -m services.actualizacion --selftest``).

Principios (del contrato de actualización):
  * **Consulta best-effort.** En modo silencioso cualquier fallo (red, JSON
    inválido, clave ausente) equivale a «no hay novedad»: se anota en el log y
    se devuelve ``None``. Nunca se propaga.
  * **La descarga sí avisa.** Ahí el usuario ya dijo que sí: los fallos se
    lanzan como ``ErrorActualizacion`` con mensaje legible.
  * **Integridad antes de ejecutar.** El instalador se verifica contra la huella
    SHA-256 del manifiesto *antes* de que nadie lo ejecute.
  * **TLS determinista** con el paquete de CA de ``certifi`` cuando está; si no,
    se cae al almacén por defecto del sistema (suficiente en desarrollo).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import ssl
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from version import __version__

log = logging.getLogger("docscan.actualizacion")

# ── Parámetros a cambiar al portar a otro proyecto ──────────────────────────
#: Repositorio de releases (puede ser distinto del repo del código). Solo
#: binarios: el instalador y ``ultima.json`` como adjuntos de cada release.
REPO_RELEASES = "X4nder29/MiRegistroDigitalReleases"
#: GitHub mantiene esta URL apuntando al último release, así un equipo recién
#: instalado sabe a dónde mirar sin configurar nada.
URL_MANIFIESTO = f"https://github.com/{REPO_RELEASES}/releases/latest/download/ultima.json"
#: User-Agent propio (nunca datos del usuario).
UA = "MiRegistroDigital-Actualizador"

#: Nombre del instalador en %TEMP% y patrón del adjunto del release.
PATRON_INSTALADOR = "MiRegistroDigital-{version}-instalador.exe"

_TIMEOUT_MANIFIESTO = 5     # s
_TIMEOUT_DESCARGA = 120     # s
_TROZO = 256 * 1024         # 256 KiB

#: Orden canónico de los grupos de cambios.
ORDEN_GRUPOS = ("Novedades", "Correcciones", "Mejoras", "Otros")


class ErrorActualizacion(Exception):
    """Fallo legible del camino de actualización (modo no silencioso / descarga)."""


class CanceladoActualizacion(Exception):
    """El usuario canceló la descarga en curso."""


@dataclass
class Actualizacion:
    """Lo que anuncia el manifiesto para la versión disponible."""
    version: str
    url: str
    sha256: str
    notas: str = ""
    cambios: list[dict] = field(default_factory=list)


# ── Comparación de versiones ────────────────────────────────────────────────
def _tupla(version: str) -> tuple[int, ...]:
    """Tupla numérica tolerante a sufijos: ``"1.3.0-rc1"`` → ``(1, 3, 0)``.

    Un trozo sin dígitos cuenta como ``0``.
    """
    partes: list[int] = []
    for trozo in version.split("."):
        digitos = ""
        for c in trozo:
            if c.isdigit():
                digitos += c
            else:
                break
        partes.append(int(digitos) if digitos else 0)
    return tuple(partes)


def hay_novedad(instalada: str, disponible: str) -> bool:
    """True solo si *disponible* es estrictamente mayor que *instalada*."""
    return _tupla(disponible) > _tupla(instalada)


def version_instalada() -> str:
    """La versión que corre ahora mismo."""
    return __version__


# ── TLS ─────────────────────────────────────────────────────────────────────
def _contexto_ssl() -> ssl.SSLContext:
    """Contexto TLS determinista con el paquete de CA de certifi si está."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        # En desarrollo puede no estar certifi; el almacén del sistema sirve.
        log.debug("certifi no disponible; usando el almacén de CA del sistema")
        return ssl.create_default_context()


# ── Lectura del manifiesto ──────────────────────────────────────────────────
def _parsea_cambios(bruto: object) -> list[dict]:
    """Tolerancia del contrato: si *bruto* no es una lista de ``{grupo, texto}``
    (ambos cadenas), se descarta **la lista entera** (no el aviso). Los textos
    vacíos se omiten.
    """
    if not isinstance(bruto, list):
        return []
    salida: list[dict] = []
    for elem in bruto:
        if not isinstance(elem, dict):
            return []
        grupo = elem.get("grupo")
        texto = elem.get("texto")
        if not isinstance(grupo, str) or not isinstance(texto, str):
            return []
        texto = texto.strip()
        if texto:
            salida.append({"grupo": grupo.strip() or "Otros", "texto": texto})
    return salida


def _actualizacion_desde_json(datos: dict) -> Actualizacion:
    version = str(datos["version"]).strip()
    url = str(datos["url"]).strip()
    sha256 = str(datos["sha256"]).strip().lower()
    if not version or not url or not sha256:
        raise KeyError("version/url/sha256 vacíos")
    notas = str(datos.get("notas", "") or "").strip()
    cambios = _parsea_cambios(datos.get("cambios"))
    return Actualizacion(version=version, url=url, sha256=sha256,
                         notas=notas, cambios=cambios)


def consultar(url: str = URL_MANIFIESTO, *,
              silencioso: bool = True) -> Actualizacion | None:
    """Lee el manifiesto y devuelve la versión disponible.

    En modo silencioso (chequeo al arrancar) cualquier fallo devuelve ``None``
    tras anotarlo. En modo estricto (chequeo manual, verificación de publicación)
    relanza ``ErrorActualizacion`` para poder distinguir «al día» de «no se pudo
    consultar».
    """
    url = (url or "").strip() or URL_MANIFIESTO
    try:
        peticion = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(
                peticion, timeout=_TIMEOUT_MANIFIESTO,
                context=_contexto_ssl()) as r:
            datos = json.loads(r.read())
        act = _actualizacion_desde_json(datos)
        log.info("Manifiesto leído: versión disponible %s", act.version)
        return act
    except Exception as error:
        log.info("No se pudo consultar actualizaciones: %s", error)
        if not silencioso:
            raise ErrorActualizacion(
                "No se pudo consultar las actualizaciones. Revisa tu conexión "
                "y vuelve a intentarlo.") from error
        return None


# ── Descarga + verificación ─────────────────────────────────────────────────
def ruta_destino(version: str) -> Path:
    """Dónde se baja el instalador: ``%TEMP%\\MiRegistroDigital-{v}-instalador.exe``."""
    return Path(tempfile.gettempdir()) / PATRON_INSTALADOR.format(version=version)


def descargar(act: Actualizacion,
              progreso: Callable[[int, int], None] | None = None,
              cancelado: Callable[[], bool] | None = None,
              destino: Path | None = None) -> Path:
    """Descarga el instalador y verifica su SHA-256 antes de devolverlo.

    * ``progreso(bajados, total)`` — ``total`` es 0 si el servidor no da
      ``Content-Length`` (barra indeterminada).
    * ``cancelado()`` — si devuelve True, se borra el parcial y se lanza
      ``CanceladoActualizacion``.
    * Huella que no cuadra → se borra lo descargado y se aborta
      (``ErrorActualizacion``) sin ejecutar nada.
    """
    destino = destino or ruta_destino(act.version)
    hasher = hashlib.sha256()
    bajados = 0
    try:
        peticion = urllib.request.Request(act.url, headers={"User-Agent": UA})
        with urllib.request.urlopen(
                peticion, timeout=_TIMEOUT_DESCARGA,
                context=_contexto_ssl()) as r:
            total = int(r.headers.get("Content-Length") or 0)
            if progreso:
                progreso(0, total)
            with open(destino, "wb") as f:
                while True:
                    if cancelado and cancelado():
                        raise CanceladoActualizacion()
                    trozo = r.read(_TROZO)
                    if not trozo:
                        break
                    f.write(trozo)
                    hasher.update(trozo)
                    bajados += len(trozo)
                    if progreso:
                        progreso(bajados, total)
    except CanceladoActualizacion:
        _borra(destino)
        log.info("Descarga cancelada por el usuario")
        raise
    except Exception as error:
        _borra(destino)
        log.warning("Fallo al descargar el instalador: %s", error)
        raise ErrorActualizacion(
            "No se pudo descargar la actualización. Revisa tu conexión y "
            "vuelve a intentarlo.") from error

    huella = hasher.hexdigest().lower()
    if huella != act.sha256:
        _borra(destino)
        log.error("Huella SHA-256 no coincide: esperada %s, obtenida %s",
                  act.sha256, huella)
        raise ErrorActualizacion(
            "La actualización descargada no coincide con la huella publicada. "
            "Por seguridad no se instalará.")

    log.info("Instalador verificado en %s (%d bytes)", destino, bajados)
    return destino


def _borra(ruta: Path) -> None:
    try:
        if ruta.exists():
            ruta.unlink()
    except OSError:
        pass


# ── Auto-test de funciones puras (sin red, sin Qt) ──────────────────────────
def _selftest() -> int:
    fallos = 0

    def check(cond: bool, msg: str) -> None:
        nonlocal fallos
        if not cond:
            fallos += 1
            print(f"  FALLO: {msg}")

    # Comparación de versiones.
    check(_tupla("1.3.0-rc1") == (1, 3, 0), "sufijo no tolerado")
    check(_tupla("1.10.2") == (1, 10, 2), "tupla numérica")
    check(hay_novedad("1.0.0", "1.0.1"), "1.0.1 > 1.0.0")
    check(not hay_novedad("1.0.0", "1.0.0"), "igual no es novedad")
    check(not hay_novedad("2.0.0", "1.9.9"), "menor no es novedad")

    # Parseo tolerante de `cambios`.
    check(_parsea_cambios("no-lista") == [], "no-lista descartada")
    check(_parsea_cambios([{"grupo": "X"}]) == [], "elemento inválido descarta todo")
    check(_parsea_cambios([{"grupo": "Novedades", "texto": ""},
                           {"grupo": "Novedades", "texto": "A"}])
          == [{"grupo": "Novedades", "texto": "A"}], "texto vacío omitido")

    # Manifiesto bien formado.
    act = _actualizacion_desde_json({
        "version": " 1.5.1 ", "url": " http://x ", "sha256": " ABCD ",
        "notas": "hola", "cambios": [{"grupo": "Novedades", "texto": "N"}]})
    check(act.version == "1.5.1" and act.sha256 == "abcd", "recorte/minúsculas")
    check(len(act.cambios) == 1, "cambios parseados")

    # Clave ausente → KeyError (lo convierte `consultar` en None/estricto).
    try:
        _actualizacion_desde_json({"version": "1.0.0"})
        check(False, "falta url/sha256 debería fallar")
    except KeyError:
        pass

    print("selftest OK" if not fallos else f"selftest con {fallos} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        raise SystemExit(_selftest())
    # Sin argumentos: consulta real y muestra el resultado (diagnóstico rápido).
    logging.basicConfig(level=logging.INFO)
    res = consultar(silencioso=False)
    print(res)
