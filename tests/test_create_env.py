from pathlib import Path

import pytest

from scripts.create_env import create_env

ROOT = Path(__file__).parents[1]


def read_values(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_every_placeholder_gets_a_different_secret(tmp_path):
    target = tmp_path / ".env"
    create_env(ROOT / ".env.example", target)

    example, created = read_values(ROOT / ".env.example"), read_values(target)
    secrets = [created[name] for name, value in example.items() if value.startswith("change-me")]

    assert created.keys() == example.keys()
    assert secrets
    assert "change-me" not in "".join(created.values())
    assert len(set(secrets)) == len(secrets)
    assert all(len(secret) >= 32 for secret in secrets)


def test_existing_file_is_never_overwritten(tmp_path):
    target = tmp_path / ".env"
    target.write_text("KEEP=me", encoding="utf-8")

    with pytest.raises(FileExistsError):
        create_env(ROOT / ".env.example", target)

    assert target.read_text(encoding="utf-8") == "KEEP=me"
