"""Create a private dotenv file once; never print secrets or overwrite."""
import os
import secrets
from pathlib import Path


def main():
    path = Path(".env")
    values = {
        "POSTGRES_ADMIN_PASSWORD": secrets.token_hex(32),
        "N8N_DB_PASSWORD": secrets.token_hex(32),
        "N8N_ENCRYPTION_KEY": secrets.token_hex(32),
        "N8N_LOCAL_PORT": "5678",
    }
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SystemExit(".env exists; refusing to overwrite. Preserve the encryption key.")
    with os.fdopen(fd, "w") as out:
        for name, value in values.items():
            out.write(f"{name}={value}\n")
    print("Private .env created (0600). Do not share or commit it.")


if __name__ == "__main__":
    main()
