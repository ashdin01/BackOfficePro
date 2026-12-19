"""
The ATRIA login used by the daily sales import.

It is kept in the operating system's keystore (Windows Credential Manager), never
in the database, so it is not in backups and a replacement PC needs it entered
again. There is deliberately no plain-text fallback: if the keystore cannot hold
it, saving fails and says so.
"""
import logging
import os

from utils.secret_store import get_secret, set_secret

USER_KEY = "atria_username"
PASS_KEY = "atria_password"


def status() -> dict:
    """{'source': keystore | environment | incomplete | none, 'username': str}"""
    user, password = get_secret(USER_KEY), get_secret(PASS_KEY)
    if user and password:
        return {"source": "keystore", "username": user}
    env_user, env_pass = os.environ.get("ATRIA_USERNAME", ""), os.environ.get("ATRIA_PASSWORD", "")
    if env_user and env_pass:
        return {"source": "environment", "username": env_user}
    if user or password:
        return {"source": "incomplete", "username": user}
    return {"source": "none", "username": ""}


def save(username: str, password: str) -> tuple[bool, str]:
    """Store the login. A blank password keeps the one already saved."""
    username, password = username.strip(), password
    if not username:
        return False, "Enter the ATRIA username."
    if not password:
        password = get_secret(PASS_KEY)
        if not password:
            return False, "Enter the ATRIA password."
    if not (set_secret(USER_KEY, username) and set_secret(PASS_KEY, password)):
        return False, ("Windows could not store the login, so nothing was saved. "
                       "It is never kept anywhere less safe.")
    if get_secret(USER_KEY) != username or get_secret(PASS_KEY) != password:
        return False, "Windows accepted the login but would not give it back, so it cannot be used."
    return True, "Saved. Sales import automatically at 6:30 and whenever BackOfficePro opens."


def test_login(username: str, password: str) -> tuple[bool, str]:
    """Try the login against ATRIA for real. A blank password uses the saved one."""
    import requests
    import scripts.fetch_atria_sales as atria
    username = username.strip() or get_secret(USER_KEY)
    password = password or get_secret(PASS_KEY)
    if not username or not password:
        return False, "Enter the ATRIA username and password first."
    try:
        atria.login(requests.Session(), username, password)
    except requests.RequestException as e:
        logging.warning("ATRIA login test could not reach ATRIA: %s", e)
        return False, f"Could not reach ATRIA. Check the internet connection.\n\n{e}"
    except RuntimeError as e:
        logging.warning("ATRIA login test failed: %s", e)
        if "failed" in str(e).lower():
            return False, "ATRIA did not accept that username and password."
        return False, str(e)
    return True, "ATRIA accepted this login."
