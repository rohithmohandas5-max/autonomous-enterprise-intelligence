"""Manage AEIP accounts from the command line (needs database owner access, i.e. the server's .env).

There is no default account and no default password. Create the first administrator here:

    python scripts/manage_users.py create --email you@example.com --role admin
        (prompts twice for the password; nothing is echoed or logged)
    printf '%s' "$PASSWORD" | python scripts/manage_users.py create --email ci@example.test --role admin --password-stdin
    python scripts/manage_users.py invite --email analyst@example.com --role analyst   # prints a one-time link
    python scripts/manage_users.py reset --email user@example.com                      # prints a one-time link
    python scripts/manage_users.py set-role --email user@example.com --role viewer
    python scripts/manage_users.py disable --email user@example.com
    python scripts/manage_users.py list
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.auth import service as auth  # noqa: E402
from app.auth.passwords import PasswordPolicyError  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.database.session import get_engine  # noqa: E402


def _user_id(engine, email: str) -> int:
    email = auth.normalise_email(email)
    for u in auth.list_users(engine):
        if u["email"] == email:
            return u["id"]
    raise SystemExit(f"No account for {email}")


def _link(token: str, purpose: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/account/setup#purpose={purpose}&token={token}"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="create an account with a password")
    c.add_argument("--email", required=True)
    c.add_argument("--role", choices=auth.ROLES, required=True)
    c.add_argument("--name")
    c.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    i = sub.add_parser("invite", help="create an account and print a one-time setup link")
    i.add_argument("--email", required=True)
    i.add_argument("--role", choices=auth.ROLES, required=True)
    i.add_argument("--name")
    r = sub.add_parser("reset", help="print a one-time password reset link")
    r.add_argument("--email", required=True)
    s = sub.add_parser("set-role")
    s.add_argument("--email", required=True)
    s.add_argument("--role", choices=auth.ROLES, required=True)
    for name in ("disable", "enable"):
        sub.add_parser(name).add_argument("--email", required=True)
    sub.add_parser("list")
    a = p.parse_args()

    settings, engine = get_settings(), get_engine()
    try:
        if a.cmd == "create":
            if a.password_stdin:
                password = sys.stdin.read().rstrip("\r\n")
            else:
                password = getpass.getpass("New password: ")
                if getpass.getpass("Repeat password: ") != password:
                    raise SystemExit("The passwords do not match.")
            uid = auth.create_user(engine, settings, a.email, a.role, a.name, password=password)
            auth.audit(engine, "user_create", actor_email="cli", target=a.email.lower(), details={"role": a.role})
            print(f"Created {a.role} account {a.email.lower()} (id {uid}).")
        elif a.cmd == "invite":
            uid = auth.create_user(engine, settings, a.email, a.role, a.name)
            token = auth.issue_account_token(engine, settings, uid, "invite")
            auth.audit(engine, "user_create", actor_email="cli", target=a.email.lower(), details={"role": a.role})
            print(f"One-time setup link (valid {settings.account_token_ttl_minutes} min):\n{_link(token, 'invite')}")
        elif a.cmd == "reset":
            uid = _user_id(engine, a.email)
            token = auth.issue_account_token(engine, settings, uid, "reset")
            auth.audit(engine, "reset_link_issued", actor_email="cli", target=a.email.lower())
            print(f"One-time reset link (valid {settings.account_token_ttl_minutes} min):\n{_link(token, 'reset')}")
        elif a.cmd in ("set-role", "disable", "enable"):
            uid = _user_id(engine, a.email)
            auth.update_user(engine, uid, role=getattr(a, "role", None),
                             is_active={"disable": False, "enable": True}.get(a.cmd))
            auth.audit(engine, "user_update", actor_email="cli", target=a.email.lower(), details={"cmd": a.cmd})
            print("Updated.")
        else:
            for u in auth.list_users(engine):
                state = "active" if u["is_active"] else "disabled"
                pw = "password set" if u["has_password"] else "invitation pending"
                print(f"{u['id']:>4}  {u['email']:<40} {u['role']:<8} {state:<8} {pw}")
    except (auth.AccountError, PasswordPolicyError) as exc:
        raise SystemExit(str(exc)) from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
