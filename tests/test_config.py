from pathlib import Path

from elicznik.config import Config


def test_session_file_relative_to_project_root(tmp_path):
    assert Config(project_root=tmp_path).session_file == tmp_path / "elicznik_session.json"


def test_session_file_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("ELICZNIK_SESSION_FILE", "/tmp/my-session.json")
    assert Config(project_root=tmp_path).session_file == Path("/tmp/my-session.json")


def test_reads_credentials_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ELICZNIK_USERNAME", "alice")
    monkeypatch.setenv("ELICZNIK_PASSWORD", "secret")
    monkeypatch.setenv("ELICZNIK_SITE", "123_45_6")
    cfg = Config(project_root=tmp_path)
    assert cfg.username == "alice"
    assert cfg.password == "secret"
    assert cfg.site == "123_45_6"


def test_explicit_credentials_take_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("ELICZNIK_USERNAME", raising=False)
    monkeypatch.delenv("ELICZNIK_PASSWORD", raising=False)
    cfg = Config(project_root=tmp_path, username="bob", password="pw")
    assert cfg.username == "bob"
    assert cfg.password == "pw"


def test_require_credentials_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("ELICZNIK_USERNAME", raising=False)
    monkeypatch.delenv("ELICZNIK_PASSWORD", raising=False)
    cfg = Config(project_root=tmp_path)
    try:
        cfg.require_credentials()
    except SystemExit:
        pass
    else:
        raise AssertionError("expected SystemExit")


def test_require_credentials_present(tmp_path):
    cfg = Config(project_root=tmp_path, username="bob", password="pw")
    cfg.require_credentials()
