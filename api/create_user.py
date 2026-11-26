"""Create a dashboard user, or reset their password. Prompts, so nothing lands in shell history.

docker compose run --rm api python -m api.create_user you@example.com
"""

from __future__ import annotations

import getpass
import sys

from sqlalchemy import delete, select

from api.auth import hash_password
from api.deps import _sessionmaker
from pipeline.db.models import AuthSession, User

MIN_LENGTH = 10


def ask_password() -> str | None:
    print("Type a password. Nothing shows while you type; press Enter when done.")
    for _ in range(3):
        password = getpass.getpass(f"Password (at least {MIN_LENGTH} characters): ")
        if len(password) < MIN_LENGTH:
            print(f"Too short: {len(password)} characters, need {MIN_LENGTH}. Try again.")
        elif password != getpass.getpass("Repeat the same password: "):
            print("The two passwords are different. Try again.")
        else:
            return password
    return None


def main() -> int:
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print(__doc__)
        return 2
    email = sys.argv[1].strip().lower()
    password = ask_password()
    if password is None:
        print("NOT SAVED: no valid password after 3 tries. Run the command again.")
        return 1
    with _sessionmaker()() as session:
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            session.add(User(email=email, password_hash=hash_password(password)))
        else:
            user.password_hash = hash_password(password)
            session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        session.commit()
    print(f"SAVED. You can now sign in as {email}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
