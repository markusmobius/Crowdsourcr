.. _installation:

Installation
============

Crowdsourcr is a Python_ program that uses the Tornado_ library and
stores its data with SQLAlchemy_ in a SQLite_ database file, so no
database server is needed.  Optionally, it may use nginx_ for load
balancing across multiple processes and for serving static content.

.. _Python: https://www.python.org/
.. _Tornado: https://www.tornadoweb.org/
.. _SQLAlchemy: https://www.sqlalchemy.org/
.. _SQLite: https://www.sqlite.org/
.. _nginx: http://nginx.org/

For both Linux and Windows you need at least Python 3.10 and ``pip``. If you have several Python versions installed you might have to select the correct one by using the command ``python3`` or ``python3.12`` instead of ``python``. 
You can easily check your Python version by typing ``python --version``.

Install the required Python libraries from the root directory of the project (assuming that your Python 3 installation is invoked with ``python`` command):
::

 python -m pip install -r requirements.txt

To run the automated tests, additionally install ``pytest`` and run
::

 cd src
 python -m pytest tests

If you want to modify the documentation you also need to install the boostrap theme for sphinx:

::

  pip install pydata-sphinx-theme

Modify the rst files under ``doc_sphinx/usage`` and then compile the new documentation by running the ``create_documentation`` file in root directory.


Linux
-----

For this section, we will assume an Ubuntu installation.  The ``deploy``
directory contains a ready-made systemd service and nginx site with step by
step instructions in ``deploy/README.md``; the rest of this section describes
the older daemon-based setup.

To set up Crowdsourcr, copy ``config/config_example.json``
to ``config/MY_CONFIG_FILENAME.json`` (choose ``config.json`` if you do not want to specify the config filename during startup) and modify the settings.  Crowdsourcr
uses Google OAuth2 for authentication, so you need to get Google
OAuth2 keys from their `developer console
<https://console.developers.google.com/>`_ using your Google account.  The configuration file
(or `Google configuration`_ below) has more details about this.  Put
your Google account into the list of superadmins in your config file so that you can
administrate the administrators for Crowdsourcr.

You also need to obtain an access key and secret from the AWS console in order to use the Amazon Turk integration. Modify the appropriate settings in your config JSON.

At this point, it should be possible to start Crowdsourcr by entering
the `src` directory and running
::

 python app.py

and then going to ``http://YOUR.DOMAIN:YOUR_PORT/admin``. If you cannot access the website you need to open port 80 on the Ubuntu firewall.

Note, that Crowdsourcr will by default only run in the MTurk sandbox mode. If you want to post jobs to MTurk use instead:
::

 python app.py --environment=production

On Linux, we support starting Crowdsourcr as a daemon.  For this to
work, copy ``config/daemons_config.py.example`` to
``config/daemons_config.py`` and add an entry to the daemons list
describing on which port(s) you want Crowdsourcr to run (or just use
the ``default`` configuration already provided).  Make sure that the
Python package ``python-daemon`` (``pip install python-daemon``) is installed, as this is a requirement for
daemonization. Crowdsourcr can be started with ``./daemons start
CONFIGNAME`` or stopped with ``./daemons stop CONFIGNAME``.  You can
get help for these commands with ``./daemons help``.

While this is already sufficient for using Crowdsourcr, we recommend
using nginx_ for serving static content and load balancing across
multiple Python processes.  We already have a daemon configuration
called ``a`` which assumes nginx is set up as a load-balancing proxy.
To be able to use it, first ``sudo apt-get install nginx``.  Then
create a new file called ``/etc/nginx/sites-available/Crowdsourcr-a``
with the following content:
::

 upstream Crowdsourcr_a {
          server 127.0.0.1:8101;
          server 127.0.0.1:8102;
 }
 
 server {
        charset utf-8;
 
        include mime.types;
        listen 80;
        server_name www.crowdsourcr.org; # REPLACE THIS APPROPRIATELY
 
        client_max_body_size 30m;
 
        location ^~ /static/ {
                 expires max;
                 add_header Cache-Control public;
                 root /path/to/crowdsourcr; # REPLACE THIS APPROPRIATELY
        }
 
        location ~ /.* {
                 proxy_pass_header Server;
                 proxy_set_header Host $http_host;
                 proxy_connect_timeout 3600;
                 proxy_send_timeout 3600;
                 proxy_read_timeout 3600;
                 send_timeout 3600;
                 proxy_buffering off;
                 proxy_redirect off;
                 proxy_set_header X-Real-IP $remote_addr;
                 proxy_set_header X-Scheme $scheme;
                 proxy_set_header X-Forwarded-Proto $scheme;
                 proxy_pass http://Crowdsourcr_a;
        }
 }

