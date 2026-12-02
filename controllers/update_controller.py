"""UpdateController — orquesta consulta/descarga/instalación de actualizaciones.

Sigue el patrón del proyecto (ver ``export_controller`` / ``visualization_controller``):
``QRunnable`` + una ``class S(QObject)`` anidada con los ``Signal``, enviados al
``QThreadPool.globalInstance()``. La configuración se lee en el hilo principal
y a los workers solo les llegan **cadenas** (el servicio no toca Qt ni config).

El controlador emite señales; ``MainWindow`` decide qué diálogo mostrar. La app
**no se cierra a sí misma**: lo hace el instalador (Inno Setup con
``CloseApplications``).
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from models.config_model import ConfigModel
from services import actualizacion as svc

logger = logging.getLogger("docscan.update")


class _ConsultaWorker(QRunnable):
    class S(QObject):
        consultada = Signal(object)   # Actualizacion | None
        fallo      = Signal(str)      # motivo (modo estricto)

    def __init__(self, url: str, silencioso: bool):
        super().__init__()
        self.s = _ConsultaWorker.S()
        self._url = url
        self._silencioso = silencioso

    @Slot()
    def run(self):
        try:
            act = svc.consultar(self._url, silencioso=self._silencioso)
            self.s.consultada.emit(act)
        except svc.ErrorActualizacion as e:
            self.s.fallo.emit(str(e))
        except Exception as e:  # red/parseo: nunca debe tumbar el hilo
            logger.info("Consulta de actualización falló: %s", e)
            if self._silencioso:
                self.s.consultada.emit(None)
            else:
                self.s.fallo.emit("No se pudo consultar las actualizaciones.")


class _DescargaWorker(QRunnable):
    class S(QObject):
        progreso  = Signal(int, int)  # (bajados, total)
        done      = Signal(str)       # ruta del instalador verificado
        error     = Signal(str)       # motivo
        cancelada = Signal()

    def __init__(self, act: svc.Actualizacion):
        super().__init__()
        self.s = _DescargaWorker.S()
        self._act = act
        self._cancel = False

    def cancel(self):
        self._cancel = True

    @Slot()
    def run(self):
        try:
            ruta = svc.descargar(
                self._act,
                progreso=lambda b, t: self.s.progreso.emit(b, t),
                cancelado=lambda: self._cancel)
            self.s.done.emit(str(ruta))
        except svc.CanceladoActualizacion:
            self.s.cancelada.emit()
        except svc.ErrorActualizacion as e:
            self.s.error.emit(str(e))
        except Exception as e:
            logger.exception("Descarga de actualización falló")
            self.s.error.emit(str(e))


class UpdateController(QObject):
    # Resultados de la consulta.
    al_dia            = Signal(str)     # versión instalada
    hay_actualizacion = Signal(object)  # Actualizacion
    consulta_fallo    = Signal(str)     # motivo (solo chequeo manual)
    # Resultados de la descarga.
    descarga_progreso = Signal(int, int)
    descarga_lista    = Signal(str)     # ruta verificada
    descarga_error    = Signal(str)
    descarga_cancelada = Signal()

    def __init__(self, config: ConfigModel, parent=None):
        super().__init__(parent)
        self._cfg = config
        self._pool = QThreadPool.globalInstance()
        self._consulta: _ConsultaWorker | None = None
        self._descarga: _DescargaWorker | None = None

    # ── Consulta ────────────────────────────────────────────────────────────
    def buscar(self, *, silencioso: bool) -> None:
        """Lanza la consulta del manifiesto en segundo plano.

        Lee la config (canal) aquí, en el hilo principal; al worker solo le llega
        la URL como cadena.
        """
        url = (self._cfg.get("actualizacion", "canal", "") or "").strip()
        w = _ConsultaWorker(url or svc.URL_MANIFIESTO, silencioso)
        w.s.consultada.connect(lambda act, sil=silencioso: self._on_consultada(act, sil))
        w.s.fallo.connect(self.consulta_fallo)
        self._consulta = w
        self._pool.start(w)

    @Slot(object)
    def _on_consultada(self, act, silencioso: bool) -> None:
        instalada = svc.version_instalada()
        if act is None:
            # Silencioso: no hay nada que decir. (El fallo manual va por otra señal.)
            if not silencioso:
                self.al_dia.emit(instalada)
            return
        if svc.hay_novedad(instalada, act.version):
            self.hay_actualizacion.emit(act)
        else:
            self.al_dia.emit(instalada)

    # ── Versión pospuesta ("Ahora no") ──────────────────────────────────────
    def es_pospuesta(self, version: str) -> bool:
        return (self._cfg.get("actualizacion", "version_pospuesta", "") or "") == version

    def posponer(self, version: str) -> None:
        self._cfg.set("actualizacion", "version_pospuesta", version)
        self._cfg.save()
        logger.info("Versión %s pospuesta", version)

    # ── Descarga ────────────────────────────────────────────────────────────
    def descargar(self, act: svc.Actualizacion) -> None:
        w = _DescargaWorker(act)
        w.s.progreso.connect(self.descarga_progreso)
        w.s.done.connect(self.descarga_lista)
        w.s.error.connect(self.descarga_error)
        w.s.cancelada.connect(self.descarga_cancelada)
        self._descarga = w
        self._pool.start(w)

    def cancelar_descarga(self) -> None:
        if self._descarga is not None:
            self._descarga.cancel()

    # ── Instalación ─────────────────────────────────────────────────────────
    def instalar(self, ruta: str) -> None:
        """Lanza el instalador en silencio. La app la cierra el instalador."""
        logger.info("Lanzando instalador: %s", ruta)
        subprocess.Popen([str(ruta), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                          "/NORESTART"])
