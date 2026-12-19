# Deploying on Ubuntu

These files run Crowdsourcr as a systemd service behind nginx with HTTPS at `https://www.crowdsourcr.econlabs.org`.
They assume the repository is cloned to `/home/markusmobius/crowdsourcr` and runs as user `markusmobius`; adjust
`crowdsourcr.service` otherwise.

1. Install Crowdsourcr into a virtual environment (`.venv`, which the service file expects):

   ```bash
   sudo apt update
   sudo apt install git python3 python3-venv python3-pip nginx certbot python3-certbot-nginx sqlite3 \
        "python$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')-venv"
   git clone https://github.com/markusmobius/Crowdsourcr.git ~/crowdsourcr
   cd ~/crowdsourcr
   python3 -m venv .venv
   .venv/bin/python -m pip --version            # must print a version
   .venv/bin/python -m pip install --upgrade pip
   .venv/bin/python -m pip install -r requirements.txt
   install -m 600 config/config_example.json config/config.json   # then edit it
   ```

   If `pip --version` reports `No module named pip`, the venv packages were missing when `.venv` was created:
   run `rm -rf .venv` and create it again. There is no need to activate the environment; everything uses
   `.venv/bin/python` directly (`source .venv/bin/activate` makes plain `python` use it in a shell).

2. Start the service:

   ```bash
   sudo cp deploy/crowdsourcr.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now crowdsourcr
   curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/admin/    # 200
   ```

   Logs: `sudo journalctl -u crowdsourcr -n 50 --no-pager`.

   The service uses `config/config.json`. To use another config file, add `--config=NAME.json` (a file in
   `config/`) or `--config=/absolute/path.json` to `ExecStart` in `/etc/systemd/system/crowdsourcr.service`,
   then run `sudo systemctl daemon-reload && sudo systemctl restart crowdsourcr`.

3. Add nginx with HTTPS for `www.crowdsourcr.econlabs.org`. The domain must point to this server
   (`dig +short www.crowdsourcr.econlabs.org` prints its IP) and ports 80 and 443 must be open
   (`sudo ufw allow 'Nginx Full'` if ufw is active).

   ```bash
   # get the certificate, answering Let's Encrypt through nginx's default site
   sudo mkdir -p /var/www/html
   sudo certbot certonly --webroot -w /var/www/html -d www.crowdsourcr.econlabs.org \
        --deploy-hook "systemctl reload nginx"

   # enable the Crowdsourcr site instead of the default site
   sudo cp deploy/nginx-crowdsourcr.conf /etc/nginx/sites-available/crowdsourcr
   sudo ln -s /etc/nginx/sites-available/crowdsourcr /etc/nginx/sites-enabled/
   sudo rm -f /etc/nginx/sites-enabled/default
   sudo nginx -t && sudo systemctl reload nginx

   # check
   curl -I https://www.crowdsourcr.econlabs.org/admin/     # 200
   curl -I http://www.crowdsourcr.econlabs.org/admin/      # 301 to https
   sudo certbot renew --dry-run                            # automatic renewal works
   ```

   Keep port 8080 closed to the outside (`sudo ufw deny 8080`). In the Google OAuth client, register
   `https://www.crowdsourcr.econlabs.org/admin/login/` (with the trailing slash) as a redirect URI.
   For another domain, replace `www.crowdsourcr.econlabs.org` in `nginx-crowdsourcr.conf` and in these commands.

Updating: `git pull && .venv/bin/python -m pip install -r requirements.txt && sudo systemctl restart crowdsourcr`.
Changes to `config/config.json`, such as switching `db_name` to another survey, also need a restart.
