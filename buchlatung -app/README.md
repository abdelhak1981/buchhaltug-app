# Handwerk-Buchhaltung (Flask scaffold)

This is a minimal Flask scaffold for a small bookkeeping app for trades (Handwerk).

Files created:
- `app.py` — main Flask app (routes: login, logout, dashboard, ausgaben, berichte, kontakte, rechnungen)
- `templates/` — Jinja2 templates (base.html + pages)
- `static/img/` — placeholder directory for images
- `requirements.txt` — minimal Python dependency list

Notes
- The scaffold uses the existing `buchhaltung.db` SQLite file in the project root. Ensure it exists and is accessible.
- Login in this scaffold is intentionally minimal (any non-empty username is accepted) for quick demo. Replace with proper authentication and password hashing for production.

Quickstart (Windows PowerShell):

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:FLASK_APP = 'app.py'
python app.py
```

Open http://127.0.0.1:5000/ in your browser.

Next steps:
- Implement proper user authentication and password storage
- Add DB schema and migrations (e.g. Flask-Migrate or simple SQL scripts)
- Implement CRUD for expenses, invoices and contacts
