import json
import os
import secrets

CONFIG_DIR = os.path.dirname(os.path.abspath(__file__))
COOKIE_SECRET_FILE = os.path.join(CONFIG_DIR, "cookie_secret")

superadmins = []

google = {}

port = 8080
environment = "development"
db_name = "news_crowdsourcing"
database_url = None
make_payments = True
cookie_secret = None

aws = {}


def _load_or_create_cookie_secret(path=COOKIE_SECRET_FILE):
    """Returns a persistent random cookie secret shared by all processes of this installation."""
    try:
        with open(path, "x") as f:
            secret = secrets.token_urlsafe(48)
            f.write(secret)
            return secret
    except FileExistsError:
        with open(path) as f:
            secret = f.read().strip()
        if not secret:
            raise RuntimeError("Cookie secret file %s is empty; delete it to regenerate." % path)
        return secret


def populate_config(filename):
    global superadmins
    global google
    global port
    global environment
    global db_name
    global database_url
    global make_payments
    global cookie_secret
    global aws

    path = filename if os.path.isabs(filename) else os.path.join(CONFIG_DIR, filename)
    with open(path) as json_file:
        data = json.load(json_file)
    superadmins = data["superadmins"]
    google = data["google"]
    port = data["port"]
    environment = data.get("environment", environment)
    db_name = data["db_name"]
    database_url = data.get("database_url") or None
    make_payments = data["make_payments"]
    aws = data["aws"]
    cookie_secret = data.get("cookie_secret") or _load_or_create_cookie_secret()