import argparse
from getpass import getpass

from sqlalchemy import select

from .auth import hash_password, is_allowed_email, normalize_email
from .config import ALLOWED_EMAIL_DOMAIN, BOOTSTRAP_ADMINS
from .database import SessionLocal
from .models import User
from .seed import init_db


def main() -> None:
    default_email = BOOTSTRAP_ADMINS[0] if BOOTSTRAP_ADMINS else None
    parser = argparse.ArgumentParser(description="Create or reset a local account password.")
    parser.add_argument("--email", default=default_email, required=default_email is None)
    parser.add_argument("--admin", action="store_true", help="grant administrator role")
    args = parser.parse_args()

    email = normalize_email(args.email)
    if not is_allowed_email(email):
        parser.error(f"Email must end in @{ALLOWED_EMAIL_DOMAIN}")

    password = getpass("New password (8-128 characters): ")
    if not 8 <= len(password) <= 128:
        parser.error("Password must be 8-128 characters")
    if password != getpass("Confirm password: "):
        parser.error("Passwords do not match")

    init_db(seed_demo=False)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, name=email.split("@", 1)[0], roles="buyer,seller")
            db.add(user)
        user.password_hash = hash_password(password)
        if args.admin or email in BOOTSTRAP_ADMINS:
            roles = user.role_set | {"admin"}
            user.roles = ",".join(sorted(roles))
        db.commit()

    print(f"Password saved for {email}.")


if __name__ == "__main__":
    main()
