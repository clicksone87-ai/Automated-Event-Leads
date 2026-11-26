"""Manage the do-not-contact list (email addresses and domains). Uses no API.

python -m pipeline.scripts.do_not_contact list
python -m pipeline.scripts.do_not_contact add info@x.com --reason "asked us to stop"
python -m pipeline.scripts.do_not_contact remove x.com
"""

from __future__ import annotations

import argparse

from sqlalchemy import select

from pipeline.db.models import DoNotContact
from pipeline.db.session import make_sessionmaker
from pipeline.outreach.do_not_contact import block, normalize_entry, unblock
from pipeline.settings import get_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["list", "add", "remove"])
    parser.add_argument("value", nargs="?")
    parser.add_argument("--reason")
    args = parser.parse_args(argv)
    if args.action != "list" and not args.value:
        parser.error("give an email address or a domain")
    with make_sessionmaker(get_settings().database_url)() as session:
        if args.action == "list":
            for row in session.scalars(select(DoNotContact).order_by(DoNotContact.value)):
                print(f"{row.value}  {row.reason or ''}".rstrip())
            return 0
        try:
            value = normalize_entry(args.value)
        except ValueError as exc:
            parser.error(str(exc))
        if args.action == "add":
            block(session, [value], args.reason)
            print(f"blocked {value}")
        else:
            print(f"removed {value}" if unblock(session, [value]) else f"{value} was not listed")
        session.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
