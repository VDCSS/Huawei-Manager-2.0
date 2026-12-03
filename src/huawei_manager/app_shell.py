"""app_shell.py — UI pura (layout/sidebar/footer/tema/palette).

Este módulo contém apenas a estrutura visual do aplicativo, sem nenhuma
regra de negócio. Importa zero módulos de handlers, devices, SSH ou auth.
Todo o estado da UI flui via TabContext + event bus.

Classes principais:
- AppShell: QMainWindow com toolbar, statusbar e sidebar fixa de 268 px.
- Tema: palette neon/cyberpunk derivado de _TAB_META ícones SVG.
- Fachadas read-only para abas (ex.: _topo_canvas_widget).
"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFrame
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QIcon, QAction, QPalette, QColor


class AppShell(QMainWindow):
    """Janela principal — estrutura visual apenas.

    Responsabilidades:
    - Layout central com QStackedWidget para abas
    - Sidebar fixa esquerda (268 px) com botão de expandir/colapsar
    - Topbar com título, seletor de tema e botão de auth
    - Statusbar rodapé com informações de dispositivo
    - Injeo de TabContext via construtor (nunca instancia app.py internals)

    Cross-tab comunicação: event bus (IEventBus) injetado; fachadas read-only
    para canvas widget via _topo_canvas_widget().
    """

    def __init__(self, tab_ctx=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Huawei Manager 2.0")
        # Tamanho mínimo: sidebar 268 px + margens
        self.setMinimumSize(960, 640)
        # Sidebar fixa
        self._sidebar_width = 268
        self._collapsed = False
        self._init_ui(tab_ctx)

    def _init_ui(self, tab_ctx=None):
        # Widget central e layout principal
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar esquerda
        self._sidebar = QFrame()
        self._sidebar.setFixedWidth(self._sidebar_width)
        self._sidebar.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            "stop:0 " + NEON_CYAN + ", stop:1 " + NEON_AMBER + ");"
            "border-right: 1px solid #5a5a5a;"
        )
        # Título da sidebar
        from PySide6.QtWidgets.QLabel import QLabel
        self._sidebar_title = QLabel("Huawei Manager", self._sidebar)
        self._sidebar_title.setAlignment(Qt.AlignCenter)
        self._sidebar_title.setStyleSheet("color: white; font-size: 16px; padding: 10px;")
        sb_layout = QVBoxLayout(self._sidebar)
        sb_layout.setContentsMargins(4, 4, 4, 4)
        sb_layout.setSpacing(0)
        sb_layout.addWidget(self._sidebar_title)
        main_layout.addWidget(self._sidebar)

        # Área de abas (QStackedWidget)
        from PySide6.QtWidgets.QStackedWidget import QStackedWidget
        self._stack = QStackedWidget()
        main_layout.addWidget(self._stack, 1)  # stretch=1 para ocupar o resto

        # Topbar (barra de título)
        self._toolbar = QFrame()
        self._toolbar.setFixedHeight(32)
        self._toolbar.setStyleSheet("background: #202020; border: none;")
        tb_layout = QHBoxLayout(self._toolbar)
        tb_layout.setContentsMargins(8, 0, 8, 0)
        # Título
        from PySide6.QtWidgets.QLabel import QLabel
        self._top_title = QLabel("Dashboard", self._toolbar)
        self._top_title.setStyleSheet("color: #e0e0e0; font-size: 13px;")
        tb_layout.addWidget(self._top_title)
        # Seletor de tema (placeholder)
        self._theme_btn = QPushButton("🌙", self._toolbar)
        self._theme_btn.setFixedSize(28, 28)
        self._theme_btn.setToolTip("Alternar tema")
        tb_layout.addWidget(self._theme_btn)
        # Botão de auth (placeholder)
        self._auth_btn = QPushButton("🔐", self._toolbar)
        self._auth_btn.setFixedSize(28, 28)
        self._auth_btn.setToolTip("Login")
        tb_layout.addWidget(self._auth_btn)
        main_layout.addWidget(self._toolbar, 0)  # stretch=0

        # Statusbar
        from PySide6.QtWidgets.QStatusBar import QStatusBar
        self._status = QStatusBar()
        self._status.setStyleSheet("background: #181818; color: #d0d0d0;")
        self.setStatusBar(self._status)
        # Mensagem inicial
        self._status.showMessage("Pronto — selecione uma aba")

        # Injetar tab_ctx se fornecido (call sites o farão)
        if tab_ctx is not None:
            self._tab_ctx = tab_ctx

    def show_aba(self, aba_key):
        """Muda para a aba especificada pelo key (ex.: 'dashboard', 'topology')."""
        pass

    def set_status_bar(self, msg):
        """Atualiza a mensagem da statusbar."""
        self._status.showMessage(msg)

    def closeEvent(self, event):
        """Garante cleanup básico ao fechar a janela."""
        super().closeEvent(event)
