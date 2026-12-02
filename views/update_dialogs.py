"""Diálogos de actualización — vistas puras, sin red ni hilos.

* ``DialogoNovedad`` — aviso de versión nueva con la lista de cambios plegable.
  Foco y botón por defecto en «Ahora no» (un Enter distraído no dispara el
  update).
* ``DialogoDescarga`` — progreso por etapas, cancelación y reintento; al instalar
  queda a la vista y no se puede cerrar hasta que el instalador tumba la app.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar,
    QScrollArea, QWidget, QFrame,
)

from services.actualizacion import ORDEN_GRUPOS
from views.theme import (
    SURFACE2, BORDER, TEXT, TEXT_SEC, TEXT_DIM, SUCCESS, DANGER, INFO,
)


def _agrupa(cambios: list[dict]) -> list[tuple[str, list[str]]]:
    """Agrupa los cambios por 'grupo' en el orden canónico (resto al final)."""
    por_grupo: dict[str, list[str]] = {}
    for c in cambios:
        por_grupo.setdefault(c.get("grupo", "Otros"), []).append(c.get("texto", ""))
    ordenados: list[tuple[str, list[str]]] = []
    for g in ORDEN_GRUPOS:
        if g in por_grupo:
            ordenados.append((g, por_grupo.pop(g)))
    for g in sorted(por_grupo):  # grupos no previstos, alfabético
        ordenados.append((g, por_grupo[g]))
    return ordenados


class DialogoNovedad(QDialog):
    """Aviso de versión disponible. ``resultado()`` → 'instalar' | 'ahora_no'."""

    PLEGADO = 4

    def __init__(self, parent, instalada: str, act):
        super().__init__(parent)
        self._resultado = "ahora_no"
        self._act = act
        self.setWindowTitle("Actualización disponible")
        self.setModal(True)
        self.setMinimumWidth(460)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        titulo = QLabel("Hay una versión nueva de MiRegistroDigital")
        titulo.setStyleSheet("font-size:13pt; font-weight:bold; border:none;")
        titulo.setWordWrap(True)
        root.addWidget(titulo)

        flecha = QLabel(f"{instalada}  →  {act.version}")
        flecha.setStyleSheet(f"color:{TEXT_SEC}; font-size:10pt; border:none;")
        root.addWidget(flecha)

        root.addWidget(self._area_cambios(act))

        botones = QHBoxLayout()
        botones.addStretch()
        btn_ahora_no = QPushButton("Ahora no")
        btn_ahora_no.setFixedHeight(32)
        btn_ahora_no.clicked.connect(self.reject)
        btn_instalar = QPushButton("Instalar ahora")
        btn_instalar.setProperty("primary", True)
        btn_instalar.setFixedHeight(32)
        btn_instalar.clicked.connect(self._on_instalar)
        botones.addWidget(btn_ahora_no)
        botones.addWidget(btn_instalar)
        root.addLayout(botones)

        # La opción segura es la que recibe el foco y responde a Enter.
        btn_ahora_no.setDefault(True)
        btn_instalar.setAutoDefault(False)
        btn_ahora_no.setFocus()

    def _area_cambios(self, act) -> QWidget:
        cont = QWidget()
        v = QVBoxLayout(cont)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        if not act.cambios:
            # Sin lista estructurada: mostrar las notas tal cual.
            lbl = QLabel(act.notas or "Se recomienda actualizar a la última versión.")
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color:{TEXT}; border:none;")
            v.addWidget(lbl)
            return cont

        grupos = _agrupa(act.cambios)
        total = sum(len(t) for _, t in grupos)

        self._plegado = QWidget()
        pv = QVBoxLayout(self._plegado)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(4)
        planos = [t for _, textos in grupos for t in textos]
        for texto in planos[:self.PLEGADO]:
            pv.addWidget(self._vineta(texto))
        v.addWidget(self._plegado)

        self._desplegado = self._scroll_grupos(grupos)
        self._desplegado.setVisible(False)
        v.addWidget(self._desplegado)

        if total > self.PLEGADO:
            self._btn_ver = QPushButton(f"Ver los {total} cambios")
            self._btn_ver.setFlat(True)
            self._btn_ver.setCursor(Qt.PointingHandCursor)
            self._btn_ver.setStyleSheet(
                f"QPushButton {{ color:{INFO}; border:none; text-align:left; "
                f"padding:2px 0; }} QPushButton:hover {{ text-decoration:underline; }}")
            self._btn_ver.clicked.connect(self._desplegar)
            v.addWidget(self._btn_ver, alignment=Qt.AlignLeft)
        return cont

    def _vineta(self, texto: str) -> QLabel:
        lbl = QLabel(f"•  {texto}")
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color:{TEXT}; border:none;")
        return lbl

    def _scroll_grupos(self, grupos) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(280)  # cabe en 1024×768
        scroll.setStyleSheet("border:none;")
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(0, 0, 8, 0)
        iv.setSpacing(6)
        for grupo, textos in grupos:
            cab = QLabel(grupo)
            cab.setStyleSheet(
                f"color:{TEXT_SEC}; font-weight:bold; font-size:9pt; "
                f"border:none; margin-top:4px;")
            iv.addWidget(cab)
            for t in textos:
                iv.addWidget(self._vineta(t))
        iv.addStretch()
        scroll.setWidget(inner)
        return scroll

    def _desplegar(self):
        self._plegado.setVisible(False)
        self._btn_ver.setVisible(False)
        self._desplegado.setVisible(True)
        self.adjustSize()

    def _on_instalar(self):
        self._resultado = "instalar"
        self.accept()

    def resultado(self) -> str:
        return self._resultado


class DialogoDescarga(QDialog):
    """Progreso de descarga/instalación por etapas. Lo conduce MainWindow."""

    cancelar_solicitado = Signal()
    reintentar_solicitado = Signal()

    ETAPAS = ("Descargar", "Comprobar huella", "Instalar y reabrir")

    def __init__(self, parent):
        super().__init__(parent)
        self._instalando = False
        self.setWindowTitle("Actualizando MiRegistroDigital")
        self.setModal(True)
        self.setFixedWidth(440)
        # Sin botón de cerrar en la barra de título: el flujo se controla aquí.
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        self._etapas_lbl = QLabel()
        self._etapas_lbl.setStyleSheet(f"color:{TEXT_DIM}; font-size:9pt; border:none;")
        root.addWidget(self._etapas_lbl)

        self._estado = QLabel("Preparando la descarga…")
        self._estado.setWordWrap(True)
        self._estado.setStyleSheet(f"color:{TEXT}; border:none;")
        root.addWidget(self._estado)

        self._barra = QProgressBar()
        self._barra.setRange(0, 0)  # indeterminada hasta el primer tick
        self._barra.setTextVisible(False)
        root.addWidget(self._barra)

        self._fila = QHBoxLayout()
        self._fila.addStretch()
        self._btn_reintentar = QPushButton("Reintentar")
        self._btn_reintentar.setFixedHeight(32)
        self._btn_reintentar.setVisible(False)
        self._btn_reintentar.clicked.connect(self._on_reintentar)
        self._btn_cancelar = QPushButton("Cancelar")
        self._btn_cancelar.setFixedHeight(32)
        self._btn_cancelar.clicked.connect(self._on_cancelar)
        self._btn_cerrar = QPushButton("Cerrar")
        self._btn_cerrar.setFixedHeight(32)
        self._btn_cerrar.setVisible(False)
        self._btn_cerrar.clicked.connect(self.reject)
        self._fila.addWidget(self._btn_reintentar)
        self._fila.addWidget(self._btn_cancelar)
        self._fila.addWidget(self._btn_cerrar)
        root.addLayout(self._fila)

        self._set_etapa(0)

    # ── Etapas ──────────────────────────────────────────────────────────────
    def _set_etapa(self, activa: int) -> None:
        partes = []
        for i, nombre in enumerate(self.ETAPAS):
            if i < activa:
                partes.append(f"✓ {nombre}")
            elif i == activa:
                partes.append(f"● {nombre}")
            else:
                partes.append(nombre)
        self._etapas_lbl.setText("   →   ".join(partes))

    # ── API pública (la llama MainWindow en respuesta a las señales) ─────────
    def set_progreso(self, bajados: int, total: int) -> None:
        self._set_etapa(0)
        if total > 0:
            if self._barra.maximum() == 0:
                self._barra.setRange(0, total)
            self._barra.setValue(bajados)
            mb = bajados / 1e6
            mt = total / 1e6
            self._estado.setText(f"Descargando… {mb:.1f} / {mt:.1f} MB")
        else:
            self._estado.setText(f"Descargando… {bajados / 1e6:.1f} MB")

    def set_verificando(self) -> None:
        self._set_etapa(1)
        self._barra.setRange(0, 0)
        self._estado.setText("Comprobando la huella de seguridad…")

    def set_instalando(self) -> None:
        self._instalando = True
        self._set_etapa(2)
        self._barra.setRange(0, 0)
        self._estado.setText(
            "Instalando y reabriendo la aplicación…\n"
            "La aplicación se cerrará en unos segundos para completar la "
            "actualización.")
        self._btn_cancelar.setVisible(False)
        self._btn_reintentar.setVisible(False)
        # Si el instalador no tumbó la app en 90 s, ofrecer salida manual.
        QTimer.singleShot(90_000, lambda: self._btn_cerrar.setVisible(True))

    def set_error(self, motivo: str) -> None:
        self._barra.setRange(0, 1)
        self._barra.setValue(0)
        self._estado.setText(motivo)
        self._estado.setStyleSheet(f"color:{DANGER}; border:none;")
        self._btn_cancelar.setText("Cerrar")
        self._btn_reintentar.setVisible(True)
        self._btn_reintentar.setFocus()

    # ── Internos ────────────────────────────────────────────────────────────
    def _on_cancelar(self):
        if self._instalando:
            return
        self.cancelar_solicitado.emit()
        self.reject()

    def _on_reintentar(self):
        self._estado.setStyleSheet(f"color:{TEXT}; border:none;")
        self._btn_reintentar.setVisible(False)
        self._btn_cancelar.setText("Cancelar")
        self._barra.setRange(0, 0)
        self._estado.setText("Reintentando la descarga…")
        self.reintentar_solicitado.emit()

    def closeEvent(self, event):
        # Mientras instala, el diálogo no se puede cerrar: el instalador manda.
        if self._instalando:
            event.ignore()
            return
        super().closeEvent(event)
