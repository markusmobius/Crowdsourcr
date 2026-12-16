import os
import sys

SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(SRC_DIR, '..', 'config')
for path in (SRC_DIR, CONFIG_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import app_config

app_config.superadmins = ['super@example.com']
app_config.google = {'client_id' : 'id', 'client_secret' : 'secret'}
app_config.aws = {'access_key' : 'key', 'access_secret' : 'secret'}
app_config.environment = 'development'
app_config.make_payments = False
app_config.cookie_secret = 'test-cookie-secret'
