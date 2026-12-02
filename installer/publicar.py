"""Publicar una versión de MiRegistroDigital en GitHub Releases.

Único camino de publicación. Reutiliza el lector del cliente
(``services.actualizacion.consultar``) para verificar lo subido, de modo que el
formato del manifiesto se interpreta en un solo sitio.

Uso (desde la raíz del proyecto, con el venv activo):

    python installer/publicar.py            # compila, genera manifiesto, (pregunta) sube y verifica
    python installer/publicar.py --subir    # sube lo ya compilado (sin recompilar)

La subida a GitHub solo ocurre con confirmación interactiva (tty). Sin consola
o con EOF, la respuesta es «no».
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from version import __version__                           # noqa: E402
from services import actualizacion as svc                 # noqa: E402

REPO = svc.REPO_RELEASES
DIST = RAIZ / "dist"


def _log(msg: str) -> None:
    print(f"[publicar] {msg}")


def _fatal(msg: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"[publicar] ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


# ── Preparación / comprobaciones ────────────────────────────────────────────
def comprobar_venv() -> None:
    if not (Path(sys.prefix) / "pyvenv.cfg").exists() and not os.environ.get("VIRTUAL_ENV"):
        _log("Aviso: no parece que estés en el .venv del proyecto.")


def exe_abierto() -> bool:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq MiRegistroDigital.exe"],
            capture_output=True, text=True, timeout=15).stdout
        return "MiRegistroDigital.exe" in out
    except Exception:
        return False


def localizar_iscc() -> str:
    from shutil import which
    hallado = which("iscc")
    if hallado:
        return hallado
    for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.environ.get("ProgramFiles", r"C:\Program Files")):
        cand = Path(base) / "Inno Setup 6" / "iscc.exe"
        if cand.exists():
            return str(cand)
    _fatal("No se encontró iscc.exe (Inno Setup 6). Instálalo desde "
           "https://jrsoftware.org/isdl.php")


def nombre_instalador(version: str) -> str:
    return svc.PATRON_INSTALADOR.format(version=version)


def ruta_instalador(version: str) -> Path:
    return DIST / nombre_instalador(version)


def url_instalador(version: str) -> str:
    return (f"https://github.com/{REPO}/releases/download/"
            f"v{version}/{nombre_instalador(version)}")


# ── Compilación ─────────────────────────────────────────────────────────────
def compilar(version: str) -> Path:
    if exe_abierto():
        _fatal("Hay un MiRegistroDigital.exe en ejecución: ciérralo antes de "
               "compilar (PyInstaller fallaría con «Acceso denegado»).")
    iscc = localizar_iscc()

    _log("1/2 Compilando el .exe con PyInstaller…")
    r = subprocess.run(["cmd", "/c", str(RAIZ / "installer" / "build.bat"), "<", "NUL"],
                       cwd=RAIZ)
    if r.returncode != 0 or not (DIST / "MiRegistroDigital" / "MiRegistroDigital.exe").exists():
        _fatal("Falló la compilación de PyInstaller.")

    _log("2/2 Compilando el instalador con Inno Setup…")
    r = subprocess.run([iscc, f"/DMyAppVersion={version}",
                        str(RAIZ / "installer" / "setup.iss")], cwd=RAIZ)
    if r.returncode != 0:
        _fatal("Falló la compilación del instalador.")

    inst = ruta_instalador(version)
    if not inst.exists():
        _fatal(f"No se generó el instalador esperado: {inst}")
    _log(f"Instalador listo: {inst}")
    return inst


# ── Changelog desde Conventional Commits ────────────────────────────────────
_GRUPO = {"feat": "Novedades", "fix": "Correcciones",
          "perf": "Mejoras", "refactor": "Mejoras"}


def _ultimo_tag() -> str | None:
    try:
        out = subprocess.run(["git", "tag", "--list", "v*", "--sort=-v:refname"],
                             cwd=RAIZ, capture_output=True, text=True,
                             encoding="utf-8").stdout
        tags = [t.strip() for t in out.splitlines() if t.strip()]
        return tags[0] if tags else None
    except Exception:
        return None


def changelog(version: str) -> tuple[list[dict], str]:
    """Devuelve (cambios, notas) agrupando los commits desde el último tag v*."""
    tag = _ultimo_tag()
    rango = f"{tag}..HEAD" if tag else "HEAD"
    try:
        # UTF-8 explícito: git en Windows sale con la página de códigos local.
        out = subprocess.run(
            ["git", "log", rango, "--no-merges", "--format=%s"],
            cwd=RAIZ, capture_output=True, text=True, encoding="utf-8").stdout
    except Exception as e:
        _log(f"No se pudo leer el log de git ({e}); manifiesto sin cambios.")
        return [], ""

    cambios: list[dict] = []
    for asunto in out.splitlines():
        asunto = asunto.strip()
        if not asunto:
            continue
        # Omitir el commit de versión.
        if re.match(r"^chore:\s*versi[oó]n\s", asunto, re.IGNORECASE):
            continue
        m = re.match(r"^(\w+)(\([^)]*\))?!?:\s*(.+)$", asunto)
        if m:
            tipo, _scope, texto = m.group(1).lower(), m.group(2), m.group(3).strip()
            grupo = _GRUPO.get(tipo, "Otros")
            # Para "Otros" se deja el asunto tal cual (con su prefijo).
            cambios.append({"grupo": grupo,
                            "texto": texto if grupo != "Otros" else asunto})
        else:
            cambios.append({"grupo": "Otros", "texto": asunto})

    notas = _recuento(cambios)
    return cambios, notas


def _recuento(cambios: list[dict]) -> str:
    etiquetas = {"Novedades": ("novedad", "novedades"),
                 "Correcciones": ("corrección", "correcciones"),
                 "Mejoras": ("mejora", "mejoras")}
    partes = []
    for grupo, (sing, plur) in etiquetas.items():
        n = sum(1 for c in cambios if c["grupo"] == grupo)
        if n:
            partes.append(f"{n} {sing if n == 1 else plur}")
    if not partes:
        return ""
    if len(partes) == 1:
        return partes[0].capitalize() + "."
    return (", ".join(partes[:-1]) + " y " + partes[-1]).capitalize() + "."


# ── Manifiesto ──────────────────────────────────────────────────────────────
def sha256_de(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for trozo in iter(lambda: f.read(1024 * 1024), b""):
            h.update(trozo)
    return h.hexdigest().lower()


def genera_manifiesto(version: str, instalador: Path) -> Path:
    cambios, notas = changelog(version)
    datos = {
        "version": version,
        "url": url_instalador(version),
        "sha256": sha256_de(instalador),
        "notas": notas,
        "cambios": cambios,
    }
    destino = DIST / "ultima.json"
    destino.write_text(json.dumps(datos, indent=2, ensure_ascii=False), "utf-8")
    _log(f"Manifiesto generado: {destino}")
    _log(f"  notas: {notas or '(vacías)'}  ·  {len(cambios)} cambio(s)")
    # Reusar el lector del cliente para validar lo que acabamos de escribir.
    act = svc.consultar(destino.as_uri(), silencioso=False)
    if act.version != version or act.sha256 != datos["sha256"]:
        _fatal("El manifiesto generado no se relee correctamente.")
    return destino


# ── Subida a GitHub ─────────────────────────────────────────────────────────
def _confirmar(pregunta: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        return input(f"{pregunta} [s/N] ").strip().lower() in ("s", "si", "sí")
    except EOFError:
        return False


def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], cwd=RAIZ, capture_output=True,
                          text=True, encoding="utf-8", check=check)


def precondiciones_subida(version: str) -> None:
    from shutil import which
    if not which("gh"):
        _fatal("gh (GitHub CLI) no está instalado.")
    if _gh("auth", "status", check=False).returncode != 0:
        _fatal("gh no tiene sesión iniciada: ejecuta `gh auth login`.")
    estado = subprocess.run(["git", "status", "--porcelain"], cwd=RAIZ,
                            capture_output=True, text=True).stdout.strip()
    if estado:
        _fatal("El árbol de git no está limpio: haz commit antes de publicar "
               "(si no, el tag no diría de qué código salió el .exe).")
    tag = f"v{version}"
    local = subprocess.run(["git", "tag", "--list", tag], cwd=RAIZ,
                           capture_output=True, text=True).stdout.strip()
    if local:
        _fatal(f"El tag local {tag} ya existe.")
    if _gh("release", "view", tag, "-R", REPO, check=False).returncode == 0:
        _fatal(f"El release {tag} ya existe en {REPO}.")


def subir(version: str, instalador: Path, manifiesto: Path) -> None:
    precondiciones_subida(version)
    if not _confirmar(f"¿Subir v{version} a {REPO}?"):
        _log("Subida cancelada.")
        return
    tag = f"v{version}"
    _, notas = changelog(version)
    notas_md = DIST / "notas_release.md"
    notas_md.write_text(notas or f"MiRegistroDigital {version}", "utf-8")

    _log(f"Creando release {tag} en {REPO}…")
    _gh("release", "create", tag, str(instalador), str(manifiesto),
        "-R", REPO, "--latest", "--title", f"MiRegistroDigital {version}",
        "--notes-file", str(notas_md))

    # Tag local DESPUÉS del release, para no dejar un tag huérfano si gh falla.
    subprocess.run(["git", "tag", tag], cwd=RAIZ, check=True)
    _log(f"Release creado y tag local {tag} puesto.")


# ── Verificación post-subida ────────────────────────────────────────────────
def verificar(version: str, instalador: Path) -> None:
    import urllib.request
    esperado = sha256_de(instalador)
    _log("Verificando lo publicado (hasta 6 intentos; «latest» tarda en moverse)…")
    for intento in range(1, 7):
        act = _consulta_segura()
        if act and act.version == version and act.sha256 == esperado:
            try:
                req = urllib.request.Request(act.url, method="HEAD",
                                             headers={"User-Agent": svc.UA})
                with urllib.request.urlopen(req, timeout=10,
                                            context=svc._contexto_ssl()) as r:
                    if r.status == 200:
                        _log("Verificación OK: latest anuncia esta versión, "
                             "sha256 coincide y la URL responde 200.")
                        return
            except Exception:
                pass
        _log(f"  intento {intento}/6 aún no cuadra; esperando 5 s…")
        time.sleep(5)
    _fatal("No se pudo verificar la publicación tras 6 intentos.")


def _consulta_segura():
    try:
        return svc.consultar(silencioso=False)
    except Exception:
        return None


# ── Entrada ─────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--subir", action="store_true",
                    help="Subir lo ya compilado sin recompilar.")
    args = ap.parse_args()

    comprobar_venv()
    version = __version__
    _log(f"Versión a publicar: {version}  →  {REPO}")

    instalador = ruta_instalador(version)
    manifiesto = DIST / "ultima.json"

    if args.subir:
        if not instalador.exists():
            _fatal(f"No hay instalador compilado en {instalador}.")
        if not manifiesto.exists():
            genera_manifiesto(version, instalador)
        else:
            # Comprobar que el manifiesto describe exactamente este instalador.
            act = _consulta_segura_local(manifiesto)
            if not act or act.version != version or act.sha256 != sha256_de(instalador):
                _fatal("ultima.json no describe el instalador compilado; "
                       "recompila (sin --subir).")
    else:
        instalador = compilar(version)
        manifiesto = genera_manifiesto(version, instalador)

    subir(version, instalador, manifiesto)
    verificar(version, instalador)
    return 0


def _consulta_segura_local(manifiesto: Path):
    try:
        return svc.consultar(manifiesto.as_uri(), silencioso=False)
    except Exception:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