Next, run the following command to enable this configuration for
nginx:
::

  sudo ln -s /etc/nginx/sites-available/Crowdsourcr-a /etc/nginx/sites-enabled/Crowdsourcr-a

and reload nginx:
::

  sudo service nginx reload

From the Crowdsourcr directory, you can start up the ``a``
configuration with
::

  ./daemons start a

This completes the Linux installation.

Windows
-------

To set up Crowdsourcr, copy ``config/config_example.json``
to ``config/MY_CONFIG_FILENAME.json`` (choose ``config.json`` if you do not want to specify the config filename during startup) and modify the settings.  Crowdsourcr
uses Google OAuth2 for authentication, so you need to get Google
OAuth2 keys from their `developer console
<https://console.developers.google.com/>`_.  The configuration file
(or `Google configuration`_ below) has more details about this.  Put
your Google account into the list of superadmins so that you can
administrate the administrators for Crowdsourcr.

Specify the port and the database name under which Crowdsourcr should run. You can run several surveys in parallel on the same machine by specifying distinct port/database names.

You also need to obtain an access key and secret from the AWS console in order to use the Amazon Turk integration. Modify the appropriate settings in your JSON file.

At this point, it should be possible to start Crowdsourcr by entering
the `src` directory and running
::

 python app.py

and then going to ``http://YOUR.DOMAIN:YOUR_PORT/admin``.

Note, that Crowdsourcr will by default only run in the MTurk sandbox mode. If you want to post jobs to MTurk use instead:
::

 python app.py --environment=production

For optimal speed, you can use nginx as a proxy for load balancing
and for serving static content.

Download a zip package of nginx_ for Windows and unzip it into a
directory such as ``C:/nginx`` (we will assume this is where you
placed it for the rest of the guide).  Then, open
``C:/nginx/conf/nginx.conf`` and replace the server directive with the
following (modifying the marked things appropriately):
::

 upstream Crowdsourcr_a {
          server 127.0.0.1:8101;
          server 127.0.0.1:8102;
 }
 
 server {
        charset utf-8;
 
        include mime.types;
        listen 80;
        server_name www.crowdsourcr.org; # REPLACE THIS APPROPRIATELY
 
        client_max_body_size 30m;
 
        location ^~ /static/ {
                 expires max;
                 add_header Cache-Control public;
                 root C:/path/to/crowdsourcr; # REPLACE THIS APPROPRIATELY
        }
 
        location ~ /.* {
                 proxy_pass_header Server;
                 proxy_set_header Host $http_host;
                 proxy_connect_timeout 3600;
                 proxy_send_timeout 3600;
                 proxy_read_timeout 3600;
                 send_timeout 3600;
                 proxy_buffering off;
                 proxy_redirect off;
                 proxy_set_header X-Real-IP $remote_addr;
                 proxy_set_header X-Scheme $scheme;
                 proxy_set_header X-Forwarded-Proto $scheme;
                 proxy_pass http://Crowdsourcr_a;
        }
 }

To start nginx, run ``start nginx`` from the nginx directory (and see
http://nginx.org/en/docs/windows.html for more information about
reloading or stopping nginx)

Then, with nginx set up like this, running ``start_a.bat`` from the
Crowdsourcr package will start up two processes in two windows.

This completes the Windows installation.

Database
--------

By default the data of a survey is stored in the SQLite file
``data/DB_NAME.sqlite3``, where ``DB_NAME`` is the ``db_name`` from the
config file (or ``--db_name``).  The file and its tables are created on
first start.  Several Crowdsourcr processes may share one file, for
example the two processes of the nginx setup above; use a distinct
``db_name`` for each survey that runs at the same time.

To back up a running installation use SQLite's online backup, for example
``sqlite3 data/DB_NAME.sqlite3 ".backup backup.sqlite3"``, rather than
copying the file.

