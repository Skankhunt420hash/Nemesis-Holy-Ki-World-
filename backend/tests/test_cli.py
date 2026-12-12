from sqlalchemy import select

from nemesis.cli import main
from nemesis.core.database import session_scope
from nemesis.domain.models import User, World


def test_create_user_via_cli(monkeypatch, capsys):
    monkeypatch.setenv("NEMESIS_NEW_USER_PASSWORD", "A-Strong-Password-42")
    assert main(["create-user", "--username", "elij", "--role", "owner"]) == 0
    with session_scope() as s:
        user = s.scalar(select(User).where(User.username == "elij"))
        assert user.role == "owner"
        assert "A-Strong-Password-42" not in user.password_hash


def test_cli_rejects_weak_password(monkeypatch):
    monkeypatch.setenv("NEMESIS_NEW_USER_PASSWORD", "short")
    assert main(["create-user", "--username", "x1x", "--role", "viewer"]) == 1


def test_seed_genesis_via_cli(capsys):
    assert main(["seed-genesis"]) == 0
    assert main(["seed-genesis"]) == 0
    out = capsys.readouterr().out
    assert "DEVELOPMENT FIXTURE" in out and "already exists" in out
    with session_scope() as s:
        assert s.scalar(select(World.slug)) == "genesis-c-63"
