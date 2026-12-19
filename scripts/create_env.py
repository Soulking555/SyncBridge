"""Create .env from .env.example, replacing each placeholder with a random secret.

If .env exists, only settings it lacks are added. Existing values never change.
"""

import secrets
from pathlib import Path

PLACEHOLDER = "change-me"


def fill(line: str) -> str:
    name, separator, value = line.partition("=")
    if separator and not line.startswith("#") and value.startswith(PLACEHOLDER):
        return f"{name}={secrets.token_hex(24)}"
    return line


def create_env(example: Path, target: Path) -> None:
    """Raise FileExistsError rather than replace existing secrets."""
    lines = [fill(line) for line in example.read_text(encoding="utf-8").splitlines()]
    with target.open("x", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(lines) + "\n")


def read_names(text: str) -> set[str]:
    lines = (line.strip() for line in text.splitlines())
    return {line.partition("=")[0] for line in lines if "=" in line and not line.startswith("#")}


def add_missing(example: Path, target: Path) -> list[str]:
    """Append the settings that target lacks, and return their names."""
    current = target.read_text(encoding="utf-8")
    existing = read_names(current)
    lines = [
        line
        for line in example.read_text(encoding="utf-8").splitlines()
        if read_names(line) - existing
    ]
    if lines:
        with target.open("a", encoding="utf-8", newline="\n") as file:
            file.write("" if current.endswith("\n") else "\n")
            file.write("\n".join(fill(line) for line in lines) + "\n")
    return [line.partition("=")[0] for line in lines]


if __name__ == "__main__":
    root = Path(__file__).parents[1]
    example, target = root / ".env.example", root / ".env"
    try:
        create_env(example, target)
        print("Created .env")
    except FileExistsError:
        added = add_missing(example, target)
        print(f"Added to .env: {', '.join(added)}" if added else ".env is already complete.")
