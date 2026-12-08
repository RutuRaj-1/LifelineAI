"""Secure Administrative CLI for LifeLine AI (Prompt 05).

Provides explicit, operator-invoked provisioning of platform administrators without
hardcoded default credentials or automatic startup creation.

Usage:
    python -m backend.app.cli create-admin
"""
import argparse
import getpass
import re
import sys
from .db import FirestoreSession as Session

from .db import SessionLocal
from .models import AccessAuditEvent, User
from .security import hash_password

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def create_platform_admin(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    phone: str | None = None,
) -> User:
    """Validates and provisions an explicit platform administrator account securely."""
    norm_email = email.strip().lower()
    if not EMAIL_RE.match(norm_email):
        raise ValueError("Invalid email address format.")
    if not full_name or len(full_name.strip()) < 2:
        raise ValueError("Full name must be at least 2 characters.")
    if not password or len(password) < 8:
        raise ValueError("Administrator password must be at least 8 characters.")

    existing = db.query(User).filter(User.email == norm_email).first()
    if existing:
        raise ValueError(f"An account with email '{norm_email}' already exists (role={existing.role}).")

    admin_user = User(
        email=norm_email,
        password_hash=hash_password(password),
        full_name=full_name.strip(),
        role="admin",
        phone=phone.strip() if phone else None,
        hospital_id=None,
    )
    db.add(admin_user)
    db.flush()

    db.add(
        AccessAuditEvent(
            actor_user_id=admin_user.id,
            action="PLATFORM_ADMIN_PROVISIONED",
            outcome="RECORDED",
            entity_type="user",
            entity_id=admin_user.id,
            detail=f"Explicit operator CLI creation for admin {norm_email}",
        )
    )
    db.commit()
    db.refresh(admin_user)
    return admin_user


def _cmd_create_admin(args: argparse.Namespace) -> int:
    email = args.email or input("Administrator email: ").strip()
    full_name = args.full_name or input("Full name: ").strip()
    phone = args.phone
    if args.password_stdin:
        password = sys.stdin.read().rstrip("\r\n")
    else:
        pw1 = getpass.getpass("Password (min 8 chars): ")
        pw2 = getpass.getpass("Confirm password: ")
        if pw1 != pw2:
            print("Error: Passwords do not match.", file=sys.stderr)
            return 1
        password = pw1

    with SessionLocal() as db:
        try:
            u = create_platform_admin(db, email=email, full_name=full_name, password=password, phone=phone)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    print(f"Created platform administrator user #{u.id} ({u.email}).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.app.cli", description="LifeLine AI operator CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_admin = sub.add_parser("create-admin", help="Securely provision a platform administrator account")
    p_admin.add_argument("--email", help="Administrator email address")
    p_admin.add_argument("--full-name", help="Administrator full name")
    p_admin.add_argument("--phone", default=None, help="Optional contact phone")
    p_admin.add_argument("--password-stdin", action="store_true", help="Read password from stdin cleanly")
    p_admin.set_defaults(func=_cmd_create_admin)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
