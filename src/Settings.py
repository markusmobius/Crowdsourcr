import os
import logging

DEBUG = False # sets tornado debug mode. don't use when using command line arguments
DIRNAME = os.path.dirname(os.path.abspath(__file__))
ROOT_PATH = os.path.join(DIRNAME, '..')
STATIC_PATH = os.path.join(DIRNAME, '..', 'static')
DOC_PATH = os.path.join(DIRNAME, '..', 'doc')
TEMPLATE_PATH = os.path.join(DIRNAME, '..', 'template')
TMP_PATH = os.path.join(DIRNAME, '..', 'tmp')
LOG_PATH = os.path.join(DIRNAME, '..', 'log')
PIDFILE_PATH = os.path.join(DIRNAME, '..', 'pid')
CONFIG_PATH = os.path.join(DIRNAME, '..', 'config')
DATA_PATH = os.path.join(DIRNAME, '..', 'data')

os.makedirs(TMP_PATH, exist_ok=True)

#log linked to the standard error stream
logging.basicConfig(level=logging.DEBUG,
                    format='%(asctime)s - %(levelname)-8s - %(message)s',
                    datefmt='%d/%m/%Y %Hh%Mm%Ss')
# The cookie secret is loaded from the config file or config/cookie_secret (see config/app_config.py).