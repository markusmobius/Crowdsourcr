Crowdsourcr is a Python 3 tool to create surveys programmatically and run them in a browser. Amazon Turk integration is inbuilt.

- Surveys are defined in XML format.
- A survey consists of modules and modules consist of questions.
- There is a wide variety of text, numerical and categorial (including nested categorical) questions (all defined through XML).
- A task is some content (such as an image or a piece of text) paired with a sequence of modules/questions.
- A Crowdsourcr HIT (or cHIT) consists of a set of tasks 
- Two cHITs can contain the same tasks. This allows for programmatic definition of double or triple data entry.
- If a task is completed by more than one worker a bonus can be paid depending on agreement and if the question is defined as a bonus question in the XML.
- Conditional flow within the survey is available: this allows for screening questions (where cHITs are retired if a worker scores below a threshold) and conditional flow within a module.

## Getting started

Crowdsourcr needs Python 3.10+. Data is stored with SQLAlchemy in a SQLite file under `data/` (no database server needed). The frontend uses Bootstrap 5 and plain JavaScript (no jQuery).

```
python3 -m venv .venv                              # on Ubuntu first: sudo apt install python3-venv
.venv/bin/python -m pip install -r requirements.txt     # Windows: .venv\Scripts\python -m pip ...
cp config/config_example.json config/config.json   # add Google OAuth, AWS keys and superadmins
cd src
../.venv/bin/python app.py                         # add --environment=production for live MTurk
```

To use another config file, start with `--config=NAME.json` (a file in `config/`) or `--config=/absolute/path.json`; options such as `--port`, `--db_name` and `--environment` override the file.

Then open `http://localhost:8080/admin/`. For a production setup on Ubuntu (systemd service behind nginx with HTTPS) see [deploy/README.md](deploy/README.md). The full documentation (installation, running, admin panel and the XML survey format) is served by the app at `/doc/` and its source is in `doc_sphinx/`; rebuild `doc/` with `create_documentation.bat`.

Surveys from the older MongoDB-based version can be converted with `src/import_mongo.py` (see "Converting surveys from the MongoDB version" in the installation docs), and `src/export_xml.py` recreates the XML file of a stored survey. `src/check_xml.py` checks a survey XML file before uploading it.

To run the tests: `.venv/bin/python -m pip install pytest`, then `cd src` and `../.venv/bin/python -m pytest tests`.

## History

Crowdsourcr was originally developed by Kyle Miller and Sam Grondahl at MSR New England in 2014. Bonus questions were added by Markus Mobius and Tobias Schmidt in 2017. In 2019, Ling Dong and Markus Mobius ported the code to Python 3 and updated the MTurk integration to use boto3. Anna Croley wrote much of the documentation. In 2026 the code was updated to current Python and Tornado versions, MongoDB was replaced by SQLAlchemy with SQLite, the frontend moved to Bootstrap 5 without jQuery, and authentication and XSRF protection were hardened.
