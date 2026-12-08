"""Testes do modal de perfil (widgets/profile_dialog.py)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication, QLineEdit

from huawei_manager.db import get_connection, init_database
from huawei_manager.user_repository import UserRepository
from huawei_manager.widgets.profile_dialog import ProfileDialog


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "users.db"))
    init_database(c)
    yield c
    c.close()


@pytest.fixture
def repo(conn):
    return UserRepository(conn)


@pytest.fixture
def users(repo):
    admin = repo.create_user("admin1", "adminpass", role="admin")
    tecnico = repo.create_user("tecnico1", "tecpass", role="tecnico")
    return admin, tecnico


def _make(repo, *, role="admin", username="admin1", audit=None) -> ProfileDialog:
    QApplication.instance() or QApplication([])
    return ProfileDialog(
        username=username, role=role, audit=audit, repository=repo
    )


class TestViewMode:
    def test_shows_own_name(self, repo, users):
        dialog = _make(repo)
        assert dialog._view_name.text() == "admin1"
        assert dialog._view_name.isReadOnly() is True

    def test_password_is_fixed_mask(self, repo, users):
        dialog = _make(repo)
        assert dialog._view_password.text() == "\u2022" * 8
        assert dialog._view_password.isReadOnly() is True
        assert dialog._edit_eye.isHidden() is True

    def test_edit_link_admin_only(self, repo, users):
        assert _make(repo, role="admin")._edit_link.isHidden() is False
        tecnico = _make(repo, role="tecnico", username="tecnico1")
        assert tecnico._edit_link.isHidden() is True

    def test_tecnico_cannot_enter_edit_mode(self, repo, users):
        dialog = _make(repo, role="tecnico", username="tecnico1")
        dialog._enter_edit_mode()
        assert dialog._edit_box.isHidden() is True


class TestEditMode:
    def test_lists_all_users_and_selects_own(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        assert dialog._user_list.count() == 2
        assert dialog._selected is not None
        assert dialog._selected.username == "admin1"
        assert dialog._edit_name.text() == "admin1"

    def test_rename_other_user(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        tecnico_id = repo.get_user_by_username("tecnico1").id
        dialog._select_user_id(tecnico_id)
        dialog._edit_name.setText("tecnico_renomeado")
        dialog._save()

        assert repo.get_user_by_username("tecnico_renomeado") is not None
        assert "atualizado" in dialog._success_lbl.text()

    def test_password_update_and_audit_without_secret(self, repo, users):
        audit = MagicMock()
        dialog = _make(repo, audit=audit)
        dialog._enter_edit_mode()
        dialog._new_password.setText("novaSenha9")
        dialog._confirm_password.setText("novaSenha9")
        dialog._save()

        assert repo.verify_password("admin1", "novaSenha9") is not None
        call_repr = repr(audit.log_operation.call_args)
        assert "novaSenha9" not in call_repr
        assert audit.log_operation.call_args.args[0] == "user_update"
        assert "password" in audit.log_operation.call_args.kwargs["fields"]

    def test_password_mismatch_shows_error(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        dialog._new_password.setText("abc123")
        dialog._confirm_password.setText("outra123")
        dialog._save()
        assert "não conferem" in dialog._error_lbl.text()

    def test_empty_username_shows_error(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        dialog._edit_name.setText("   ")
        dialog._save()
        assert "não pode ficar vazio" in dialog._error_lbl.text()

    def test_duplicate_username_shows_error(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        dialog._edit_name.setText("tecnico1")
        dialog._save()
        assert "já existe" in dialog._error_lbl.text()

    def test_nothing_to_change_shows_error(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        dialog._save()
        assert "Nada a alterar" in dialog._error_lbl.text()

    def test_eye_toggles_both_password_fields(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        assert dialog._new_password.echoMode() == QLineEdit.EchoMode.Password
        assert dialog._edit_eye.isHidden() is False

        dialog._toggle_password_visibility()
        assert dialog._new_password.echoMode() == QLineEdit.EchoMode.Normal
        assert dialog._confirm_password.echoMode() == QLineEdit.EchoMode.Normal

        dialog._toggle_password_visibility()
        assert dialog._new_password.echoMode() == QLineEdit.EchoMode.Password

    def test_exit_edit_mode_returns_to_view(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        dialog._exit_edit_mode()
        assert dialog._view_box.isHidden() is False
        assert dialog._edit_box.isHidden() is True
        assert dialog._view_name.text() == "admin1"

    def test_renaming_self_updates_view(self, repo, users):
        dialog = _make(repo)
        dialog._enter_edit_mode()
        dialog._edit_name.setText("admin_novo")
        dialog._save()
        dialog._exit_edit_mode()
        assert dialog._view_name.text() == "admin_novo"