To use another database supported by SQLAlchemy, such as PostgreSQL, set
``"database_url"`` in the config file (or ``--database_url``), for example
``postgresql+psycopg://user:password@localhost/crowdsourcr``, and install
the matching driver (``pip install psycopg``).

Converting surveys from the MongoDB version
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Crowdsourcr stored its data in MongoDB until 2026.  Surveys from that
version can be converted while the old MongoDB server is running.  First
make a complete backup with ``mongodump --gzip --archive=FILE``.  Then run,
from the ``src`` directory:
::

  pip install "pymongo<4.18"
  python import_mongo.py --mongo-url mongodb://127.0.0.1:27017

PyMongo 4.18 and newer cannot connect to MongoDB 4.2 or older, hence the
version limit.

Recreating the survey XML
~~~~~~~~~~~~~~~~~~~~~~~~~

The uploaded XML file is not stored, but it can be rebuilt from a survey's
database, for example to run an old survey again:
::

  python export_xml.py ../data/DB_NAME.sqlite3 --out-dir EXPORT_DIR

The file contains the modules, questions, tasks, HITs, sets and documents
of the survey.  Iterators appear expanded, and conditions in a normalized
but equivalent form.  The script reads every file back the way the upload
page does and reports any difference from the database.  It also checks the
file as described below.

Checking a survey XML file
~~~~~~~~~~~~~~~~~~~~~~~~~~

Before uploading a survey you can check it from the ``src`` directory:
::

  python check_xml.py SURVEY.xml

The script runs the upload on a throwaway database and reports every error
that would make it fail.  It also warns about problems that only show up
while workers take the survey, such as tasks with unknown modules or
conditions on unknown questions or sets, and lists problems the upload
tolerates, such as duplicate definitions.  A failed upload does not change
the current survey.

Every MongoDB database that contains a survey becomes
``data/DB_NAME.sqlite3`` (name databases on the command line to convert
only those).  Start Crowdsourcr with ``--db_name=DB_NAME`` to open a
converted survey, for example to download its data or bonus information;
use ``--make_payments=False`` for old surveys.  Fields that older versions
did not store are filled with the defaults Crowdsourcr uses, and the script
reports every such change.

Security notes
--------------

- Session cookies are signed with a secret. Crowdsourcr generates a random
  secret on first start and stores it in ``config/cookie_secret`` (all
  processes of one installation share it). Alternatively, set a long random
  ``"cookie_secret"`` in your config JSON. Never commit either to version control.
  Deleting the file logs out all admins and workers.
- All admin pages and data downloads require a Google login of a registered admin;
  only superadmins can add or remove admins.
- In production, run Crowdsourcr behind an HTTPS proxy (such as nginx) that sets the
  ``X-Scheme`` or ``X-Forwarded-Proto`` header, so that cookies are marked ``Secure``
  and the HIT link and OAuth redirect use ``https``. Use the ``https`` redirect URI
  in the Google configuration below in that case.

.. _google configuration:

Google configuration
--------------------

This was briefly described in each of these sections, but it may be
useful if the details are elaborated upon here.  Crowdsourcr uses
OAuth2 for authentication.  This means that you need to have a Google
account to administer your Crowdsourcr installation and that you need
an OAuth client ID from Google.

First go to https://console.developers.google.com and create a new project.  It
does not matter what it is called.  Once this is created, go to
"Credentials."  There should be a button which says
"Create Credentials". Click it, then select "OAuth Client ID". You will
be prompted to first set up your OAuth consent screen. Enter the minimal
amount of information that will let you pass to the next screen. On
the next screen select "Web application", choose a name and click
"Create".  Enter information similar to that in the following image,
replacing the domain appropriately. If you want to do local testing add ``http://localhost:8080`` as Authorized Domain (if you are running on port 8080) and ``http://localhost:8080/admin/login/``
as Authorized Redirect URI.  Note carefully the trailing slash in the "Authorized Redirect URI" and the ``http`` rather than ``https``. Authentication will not work if either of these
are missing.

.. figure:: ../doc_img/crowdsourcer_google_oauth.png
   :alt: Example configuration for an OAuth client id for Crowdsourcr.
   :align: center

After creating the client ID, copy the "Client ID" and "Client secret"
under "Client ID for web application" (and *not* the "Compute Engine
and App Engine") into your config JSON.  This should complete
the configuration for Google OAuth2 authentication.