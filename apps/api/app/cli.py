"""Operator CLI. Platform-admin rights are granted here only, never through the API.

python -m app.cli grant-platform-admin you@example.com
python -m app.cli revoke-platform-admin you@example.com
python -m app.cli run-renewals            # run the hourly billing job once
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import func, select

import app.models_registry  # noqa: F401  (all mappers configured)
from app.core.db import dispose_engines, init_engines, system_session


async def _set_platform_admin(email: str, value: bool) -> int:
    from app.modules.auth.models import User

    async with system_session() as s:
        user = (await s.execute(select(User).where(func.lower(User.email) == email.lower()))).scalar_one_or_none()
        if user is None:
            print(f"No user with email {email}", file=sys.stderr)
            return 1
        user.is_platform_admin = value
    print(f"{'Granted' if value else 'Revoked'} platform admin for {email}")
    return 0


async def _run_renewals() -> int:
    from app.modules.billing.service import process_renewals

    print(await process_renewals())
    return 0


async def _main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("grant-platform-admin", "revoke-platform-admin"):
        sub.add_parser(name).add_argument("email")
    sub.add_parser("run-renewals")
    args = parser.parse_args(argv)
    init_engines(null_pool=True)
    try:
        if args.cmd == "run-renewals":
            return await _run_renewals()
        return await _set_platform_admin(args.email, args.cmd == "grant-platform-admin")
    finally:
        await dispose_engines()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(sys.argv[1:])))
