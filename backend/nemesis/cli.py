"""Administrative command line.

    python -m nemesis.cli create-user --username elij --role owner
    python -m nemesis.cli seed-genesis
    python -m nemesis.cli list-users

Passwords are read interactively (never echoed) or, for automation, from the
NEMESIS_NEW_USER_PASSWORD environment variable. There are no default accounts.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from nemesis.core.database import session_scope
from nemesis.domain.enums import UserRole
from nemesis.domain.models import User


def _read_password() -> str:
    env = os.environ.get("NEMESIS_NEW_USER_PASSWORD")
    if env:
        return env
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        print("Passwords do not match", file=sys.stderr)
        raise SystemExit(2)
    return first


def cmd_create_user(args: argparse.Namespace) -> int:
    from nemesis.core.errors import ConflictError
    from nemesis.security.users import create_user

    password = _read_password()
    try:
        with session_scope() as session:
            user = create_user(
                session,
                username=args.username,
                password=password,
                role=UserRole(args.role),
                email=args.email,
                actor_type="system",
            )
            print(f"Created {user.role} user '{user.username}' ({user.id})")
    except (ValueError, ConflictError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_seed_genesis(_: argparse.Namespace) -> int:
    from nemesis.fixtures.genesis import ensure_genesis_c63

    with session_scope() as session:
        world, created = ensure_genesis_c63(session)
        state = "created" if created else "already exists"
        print(f"[DEVELOPMENT FIXTURE] GENESIS C-63 {state} ({world.id})")
    return 0


def cmd_list_users(_: argparse.Namespace) -> int:
    with session_scope() as session:
        for user in session.scalars(select(User).order_by(User.created_at)):
            print(f"{user.id}  {user.username:<24} {user.role:<9} active={user.is_active}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nemesis")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-user", help="Create a user account")
    p.add_argument("--username", required=True)
    p.add_argument("--role", choices=[r.value for r in UserRole], default=UserRole.VIEWER.value)
    p.add_argument("--email")
    p.set_defaults(func=cmd_create_user)

    sub.add_parser("seed-genesis", help="Create the GENESIS C-63 development fixture").set_defaults(func=cmd_seed_genesis)
    sub.add_parser("list-users", help="List user accounts").set_defaults(func=cmd_list_users)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
