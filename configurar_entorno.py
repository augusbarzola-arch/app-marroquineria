"""Configura ADMIN_USER, ADMIN_PASSWORD (hash bcrypt) y ADMIN_SESSION_SECRET en .env."""
import getpass
import secrets
import sys
from pathlib import Path

import bcrypt

ENV_PATH = Path(__file__).resolve().parent / ".env"


def update_env(path: Path, updates: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pending = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                new_lines.append(f"{key}={pending.pop(key)}")
                continue
        new_lines.append(line)

    if pending:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        for key, val in pending.items():
            new_lines.append(f"{key}={val}")

    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> None:
    password = getpass.getpass("Ingresá la contraseña para el POS: ")
    if not password:
        sys.exit("Error: la contraseña no puede estar vacía.")
    confirm = getpass.getpass("Confirmá la contraseña: ")
    if password != confirm:
        sys.exit("Error: las contraseñas no coinciden.")

    pw_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    session_secret = secrets.token_hex(16)  # 32 caracteres hexadecimales

    update_env(
        ENV_PATH,
        {
            "ADMIN_USER": "admin",
            "ADMIN_PASSWORD": f"'{pw_hash}'",
            "ADMIN_SESSION_SECRET": session_secret,
        },
    )
    print(f"OK: variables ADMIN_USER, ADMIN_PASSWORD (bcrypt) y ADMIN_SESSION_SECRET guardadas en {ENV_PATH.name}.")


if __name__ == "__main__":
    main()
