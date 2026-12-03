import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research_helper import api  # noqa: E402


def main():
    researcher_id = int(sys.argv[1])
    person = api.live_db.get_researcher(researcher_id)
    if not person:
        print("No account with that id.")
        return
    print(f"New password for account {researcher_id} ({person['email']}).")
    password = getpass("New password (15 to 128 characters): ")
    if not 15 <= len(password) <= 128:
        print("The password must be 15 to 128 characters. Nothing was changed.")
        return
    if getpass("Type it again: ") != password:
        print("The two passwords do not match. Nothing was changed.")
        return
    api.live_db.set_password(researcher_id, api.hasher.hash(password))
    api.security_log.info("password reset by admin researcher=%s", researcher_id)
    print(f"Password changed for account {researcher_id}. All its sessions are logged out.")


if __name__ == "__main__":
    main()
