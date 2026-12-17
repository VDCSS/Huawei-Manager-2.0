"""Agente: convenções de nomes e ``from __future__ import annotations``.

Checagens estruturais mais amplas (TODO, print, bare except, type: ignore)
vivem no agente ``repo_hygiene``.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.style")

QT_EVENT_OVERRIDES: frozenset[str] = frozenset({
    "mousePressEvent", "mouseMoveEvent", "mouseReleaseEvent",
    "mouseDoubleClickEvent", "enterEvent", "leaveEvent",
    "keyPressEvent", "keyReleaseEvent", "focusInEvent", "focusOutEvent",
    "resizeEvent", "moveEvent", "paintEvent", "closeEvent", "contextMenuEvent",
    "dragEnterEvent", "dragMoveEvent", "dragLeaveEvent", "dropEvent",
    "wheelEvent", "showEvent", "hideEvent", "changeEvent", "timerEvent",
    "actionEvent", "hoverEnterEvent", "hoverMoveEvent", "hoverLeaveEvent",
    "inputMethodEvent", "tabletEvent", "nativeEvent", "event", "eventFilter",
    "setText", "text", "isVisible", "setToolTip", "setCursor", "setOpacity",
    "setAlignment", "setSizePolicy", "setContentsMargins", "setPixmap",
    "setFixedWidth", "setFixedHeight", "setMinimumHeight", "setMinimumWidth",
    "setMaximumHeight", "setMaximumWidth", "setStyleSheet", "setTabOrder",
    "addTab", "setTab", "setCentralWidget", "setWindowTitle", "setWindowIcon",
    "setWindowOpacity", "setWindowFlags", "setMinimumSize", "setMaximumSize",
    "setGeometry", "setHidden", "setVisible", "deleteLater", "findChild",
    "findChildren", "parentWidget", "children", "parent", "setParent",
    "layout", "setLayout", "update", "repaint", "setFocus", "hasFocus",
    "setDisabled", "setEnabled", "isEnabled", "isHidden", "isWindow",
    "isActiveWindow", "setAttribute", "testAttribute", "setStyle",
    "setGraphicsEffect", "graphicsEffect", "setContextMenuPolicy",
    "setAcceptDrops", "setMouseTracking", "setUpdatesEnabled", "unsetCursor",
    "mapToGlobal", "mapFromGlobal", "rect", "geometry", "width", "height",
    "size", "pos", "x", "y", "focusWidget", "sizeHint", "minimumSizeHint",
    "sizePolicy", "adjustSize", "setSpacing", "spacing", "setMargin", "margin",
    "addWidget", "addLayout", "addSpacing", "addStretch", "addSeparator",
    "insertWidget", "insertLayout", "insertSpacing", "insertStretch",
    "removeWidget", "removeLayout", "takeAt", "count", "itemAt", "indexOf",
    "setMenuBar", "setStatusBar", "setCornerWidget", "setTabWidget",
    "setToolButtonStyle", "setFloating", "setFeatures", "setAllowedAreas",
    "setWidget", "setWidgetResizable",
})


def _py_files(root: Path) -> list[Path]:
    src = root / "src"
    return sorted(src.rglob("*.py")) if src.is_dir() else []


def _has_future_annotations(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )


def scan(root: Path) -> AgentResult:
    findings: list[AgentFinding] = []
    for path in _py_files(root):
        if ".venv" in path.parts:
            continue
        if path.name in {"__init__.py", "__main__.py"}:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        rel = str(path.relative_to(root))

        if not _has_future_annotations(tree):
            findings.append(AgentFinding(
                path=rel, line=1,
                message="Falta `from __future__ import annotations`",
                severity="info", rule_id="STY003", category="estilo",
                suggestion="Adicione o import após a docstring",
            ))

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                if (
                    node.name in QT_EVENT_OVERRIDES
                    or node.name.startswith("__")
                    or node.name.startswith("visit_")
                    or node.name == "generic_visit"
                ):
                    continue
                if node.name != node.name.lower():
                    findings.append(AgentFinding(
                        path=rel, line=node.lineno,
                        message=f"Função '{node.name}' não segue snake_case",
                        severity="info", rule_id="STY001", category="estilo",
                        suggestion="Renomeie para snake_case",
                    ))
            elif isinstance(node, ast.ClassDef):
                if node.name != node.name[:1].upper() + node.name[1:]:
                    findings.append(AgentFinding(
                        path=rel, line=node.lineno,
                        message=f"Classe '{node.name}' não segue PascalCase",
                        severity="info", rule_id="STY002", category="estilo",
                        suggestion="Renomeie para PascalCase",
                    ))

    n = len(findings)
    summary = f"{n} problema(s) de estilo" if n else "Estilo OK"
    return AgentResult(name="style", status="ok", summary=summary, findings=findings)
