"""Estado privado da aba Gerência (TabModule).

Vive com o módulo :class:`~huawei_manager.tabs.gerencia.page.GerenciaTab`
entre rebuilds; o App não enxerga nenhum destes campos. Widgets ficam em
``None`` após ``dispose()`` (rebuild) — escritas em lote de um processo em
curso toleram ``None`` (guarda nos helpers).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

# Runtime: o default_factory do rb_group instancia QRadioButton em runtime.
from PySide6.QtWidgets import QRadioButton

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PySide6.QtWidgets import QComboBox, QLabel, QTextEdit, QTreeWidget

    from huawei_manager.agents import AgentResult
    from huawei_manager.widgets.neon_button import ActionButton

__all__ = ["GerenciaState"]


@dataclass
class GerenciaState:
    """Widgets, filtros e execução corrente da aba — invisível ao App."""

    tree: QTreeWidget | None = None          # tabela de achados
    summary: QLabel | None = None            # resumo de contagens
    output: QTextEdit | None = None          # saída de DEV/Setup/erros
    rb_group: list[QRadioButton] = field(
        default_factory=lambda: list[QRadioButton]())  # rádios do filtro
    profile_combo: QComboBox | None = None   # perfil Rápido/Completo
    agent_combo: QComboBox | None = None     # filtro por agente
    mode_btn: ActionButton | None = None      # botão Real/Mock
    watcher_btn: ActionButton | None = None   # botão Auto ON/OFF
    active_filter: str = "all"            # "all" | "error" | "warning" | "info" | "new"
    active_agent: str = "all"             # "all" | id do registry
    active_profile: str = "completo"      # "rapido" | "completo"
    last_results: Sequence[AgentResult] = ()  # últimos resultados exibidos
    last_run: str = ""                    # horário da última execução
    new_count: int = 0                    # achados novos vs baseline
    resolved_count: int = 0               # achados resolvidos vs baseline
    cancel_event: threading.Event | None = None  # cancela processo streamado
