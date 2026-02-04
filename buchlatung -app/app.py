from flask import Flask, render_template, request, jsonify, session, redirect, url_for, send_file
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from datetime import datetime
from functools import wraps
import sqlite3, hashlib, os, io, json, re
from difflib import SequenceMatcher

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-secret-change-me")

DB      = "buchhaltung.db"
SALT    = "handwerk_salt"

# KI-Kategorien Keywords
KATEGORIE_KEYWORDS = {
    "Material": ["material", "baustoffe", "holz", "stahl", "kunststoff", "farbe", "lack"],
    "Werkzeuge": ["werkzeug", "bohrer", "säge", "hammer", "schraube", "nagel"],
    "Miete": ["miete", "raum", "büro", "garage", "lager"],
    "Transport": ["benzin", "diesel", "auto", "lieferwagen", "versand", "logistik"],
    "Löhne": ["lohn", "gehalt", "mitarbeiter", "personal", "arbeit"],
    "Versicherung": ["versicherung", "versichert", "schutz"],
    "Nebenkosten": ["strom", "wasser", "gas", "heizung", "internet", "telefon"],
    "Marketing": ["werbung", "anzeige", "marketing", "social", "website"],
}

# ---------- DB helpers ----------
def get_conn():
    conn = sqlite3.connect(DB, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def hash_pw(pw):
    return hashlib.sha256((SALT + pw).encode()).hexdigest()


# ---------- AUTH / ROLE HELPERS ----------
def get_user_by_username(username):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    conn.close()
    return row


def role_required(allowed_roles):
    """Decorator to require a user role (or list of roles)."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if "user" not in session:
                return jsonify({"error": "Nicht angemeldet"}), 403
            user = get_user_by_username(session["user"])
            if not user:
                return jsonify({"error": "User nicht gefunden"}), 403
            if user["role"] not in (allowed_roles if isinstance(allowed_roles, (list, tuple)) else [allowed_roles]):
                return jsonify({"error": "Keine Berechtigung"}), 403
            return f(*args, **kwargs)
        return wrapped
    return decorator

# ---------- KI HELPER FUNCTIONS ----------

def generate_rechnung_id():
    """Generiert automatisch eine Rechnungs-ID (Format: RG-JJJJ-00001)"""
    conn = get_conn()
    jahr = datetime.now().year
    laufnr = conn.execute("SELECT COUNT(*) as cnt FROM rechnungen WHERE datum LIKE ?", (f"{jahr}%",)).fetchone()["cnt"]
    conn.close()
    return f"RG-{jahr}-{str(laufnr + 1).zfill(5)}"

def categorize_ausgabe(beschreibung):
    """KI-Kategorisierung basierend auf Keywords"""
    if not beschreibung:
        return "Sonstiges"
    
    text_lower = beschreibung.lower()
    scores = {}
    
    for kategorie, keywords in KATEGORIE_KEYWORDS.items():
        for keyword in keywords:
            if keyword in text_lower:
                scores[kategorie] = scores.get(kategorie, 0) + 1
    
    return max(scores, key=scores.get) if scores else "Sonstiges"

def find_similar_kategorien(query):
    """Findet ähnliche Kategorien basierend auf Input"""
    conn = get_conn()
    alle_kat = conn.execute("SELECT DISTINCT kategorie FROM ausgaben").fetchall()
    conn.close()
    
    matches = []
    for kat in alle_kat:
        similarity = SequenceMatcher(None, query.lower(), kat["kategorie"].lower()).ratio()
        if similarity > 0.6:
            matches.append((kat["kategorie"], similarity))
    
    return sorted(matches, key=lambda x: x[1], reverse=True)[:5]

def suggest_kategorie(beschreibung):
    """Suggeriert Kategorien mit Ranking"""
    auto_kat = categorize_ausgabe(beschreibung)
    similar = find_similar_kategorien(auto_kat)
    
    suggestions = [auto_kat]
    for kat, score in similar:
        if kat != auto_kat:
            suggestions.append(kat)
    
    return suggestions[:3]

def detect_duplicate_ausgabe(betrag, datum):
    """Warnt vor möglichen Duplikaten"""
    conn = get_conn()
    # Sucht ähnliche Einträge (gleicher Betrag, ähnliches Datum)
    duplikate = conn.execute(
        "SELECT * FROM ausgaben WHERE betrag=? AND ABS(julianday(datum) - julianday(?)) < 2",
        (betrag, datum)
    ).fetchall()
    conn.close()
    return len(duplikate) > 0

def get_frequently_used_kategorien():
    """Gibt häufig verwendete Kategorien zurück"""
    conn = get_conn()
    kategorien = conn.execute(
        "SELECT kategorie, COUNT(*) as cnt FROM ausgaben GROUP BY kategorie ORDER BY cnt DESC LIMIT 10"
    ).fetchall()
    conn.close()
    return [dict(k) for k in kategorien]

def get_kunde_autocomplete(prefix):
    """Gibt Kunden-Vorschläge basierend auf Prefix"""
    conn = get_conn()
    kunden = conn.execute(
        "SELECT DISTINCT kunde FROM rechnungen WHERE kunde LIKE ? LIMIT 10",
        (f"{prefix}%",)
    ).fetchall()
    conn.close()
    return [k["kunde"] for k in kunden]

# ---------- ROUTES --------------

@app.route("/")
def index():
    if "user" not in session:
        return redirect(url_for("login"))
    return redirect(url_for("dashboard"))

@app.route("/login")
def login():
    return render_template("login.html")

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json()
    user, pw = data["username"], data["password"]
    conn = get_conn()
    cur = conn.execute("SELECT 1 FROM users WHERE username=? AND password=?", (user, hash_pw(pw)))
    ok = cur.fetchone()
    conn.close()
    if ok:
        session["user"] = user
        return jsonify({"success": True})
    return jsonify({"success": False}), 401
# ---------- DATABASE INITIALIZATION ----------
def init_db():
    """Erstellt alle benötigten Tabellen falls sie nicht existieren"""
    conn = get_conn()
    
    # Users Tabelle
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'employee'
        )
    ''')
    
    # Ausgaben Tabelle
    conn.execute('''
        CREATE TABLE IF NOT EXISTS ausgaben (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kategorie TEXT NOT NULL,
            betrag REAL NOT NULL,
            datum DATE NOT NULL,
            beschreibung TEXT,
            status TEXT DEFAULT 'approved',
            approver_id INTEGER,
            approved_at DATETIME,
            approval_comment TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Rechnungen Tabelle
    conn.execute('''
        CREATE TABLE IF NOT EXISTS rechnungen (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nummer TEXT UNIQUE NOT NULL,
            kunde TEXT NOT NULL,
            betrag REAL NOT NULL,
            datum DATE NOT NULL,
            status TEXT DEFAULT 'offen',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Arbeitszeiten Tabelle (die fehlende Tabelle!)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS arbeitszeiten (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mitarbeiter TEXT NOT NULL,
            datum DATE NOT NULL,
            stunden REAL NOT NULL,
            stundensatz REAL DEFAULT 15.0,
            beschreibung TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Lohnabrechnung Tabelle
    conn.execute('''
        CREATE TABLE IF NOT EXISTS lohnabrechnung (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mitarbeiter TEXT NOT NULL,
            monat TEXT NOT NULL,
            stunden_gesamt REAL DEFAULT 0,
            stundensatz REAL DEFAULT 15.0,
            bruttolohn REAL DEFAULT 0,
            steuern REAL DEFAULT 0,
            versicherung REAL DEFAULT 0,
            nettolohn REAL DEFAULT 0,
            status TEXT DEFAULT 'entwurf',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Kontakte Tabelle
    conn.execute('''
        CREATE TABLE IF NOT EXISTS kontakte (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT,
            telefon TEXT,
            adresse TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Standard-Admin-User erstellen
    admin_exists = conn.execute("SELECT 1 FROM users WHERE username='admin'").fetchone()
    if not admin_exists:
        conn.execute(
            "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
            ('admin', hash_pw('admin'), 'admin')
        )
    
    conn.commit()
    conn.close()

# Datenbank beim Start initialisieren
init_db()


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login"))

@app.route("/dashboard")
def dashboard():
    if "user" not in session:
        return redirect(url_for("login"))
    return render_template("dashboard.html")

# weitere Seiten analog
@app.route("/ausgaben")
def ausgaben():
    if "user" not in session: return redirect(url_for("login"))
    return render_template("ausgaben.html")

@app.route("/berichte")
def berichte():
    if "user" not in session: return redirect(url_for("login"))
    return render_template("berichte.html")

@app.route("/kontakte")
def kontakte():
    if "user" not in session: return redirect(url_for("login"))
    return render_template("kontakte.html")

@app.route("/rechnungen")
def rechnungen():
    if "user" not in session: return redirect(url_for("login"))
    return render_template("rechnungen.html")

@app.route("/lohnbuchhaltung")
def lohnbuchhaltung():
    if "user" not in session: return redirect(url_for("login"))
    return render_template("lohnbuchhaltung.html")

# ---------- API: AUSGABEN ----------
@app.route("/api/ausgaben", methods=["GET", "POST", "DELETE"])
def api_ausgaben_ext():
    if "user" not in session: return jsonify({"error": "Nicht angemeldet"}), 403
    conn = get_conn()
    
    if request.method == "GET":
        rows = conn.execute("SELECT * FROM ausgaben ORDER BY datum DESC LIMIT 500").fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])
    
    elif request.method == "POST":
        data = request.get_json()
        # Wenn ein normaler Mitarbeiter anlegt, kommt die Ausgabe in 'pending'
        user = get_user_by_username(session.get("user"))
        status = "approved"
        if user and user["role"] == "employee":
            status = "pending"

        conn.execute(
            "INSERT INTO ausgaben(kategorie, betrag, datum, beschreibung, status) VALUES (?,?,?,?,?)",
            (
                data.get("kategorie"),
                data.get("betrag"),
                data.get("datum"),
                data.get("beschreibung"),
                data.get("status", status),
            ),
        )
        conn.commit()
        conn.close()
        return jsonify({"success": True, "msg": "Ausgabe gespeichert", "status": status})
    
    elif request.method == "DELETE":
        aid = request.args.get("id")
        conn.execute("DELETE FROM ausgaben WHERE id=?", (aid,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})


# ---- Approval workflow endpoints ----
@app.route("/api/ausgaben/<int:aid>/submit", methods=["POST"])
def api_ausgabe_submit(aid):
    if "user" not in session:
        return jsonify({"error": "Nicht angemeldet"}), 403
    conn = get_conn()
    # set status to pending and clear approval fields
    conn.execute(
        "UPDATE ausgaben SET status=?, approver_id=NULL, approved_at=NULL, approval_comment=NULL WHERE id=?",
        ("pending", aid),
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True, "msg": "Ausgabe zur Genehmigung eingereicht"})


@app.route("/api/ausgaben/<int:aid>/approve", methods=["POST"])
@role_required(["admin", "manager"])
def api_ausgabe_approve(aid):
    data = request.get_json() or {}
    comment = data.get("comment")
    approver = get_user_by_username(session.get("user"))
    approver_id = approver["id"] if approver else None
    conn = get_conn()
    conn.execute(
        "UPDATE ausgaben SET status=?, approver_id=?, approved_at=?, approval_comment=? WHERE id=?",
        ("approved", approver_id, datetime.now().isoformat(), comment, aid),
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True, "msg": "Ausgabe genehmigt"})


@app.route("/api/ausgaben/<int:aid>/reject", methods=["POST"])
@role_required(["admin", "manager"])
def api_ausgabe_reject(aid):
    data = request.get_json() or {}
    comment = data.get("comment")
    approver = get_user_by_username(session.get("user"))
    approver_id = approver["id"] if approver else None
    conn = get_conn()
    conn.execute(
        "UPDATE ausgaben SET status=?, approver_id=?, approved_at=?, approval_comment=? WHERE id=?",
        ("rejected", approver_id, datetime.now().isoformat(), comment, aid),
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True, "msg": "Ausgabe abgelehnt"})

# ---------- API: RECHNUNGEN ----------
@app.route("/api/rechnungen", methods=["GET", "POST", "DELETE"])
def api_rechnungen():
    if "user" not in session: return jsonify({}), 403
    conn = get_conn()
    
    if request.method == "GET":
        rows = conn.execute("SELECT * FROM rechnungen ORDER BY datum DESC LIMIT 500").fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])
    
    elif request.method == "POST":
        data = request.get_json()
        conn.execute("INSERT INTO rechnungen(nummer, kunde, betrag, datum, status) VALUES (?,?,?,?,?)",
                     (data.get("nummer"), data.get("kunde"), data.get("betrag"), data.get("datum"), data.get("status", "offen")))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "msg": "Rechnung gespeichert"})
    
    elif request.method == "DELETE":
        rid = request.args.get("id")
        conn.execute("DELETE FROM rechnungen WHERE id=?", (rid,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})

# ---------- API: ARBEITSZEITEN (Time Tracking) ----------
@app.route("/api/arbeitszeiten", methods=["GET", "POST", "DELETE"])
def api_arbeitszeiten():
    if "user" not in session: 
        return jsonify({"error": "Nicht angemeldet"}), 403
    
    conn = get_conn()
    
    try:
        if request.method == "GET":
            # Prüfen ob Tabelle existiert
            table_exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='arbeitszeiten'"
            ).fetchone()
            
            if not table_exists:
                return jsonify({"error": "Tabelle arbeitszeiten existiert nicht. Bitte App neustarten."}), 500
            
            rows = conn.execute("SELECT * FROM arbeitszeiten ORDER BY datum DESC LIMIT 500").fetchall()
            return jsonify([dict(r) for r in rows])
        
        elif request.method == "POST":
            data = request.get_json()
            if not data:
                return jsonify({"error": "Keine Daten erhalten"}), 400
                
            conn.execute(
                "INSERT INTO arbeitszeiten(mitarbeiter, datum, stunden, stundensatz, beschreibung) VALUES (?,?,?,?,?)",
                (
                    data.get("mitarbeiter"), 
                    data.get("datum"), 
                    data.get("stunden"), 
                    data.get("stundensatz", 15.0), 
                    data.get("beschreibung")
                )
            )
            conn.commit()
            return jsonify({"success": True, "msg": "Arbeitszeit erfasst"})
        
        elif request.method == "DELETE":
            aid = request.args.get("id")
            if not aid:
                return jsonify({"error": "Keine ID angegeben"}), 400
                
            conn.execute("DELETE FROM arbeitszeiten WHERE id=?", (aid,))
            conn.commit()
            return jsonify({"success": True})
            
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            # Tabelle automatisch erstellen
            conn.execute('''
                CREATE TABLE IF NOT EXISTS arbeitszeiten (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mitarbeiter TEXT NOT NULL,
                    datum DATE NOT NULL,
                    stunden REAL NOT NULL,
                    stundensatz REAL DEFAULT 15.0,
                    beschreibung TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.commit()
            return jsonify({"success": False, "error": "Tabelle wurde automatisch erstellt. Bitte erneut versuchen."}), 500
        else:
            return jsonify({"error": f"Datenbankfehler: {str(e)}"}), 500
    except Exception as e:
        return jsonify({"error": f"Unerwarteter Fehler: {str(e)}"}), 500
    finally:
        conn.close()

# ---------- API: LOHNABRECHNUNG (Payroll) ----------
@app.route("/api/lohnabrechnung", methods=["GET", "POST", "DELETE"])
def api_lohnabrechnung():
    if "user" not in session: return jsonify({"error": "Nicht angemeldet"}), 403
    conn = get_conn()
    
    if request.method == "GET":
        rows = conn.execute("SELECT * FROM lohnabrechnung ORDER BY monat DESC LIMIT 500").fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])
    
    elif request.method == "POST":
        data = request.get_json()
        conn.execute(
            "INSERT INTO lohnabrechnung(mitarbeiter, monat, stunden_gesamt, stundensatz, bruttolohn, steuern, versicherung, nettolohn, status) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                data.get("mitarbeiter"),
                data.get("monat"),
                data.get("stunden_gesamt", 0),
                data.get("stundensatz", 15.0),
                data.get("bruttolohn", 0),
                data.get("steuern", 0),
                data.get("versicherung", 0),
                data.get("nettolohn", 0),
                data.get("status", "entwurf")
            )
        )
        conn.commit()
        conn.close()
        return jsonify({"success": True, "msg": "Lohnabrechnung erstellt"})
    
    elif request.method == "DELETE":
        lid = request.args.get("id")
        conn.execute("DELETE FROM lohnabrechnung WHERE id=?", (lid,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})

# ---------- API: Payroll Calculation ----------
@app.route("/api/lohnbuchhaltung/calculate", methods=["POST"])
def api_calculate_payroll():
    if "user" not in session: return jsonify({"error": "Nicht angemeldet"}), 403
    data = request.get_json() or {}
    mitarbeiter = data.get("mitarbeiter")
    monat = data.get("monat")  # Format: YYYY-MM
    
    if not mitarbeiter or not monat:
        return jsonify({"error": "Mitarbeiter und Monat erforderlich"}), 400
    
    conn = get_conn()
    
    # Sammle alle Arbeitszeiten für diesen Monat und Mitarbeiter
    arbeitszeiten = conn.execute(
        "SELECT SUM(stunden) as total_hours, AVG(stundensatz) as avg_rate FROM arbeitszeiten WHERE mitarbeiter=? AND datum LIKE ?",
        (mitarbeiter, f"{monat}%")
    ).fetchone()
    
    total_hours = arbeitszeiten["total_hours"] or 0
    avg_rate = arbeitszeiten["avg_rate"] or 15.0
    bruttolohn = total_hours * avg_rate
    
    # Vereinfachte Steuern und Versicherung (ca. 21% Steuern, 9% Versicherung)
    steuern = bruttolohn * 0.21
    versicherung = bruttolohn * 0.09
    nettolohn = bruttolohn - steuern - versicherung
    
    # Füge oder aktualisiere die Lohnabrechnung
    existing = conn.execute(
        "SELECT id FROM lohnabrechnung WHERE mitarbeiter=? AND monat=?",
        (mitarbeiter, monat)
    ).fetchone()
    
    if existing:
        conn.execute(
            "UPDATE lohnabrechnung SET stunden_gesamt=?, stundensatz=?, bruttolohn=?, steuern=?, versicherung=?, nettolohn=? WHERE id=?",
            (total_hours, avg_rate, bruttolohn, steuern, versicherung, nettolohn, existing["id"])
        )
    else:
        conn.execute(
            "INSERT INTO lohnabrechnung(mitarbeiter, monat, stunden_gesamt, stundensatz, bruttolohn, steuern, versicherung, nettolohn) VALUES (?,?,?,?,?,?,?,?)",
            (mitarbeiter, monat, total_hours, avg_rate, bruttolohn, steuern, versicherung, nettolohn)
        )
    
    conn.commit()
    conn.close()
    
    return jsonify({
        "success": True,
        "msg": "Lohnabrechnung berechnet",
        "result": {
            "mitarbeiter": mitarbeiter,
            "monat": monat,
            "stunden_gesamt": total_hours,
            "bruttolohn": float(bruttolohn),
            "steuern": float(steuern),
            "versicherung": float(versicherung),
            "nettolohn": float(nettolohn)
        }
    })

@app.route("/api/kontakte", methods=["GET", "POST", "DELETE"])
def api_kontakte_ext():
    if "user" not in session: return jsonify({}), 403
    conn = get_conn()
    
    if request.method == "GET":
        rows = conn.execute("SELECT * FROM kontakte ORDER BY name ASC").fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])
    
    elif request.method == "POST":
        data = request.get_json()
        conn.execute("INSERT INTO kontakte(name, email, telefon, adresse) VALUES (?,?,?,?)",
                     (data.get("name"), data.get("email"), data.get("telefon"), data.get("adresse")))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "msg": "Kontakt gespeichert"})
    
    elif request.method == "DELETE":
        kid = request.args.get("id")
        conn.execute("DELETE FROM kontakte WHERE id=?", (kid,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})

# ---------- PDF EXPORT ----------
@app.route("/api/rechnung-pdf/<int:rid>")
def rechnung_pdf(rid):
    if "user" not in session: return redirect(url_for("login"))
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        
        conn = get_conn()
        r = conn.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()
        conn.close()
        
        if not r:
            return "Rechnung nicht gefunden", 404
        
        pdf_buffer = io.BytesIO()
        doc = SimpleDocTemplate(pdf_buffer, pagesize=A4)
        styles = getSampleStyleSheet()
        story = []
        
        # Titel
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=24,
            textColor=colors.HexColor("#1F2937"),
            spaceAfter=30,
            alignment=1
        )
        story.append(Paragraph("RECHNUNG", title_style))
        story.append(Spacer(1, 0.2 * inch))
        
        # Rechnung Details
        data = [
            ["Rechnungsnummer:", str(r["nummer"])],
            ["Kunde:", str(r["kunde"])],
            ["Datum:", str(r["datum"])],
            ["Betrag:", f"{r['betrag']:.2f} €"],
            ["Status:", str(r["status"]).upper()],
        ]
        t = Table(data, colWidths=[2 * inch, 3 * inch])
        t.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 0), (-1, -1), 11),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor("#E5E7EB")),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))
        story.append(t)
        story.append(Spacer(1, 0.5 * inch))
        story.append(Paragraph(f"<b>Gesamtbetrag:</b> {r['betrag']:.2f} €", styles['Normal']))
        
        doc.build(story)
        pdf_buffer.seek(0)
        return send_file(pdf_buffer, mimetype="application/pdf", as_attachment=True, download_name=f"Rechnung_{r['nummer']}.pdf")
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ---------- API: STATS/DASHBOARD ----------
@app.route("/api/stats")
def api_stats():
    if "user" not in session: return jsonify({}), 403
    conn = get_conn()
    
    # Ausgaben
    ausgaben_total = conn.execute("SELECT SUM(betrag) as total FROM ausgaben").fetchone()["total"] or 0
    ausgaben_count = conn.execute("SELECT COUNT(*) as cnt FROM ausgaben").fetchone()["cnt"]
    
    # Rechnungen
    rechnungen_offen = conn.execute("SELECT SUM(betrag) as total FROM rechnungen WHERE status='offen'").fetchone()["total"] or 0
    rechnungen_bezahlt = conn.execute("SELECT SUM(betrag) as total FROM rechnungen WHERE status='bezahlt'").fetchone()["total"] or 0
    
    # Kategorien
    kategorien = conn.execute("SELECT kategorie, SUM(betrag) as total FROM ausgaben GROUP BY kategorie").fetchall()
    
    conn.close()
    return jsonify({
        "ausgaben_total": float(ausgaben_total),
        "ausgaben_count": ausgaben_count,
        "rechnungen_offen": float(rechnungen_offen),
        "rechnungen_bezahlt": float(rechnungen_bezahlt),
        "kategorien": [{"name": k["kategorie"], "value": float(k["total"])} for k in kategorien]
    })

# ========== KI-FEATURES ==========

# Auto Rechnung ID Generator
@app.route("/api/ai/generate-rechnung-id")
def ai_generate_rechnung_id():
    if "user" not in session: return jsonify({}), 403
    return jsonify({"rechnung_id": generate_rechnung_id()})

# KI Kategorisierung + Duplikat-Erkennung
@app.route("/api/ai/categorize", methods=["POST"])
def ai_categorize():
    if "user" not in session: return jsonify({}), 403
    data = request.get_json()
    
    beschreibung = data.get("beschreibung", "")
    betrag = data.get("betrag", 0)
    datum = data.get("datum", "")
    
    suggestions = suggest_kategorie(beschreibung)
    is_duplicate = detect_duplicate_ausgabe(betrag, datum) if datum else False
    
    return jsonify({
        "suggestions": suggestions,
        "is_duplicate": is_duplicate,
        "primary_suggestion": suggestions[0] if suggestions else "Sonstiges"
    })

# Kunden Autocomplete
@app.route("/api/ai/autocomplete-kunde")
def ai_autocomplete_kunde():
    if "user" not in session: return jsonify([]), 403
    prefix = request.args.get("q", "")
    if len(prefix) < 1:
        return jsonify([])
    
    kunden = get_kunde_autocomplete(prefix)
    return jsonify(kunden)

# Häufig verwendete Kategorien
@app.route("/api/ai/frequent-kategorien")
def ai_frequent_kategorien():
    if "user" not in session: return jsonify([]), 403
    kategorien = get_frequently_used_kategorien()
    return jsonify(kategorien)

with app.app_context():
    init_db()
    print("Datenbank initialisiert und Tabellen erstellt")

if __name__ == "__main__":
    app.run(debug=True)