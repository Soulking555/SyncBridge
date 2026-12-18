"""Create .env from .env.example, replacing each placeholder with a random secret."""

import secrets
import sys
from pathlib import Path

PLACEHOLDER = "change-me"


def create_env(example: Path, target: Path) -> None:
    """Raise FileExistsError rather than replace existing secrets."""
    lines = []
    for line in example.read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator and not line.startswith("#") and value.startswith(PLACEHOLDER):
            line = f"{name}={secrets.token_hex(24)}"
        lines.append(line)

    with target.open("x", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    root = Path(__file__).parents[1]
    try:
        create_env(root / ".env.example", root / ".env")
    except FileExistsError:
        sys.exit(".env already exists and was not changed.")
    print("Created .env")
