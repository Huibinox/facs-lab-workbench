from getpass import getpass
import hashlib
import json
from pathlib import Path
import secrets

password = getpass("New schedule admin password: ")
if not 8 <= len(password) <= 128 or password != getpass("Repeat password: "):
    raise SystemExit("Passwords must match and have 8 to 128 characters.")
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
Path(__file__).with_name("admin-password.json").write_text(
    json.dumps({"salt": salt.hex(), "hash": digest.hex()}), encoding="utf-8")
