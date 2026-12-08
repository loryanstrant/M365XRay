"""Load or clear fictional demo data.

Usage (from the repository root):
    python -m scripts.seed_demo            # load, unless demo data is already loaded
    python -m scripts.seed_demo --reset    # clear the demo rows, then load them again
    python -m scripts.seed_demo --clear    # remove the demo rows

Demo data is a fictional "Contoso (demo)" tenant: ``demo-`` IDs, people
``user-001`` …, all-zero GUIDs. It never touches credentials (``app_config``) or
sign-in accounts (``app_users``), makes no calls to Microsoft, and refuses to
load when real collected data is present. Nothing runs this automatically.
"""
from __future__ import annotations

import argparse
import asyncio

from scripts.demo import RealDataPresent, clear_demo, seed_demo
from shared.db import SessionLocal
from shared.migrate import upgrade_to_head


async def seed(reset: bool = False) -> dict:
    """Load demo data (``reset`` clears existing demo rows first)."""
    async with SessionLocal() as session:
        return (await seed_demo(session, reset=reset)).as_dict()


async def clear() -> dict[str, int]:
    async with SessionLocal() as session:
        return await clear_demo(session)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Load or clear fictional demo data.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--reset", action="store_true", help="clear demo rows, then load again")
    group.add_argument("--clear", action="store_true", help="remove demo rows")
    args = parser.parse_args(argv)

    upgrade_to_head()
    if args.clear:
        removed = asyncio.run(clear())
        print(f"Cleared demo data: {removed or 'nothing to clear'}.")
        return
    try:
        result = asyncio.run(seed(reset=args.reset))
    except RealDataPresent as exc:
        print(str(exc))
        raise SystemExit(1) from exc
    if result["status"] == "already_loaded":
        print("Demo data is already loaded. Use --reset to load it again.")
    else:
        print(f"Loaded demo data: {result['counts']}.")


if __name__ == "__main__":
    main()
