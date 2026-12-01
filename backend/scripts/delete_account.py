"""Delete one account from the terminal, the same way the Account page does, for an account nobody can log in to.

    python scripts/delete_account.py 3

Stop the API first (systemctl stop research-helper-api) so no agent is working on the account, and start it
again afterwards. The script shows the account's name and asks for it to be typed before anything is deleted.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research_helper import api, config  # noqa: E402
from research_helper.db import Database  # noqa: E402
from research_helper.gmail import GmailError  # noqa: E402


def main():
    researcher_id = int(sys.argv[1])
    person = api.live_db.get_researcher(researcher_id)
    if not person:
        print("No account with that id.")
        return
    typed = input(f"This deletes account {researcher_id} ({person['name']}) and everything in it. "
                  f"Type the name to confirm: ")
    if typed.strip() != person["name"]:
        print("The name does not match. Nothing was deleted.")
        return
    account = api.live_db.get_gmail_account(researcher_id)
    if account:
        try:
            if api.gmail.configured:
                api.gmail.revoke(api.gmail.refresh_token(account))
                print("Gmail permission cancelled with Google.")
        except GmailError:
            print("Could not cancel the Gmail permission with Google; the stored token is deleted anyway.")
    api._remove_files(api.live_db.delete_researcher(researcher_id))
    api._remove_sandbox(researcher_id)
    if config.LEGACY_SANDBOX_DB.exists():
        api._remove_files(Database(config.LEGACY_SANDBOX_DB).delete_researcher(researcher_id))
    print(f"Account {researcher_id} is deleted.")


if __name__ == "__main__":
    main()
