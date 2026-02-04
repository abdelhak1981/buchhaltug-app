#!/usr/bin/env python3
"""Initialize the SQLite database with required tables and sample user."""

import sqlite3
import hashlib

DB = "buchhaltung.db"
SALT = "handwerk_salt"

def hash_pw(pw):
    return hashlib.sha256((SALT + pw).encode()).hexdigest()

conn = sqlite3.connect(DB)
cur = conn.cursor()

# Create users table
cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT DEFAULT 'employee',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

# Create ausgaben (expenses) table
cur.execute("""
    CREATE TABLE IF NOT EXISTS ausgaben (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kategorie TEXT NOT NULL,
        betrag REAL NOT NULL,
        datum TEXT NOT NULL,
        beschreibung TEXT,
        status TEXT DEFAULT 'approved',
        approver_id INTEGER,
        approved_at TIMESTAMP,
        approval_comment TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

# Create rechnungen (invoices) table
cur.execute("""
    CREATE TABLE IF NOT EXISTS rechnungen (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nummer TEXT UNIQUE NOT NULL,
        kunde TEXT NOT NULL,
        betrag REAL NOT NULL,
        datum TEXT NOT NULL,
        status TEXT DEFAULT 'offen',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

# Create kontakte (contacts) table
cur.execute("""
    CREATE TABLE IF NOT EXISTS kontakte (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT,
        telefon TEXT,
        adresse TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

# Create arbeitszeiten (time tracking) table
cur.execute("""
    CREATE TABLE IF NOT EXISTS arbeitszeiten (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mitarbeiter TEXT NOT NULL,
        datum TEXT NOT NULL,
        stunden REAL NOT NULL,
        stundensatz REAL DEFAULT 15.0,
        beschreibung TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

# Create lohnabrechnung (payroll) table
cur.execute("""
    CREATE TABLE IF NOT EXISTS lohnabrechnung (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mitarbeiter TEXT NOT NULL,
        monat TEXT NOT NULL,
        stunden_gesamt REAL DEFAULT 0.0,
        stundensatz REAL DEFAULT 15.0,
        bruttolohn REAL DEFAULT 0.0,
        steuern REAL DEFAULT 0.0,
        versicherung REAL DEFAULT 0.0,
        nettolohn REAL DEFAULT 0.0,
        status TEXT DEFAULT 'entwurf',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

# Insert sample user (username: admin, password: admin123) with admin role
try:
    cur.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)", 
                ("admin", hash_pw("admin123"), "admin"))
    print("✅ Sample user 'admin' (password: admin123) created with role 'admin'.")
except sqlite3.IntegrityError:
    print("⚠️  User 'admin' already exists.")

conn.commit()
conn.close()
print("✅ Database initialized successfully.")
