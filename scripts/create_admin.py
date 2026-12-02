#!/usr/bin/env python3
"""Create the first ADMIN (or another account) without going through the web API.

    python scripts/create_admin.py                    # asks for username and password (password is not echoed)
    python scripts/create_admin.py --role operator    # any role: admin | operator | analyst | viewer | demo_viewer

Uses the same database and rules as the server (DATABASE_URL / .env). The password never appears on the command line or in any log.
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.rbac import ROLES  # noqa: E402
from app.database.session import SessionLocal, init_db  # noqa: E402
from app.services import auth_service  # noqa: E402
from app.services.errors import ServiceError  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--username")
    ap.add_argument("--role", default="admin", choices=ROLES)
    ap.add_argument("--display-name")
    args = ap.parse_args()
    settings = get_settings()
    username = args.username or input("Username: ").strip()
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.", file=sys.stderr)
        return 1
    init_db()
    with SessionLocal() as db:
        try:
            user = auth_service.create_user(db, username=username, password=password, role=args.role, display_name=args.display_name, settings=settings)
        except ServiceError as exc:
            print(f"Error: {exc.message}", file=sys.stderr)
            return 1
    print(f"Created {user.role} '{user.username}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
