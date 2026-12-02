"""Consola de diagnóstico.

La build de PyInstaller se genera con ``console=False`` (ver ``docscan_pro.spec``),
así que en el .exe ``sys.stdout``/``sys.stderr`` son ``None`` y todo el log de
ejecución —incluidos los stacktraces— se pierde. Este módulo resuelve eso:

* ``install()`` engancha al logger raíz un fichero rotativo y un buffer en
  memoria con las últimas líneas, de modo que el historial existe *antes* de que
  el usuario pida verlo (los errores suelen ocurrir antes de abrir la consola).
* ``open_console()`` reserva una consola real de Windows (``AllocConsole``),
  reconecta ``sys.stdout``/``sys.stderr`` a ella, vuelca el historial y deja un
  handler en vivo para el resto de la sesión.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
from collections import deque
from pathlib import Path

LOG_DIR = Path.home() / ".miregistrodigital" / "logs"
LOG_FILE = LOG_DIR / "app.log"

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATEFMT = "%H:%M:%S"
_HISTORY_LINES = 5000
_FILE_BYTES = 2 * 1024 * 1024
_FILE_BACKUPS = 3

CONSOLE_TITLE = "MiRegistroDigital — Consola de diagnóstico"


class _HistoryHandler(logging.Handler):
    """Retiene las últimas líneas formateadas para volcarlas al abrir la consola."""

    def __init__(self, capacity: int = _HISTORY_LINES):
        super().__init__()
        self.lines: deque[str] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(self.format(record))
        except Exception:  # un fallo al loguear nunca debe tumbar la app
            self.handleError(record)


_history: _HistoryHandler | None = None
_console_ready = False
#: True sólo si fuimos nosotros quienes reservamos la consola. Si la app se
#: lanzó desde una terminal existente, cerrarla sería robarle la suya al
#: usuario, así que ese caso se rechaza.
_allocated = False
_live_handler: logging.Handler | None = None
_saved_stdout = None
_saved_stderr = None


def install(level: int = logging.DEBUG) -> None:
    """Configura el logging raíz: fichero + historial en memoria (+ stdout si existe).

    Idempotente: llamarlo dos veces no duplica handlers.
    """
    global _history
    if _history is not None:
        return

    fmt = logging.Formatter(_FORMAT, datefmt=_DATEFMT)
    root = logging.getLogger()
    root.setLevel(level)

    _history = _HistoryHandler()
    _history.setFormatter(fmt)
    root.addHandler(_history)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=_FILE_BYTES, backupCount=_FILE_BACKUPS,
            encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass  # sin permisos de escritura seguimos con historial en memoria

    # En la build sin consola stdout es None; añadir un StreamHandler ahí sólo
    # genera "--- Logging error ---" en cada registro.
    if sys.stdout is not None:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        root.addHandler(sh)


def is_open() -> bool:
    """True si ya hay una consola conectada a este proceso."""
    if _console_ready:
        return True
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except Exception:
        return False


def open_console() -> tuple[bool, str]:
    """Abre (o trae al frente) la consola de diagnóstico.

    Devuelve ``(ok, mensaje)``; si falla, el mensaje explica por qué para que la
    UI pueda ofrecer el fichero de log como alternativa.
    """
    global _console_ready, _allocated, _saved_stdout, _saved_stderr

    if sys.platform != "win32":
        return False, "La consola integrada sólo está disponible en Windows."

    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    if _console_ready:
        _focus_console(kernel32, user32)
        return True, "La consola ya estaba abierta."

    had_console = bool(kernel32.GetConsoleWindow())
    if not had_console and not kernel32.AllocConsole():
        err = ctypes.get_last_error()
        return False, f"No se pudo reservar una consola (error {err})."

    _saved_stdout, _saved_stderr = sys.stdout, sys.stderr
    try:
        _bind_streams()
    except OSError as exc:
        return False, f"No se pudo conectar la salida a la consola: {exc}"

    kernel32.SetConsoleTitleW(CONSOLE_TITLE)
    # Cerrar una consola reservada con AllocConsole mata el proceso entero, y
    # Ctrl+C enviaría un CTRL_C_EVENT a la app: se neutralizan ambos.
    if not had_console:
        _disable_close_button(kernel32, user32)
        kernel32.SetConsoleCtrlHandler(None, True)

    _attach_live_handler()
    _console_ready = True
    _allocated = not had_console
    _focus_console(kernel32, user32)

    if had_console:
        return True, "Log conectado a la consola actual."
    return True, "Consola de diagnóstico abierta."


def _bind_streams() -> None:
    """Reapunta stdout/stderr al buffer de la consola."""
    sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
    sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)


def _attach_live_handler() -> None:
    """Vuelca el historial y deja el log fluyendo hacia la consola."""
    global _live_handler
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATEFMT))

    print("=" * 70)
    print(f" {CONSOLE_TITLE}")
    print(f" Log completo: {LOG_FILE}")
    print(" No uses la X ni Ctrl+C: ciérrala desde Configuración > Diagnóstico.")
    print("=" * 70)
    if _history is not None and _history.lines:
        print(f"--- historial ({len(_history.lines)} líneas) ---")
        for line in _history.lines:
            print(line)
        print("--- en vivo ---")

    logging.getLogger().addHandler(handler)
    _live_handler = handler


def _disable_close_button(kernel32, user32) -> None:
    SC_CLOSE, MF_BYCOMMAND = 0xF060, 0x0000
    hwnd = kernel32.GetConsoleWindow()
    if not hwnd:
        return
    hmenu = user32.GetSystemMenu(hwnd, False)
    if hmenu:
        user32.DeleteMenu(hmenu, SC_CLOSE, MF_BYCOMMAND)
        user32.DrawMenuBar(hwnd)


def _focus_console(kernel32, user32) -> None:
    SW_RESTORE = 9
    hwnd = kernel32.GetConsoleWindow()
    if hwnd:
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)


def can_close() -> bool:
    """True si hay una consola cerrable (reservada por nosotros)."""
    return _console_ready and _allocated


def close_console() -> tuple[bool, str]:
    """Cierra la consola de diagnóstico y devuelve el log a su estado previo.

    Se puede volver a abrir después: ``FreeConsole`` deja el proceso sin consola,
    y una nueva ``AllocConsole`` vuelve a funcionar.
    """
    global _console_ready, _allocated, _live_handler, _saved_stdout, _saved_stderr

    if not _console_ready:
        return False, "La consola de diagnóstico no está abierta."
    if not _allocated:
        return False, ("Esta consola es la terminal desde la que se lanzó la "
                       "aplicación; ciérrala desde la propia terminal.")

    root = logging.getLogger()
    if _live_handler is not None:
        root.removeHandler(_live_handler)
        try:
            _live_handler.close()
        except Exception:
            pass
        _live_handler = None

    # Devolver stdout/stderr a lo que había antes (en la build congelada, None).
    for name, saved in (("stdout", _saved_stdout), ("stderr", _saved_stderr)):
        current = getattr(sys, name, None)
        if current is not None and current is not saved:
            try:
                current.close()
            except Exception:
                pass
        setattr(sys, name, saved)
    _saved_stdout = _saved_stderr = None

    import ctypes
    ctypes.WinDLL("kernel32", use_last_error=True).FreeConsole()

    _console_ready = False
    _allocated = False
    return True, "Consola de diagnóstico cerrada."
