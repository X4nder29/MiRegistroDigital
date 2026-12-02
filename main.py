"""MiRegistroDigital — Punto de entrada."""
import logging
import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QIcon

from utils import log_console
from version import __version__
from views.main_window import MainWindow
from views.theme import apply_palette, STYLESHEET


def exception_hook(exc_type, exc_value, exc_tb):
    logger = logging.getLogger("docscan")
    logger.critical("Excepción no capturada",
                    exc_info=(exc_type, exc_value, exc_tb))
    # En la build sin consola sys.__stderr__ es None y el hook por defecto
    # revienta; el logger ya dejó el stacktrace en el fichero y en la consola.
    try:
        sys.__excepthook__(exc_type, exc_value, exc_tb)
    except Exception:
        pass


def _run_diagnostico() -> int:
    """Escribe un informe de estado (canal, última versión, si hay novedad).

    Pensado para el ``.exe`` sin consola: vuelca a un fichero y, si hay consola,
    también por pantalla. Usa el modo estricto para distinguir «al día» de un
    fallo de consulta.
    """
    from pathlib import Path as _Path
    from version import __version__
    from services import actualizacion as svc

    lineas = [
        "MiRegistroDigital — informe de diagnóstico",
        f"Versión instalada: {__version__}",
        f"Canal: {svc.URL_MANIFIESTO}",
    ]
    try:
        act = svc.consultar(silencioso=False)
        lineas.append(f"Última versión publicada: {act.version}")
        lineas.append(
            "Hay novedad: "
            + ("sí" if svc.hay_novedad(__version__, act.version) else "no"))
    except Exception as e:
        lineas.append(f"No se pudo consultar: {e}")

    informe = "\n".join(lineas) + "\n"
    destino = _Path.home() / ".miregistrodigital" / "diagnostico.txt"
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(informe, "utf-8")
    except OSError:
        pass
    if sys.stdout is not None:
        print(informe)
    return 0


def main():
    # Flags de línea de comandos que no arrancan la interfaz.
    if "--uninstall" in sys.argv:
        # Invocado por el desinstalador (ver installer/setup.iss). No se toca la
        # carpeta de datos del usuario; simplemente se sale sin abrir la ventana.
        return
    if "--diagnostico" in sys.argv:
        raise SystemExit(_run_diagnostico())

    sys.excepthook = exception_hook

    # Fichero rotativo + historial en memoria; el historial es lo que se vuelca
    # en la consola de diagnóstico cuando se abre desde Configuración.
    log_console.install(logging.DEBUG)
    logger = logging.getLogger("docscan")

    # Capturar warnings de Qt
    from PySide6.QtCore import qInstallMessageHandler, QtMsgType

    def qt_message_handler(msg_type, context, message):
        level = {
            QtMsgType.QtDebugMsg: logging.DEBUG,
            QtMsgType.QtWarningMsg: logging.WARNING,
            QtMsgType.QtCriticalMsg: logging.CRITICAL,
            QtMsgType.QtFatalMsg: logging.CRITICAL,
            QtMsgType.QtInfoMsg: logging.INFO,
        }.get(msg_type, logging.WARNING)
        logger.log(level, "[Qt] %s", message)

    qInstallMessageHandler(qt_message_handler)
    logger = logging.getLogger("docscan")
    logger.info("=" * 60)
    logger.info("MiRegistroDigital iniciando")
    logger.info("Log de ejecución: %s", log_console.LOG_FILE)
    logger.info("=" * 60)

    app = QApplication(sys.argv)
    app.setApplicationName("MiRegistroDigital")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("MiRegistroDigital")

    # ── Cargar fuente ──────────────────────────────────────────────
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).parent
    font_path = base / "fonts" / "JetBrainsMonoNerdFont-Regular.ttf"
    if font_path.exists():
        fid = QFontDatabase.addApplicationFont(str(font_path))
        if fid >= 0:
            families = QFontDatabase.applicationFontFamilies(fid)
            if families:
                app.setFont(QFontDatabase.font(families[0], "Regular", 10))
                logger.info("Font JetBrainsMono NF cargado")
    else:
        logger.warning("Font JetBrainsMono NF no encontrado en %s", font_path)

    # ── Icono de aplicación (incluye taskbar de Windows) ────────────
    # En Windows el taskbar usa el icono del lanzador (python.exe) salvo que se
    # fije un AppUserModelID propio ANTES de mostrar cualquier ventana.
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "MiRegistroDigital.App")
        except Exception:
            logger.warning("No se pudo fijar AppUserModelID", exc_info=True)

    # Preferir .ico: incrusta tamaños ráster reales que el taskbar necesita; un
    # QIcon a partir de SVG a menudo no produce icono de taskbar. Fallback a
    # svg/png si el .ico no está.
    for name in ("app_icon.ico", "app_icon.svg", "app_icon.png"):
        icon_path = base / "resources" / name
        if icon_path.exists():
            app_icon = QIcon(str(icon_path))
            if not app_icon.isNull():
                app.setWindowIcon(app_icon)
                logger.info("Icono de aplicación cargado: %s", name)
                break

    apply_palette(app)
    app.setStyleSheet(STYLESHEET)
    logger.info("Tema aplicado")

    window = MainWindow()
    window.show()
    logger.info("Ventana principal mostrada")
    try:
        exit_code = app.exec()
        logger.info("App finalizada con código %d", exit_code)
        sys.exit(exit_code)
    except Exception as e:
        logger.critical("Excepción no capturada en app.exec", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
