"""Accès SQLite, schéma, migrations et données de démonstration."""
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA_VERSION = 1

# Comptes de démonstration : (id historique, nom historique, rôle, e-mail, mot de passe)
DEMO_ACCOUNTS = [
    (1, "Alex Martin", "adherent", "membre@fitness.local", "Membre!2026"),
    (2, "Sam Leroy", "adherent", "sam@fitness.local", "Membre!2026"),
    (3, "Nina Bernard", "coach", "coach@fitness.local", "Coach!2026"),
    (4, "Yassine Amrani", "admin", "responsable@fitness.local", "Admin!2026"),
    (5, "Admin Démo", "admin", "admin@fitness.local", "Admin!2026"),
]

DEMO_ACTIVITIES = [
    ("Renforcement musculaire", "Tous niveaux", 45,
     "Travail complet du corps avec charges légères à modérées pour gagner en force et en tonus."),
    ("Mobilité", "Débutant", 30,
     "Étirements actifs et exercices d'amplitude pour des articulations plus libres."),
    ("Cardio", "Intermédiaire", 40,
     "Circuit dynamique pour développer l'endurance et dépenser de l'énergie."),
]


class ClosingConnection(sqlite3.Connection):
    """Valide (ou annule) la transaction puis ferme la connexion en sortie de bloc."""

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def connect(path):
    con = sqlite3.connect(path, factory=ClosingConnection, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def get_db():
    """Connexion unique par requête HTTP."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def query(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def one(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def execute(sql, args=()):
    con = get_db()
    cur = con.execute(sql, args)
    con.commit()
    return cur


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def _columns(con, table):
    return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}


def _add_column(con, table, name, definition):
    if name not in _columns(con, table):
        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


BASE_TABLES = [
    "CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS activities(id INTEGER PRIMARY KEY, name TEXT NOT NULL, level TEXT NOT NULL, duration INTEGER NOT NULL, archived INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, activity_id INTEGER REFERENCES activities(id), coach_id INTEGER REFERENCES people(id), starts TEXT NOT NULL, capacity INTEGER CHECK(capacity>0), room TEXT NOT NULL, archived INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS memberships(person_id INTEGER PRIMARY KEY REFERENCES people(id), plan TEXT, starts TEXT, ends TEXT)",
    "CREATE TABLE IF NOT EXISTS bookings(person_id INTEGER REFERENCES people(id), session_id INTEGER REFERENCES sessions(id), status TEXT NOT NULL, PRIMARY KEY(person_id,session_id))",
]

NEW_TABLES = [
    "CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, duration_days INTEGER NOT NULL, price REAL NOT NULL DEFAULT 0, description TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS subscriptions(id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES people(id), plan_id INTEGER NOT NULL REFERENCES plans(id), starts TEXT NOT NULL, ends TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'actif')",
    "CREATE TABLE IF NOT EXISTS workouts(id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES people(id), exercise TEXT NOT NULL, reps INTEGER NOT NULL, good_reps INTEGER NOT NULL, seconds INTEGER NOT NULL, created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, actor_id INTEGER, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
]


def backup(path, label="avant-migration"):
    """Copie cohérente de la base dans data/backups avant toute évolution."""
    path = Path(path)
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"{path.stem}-{label}-{datetime.now():%Y%m%d-%H%M%S}.sqlite"
    source, dest = sqlite3.connect(path), sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        source.close()
        dest.close()
    return target


def initialize(path, demo=True):
    """Crée ou fait évoluer la base sans supprimer de données. Idempotent."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists() and path.stat().st_size > 0
    if existed:
        with connect(path) as con:
            version = con.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            backup(path)
    with connect(path) as con:
        con.execute("BEGIN IMMEDIATE")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        for statement in BASE_TABLES:
            con.execute(statement)
        if version < 1:
            _migrate_v1(con)
            con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        fresh = not con.execute("SELECT 1 FROM people LIMIT 1").fetchone()
        if demo:
            if fresh:
                _seed_people_and_activities(con)
            _ensure_demo_accounts(con)
            _ensure_upcoming_sessions(con)


def _migrate_v1(con):
    for table, name, definition in [
        ("people", "email", "TEXT"),
        ("people", "password_hash", "TEXT"),
        ("people", "status", "TEXT NOT NULL DEFAULT 'actif'"),
        ("people", "status_reason", "TEXT NOT NULL DEFAULT ''"),
        ("people", "phone", "TEXT NOT NULL DEFAULT ''"),
        ("people", "created_at", "TEXT"),
        ("people", "session_version", "INTEGER NOT NULL DEFAULT 0"),
        ("activities", "description", "TEXT NOT NULL DEFAULT ''"),
        ("sessions", "duration", "INTEGER"),
        ("bookings", "created_at", "TEXT"),
        ("bookings", "updated_at", "TEXT"),
        ("bookings", "attendance", "TEXT NOT NULL DEFAULT ''"),
    ]:
        _add_column(con, table, name, definition)
    for statement in NEW_TABLES:
        con.execute(statement)
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS people_email ON people(lower(email)) WHERE email IS NOT NULL")
    con.execute("UPDATE people SET role='admin' WHERE role IN ('responsable','administrateur')")
    con.execute("INSERT OR IGNORE INTO settings VALUES('cancel_hours','2')")
    # L'ancienne table memberships est conservée ; son contenu est recopié une fois.
    for row in con.execute("SELECT * FROM memberships").fetchall():
        name = row["plan"] or "Standard"
        con.execute("INSERT OR IGNORE INTO plans(name,duration_days) VALUES(?,90)", (name,))
        plan_id = con.execute("SELECT id FROM plans WHERE name=?", (name,)).fetchone()[0]
        con.execute("INSERT INTO subscriptions(person_id,plan_id,starts,ends) VALUES(?,?,?,?)",
                    (row["person_id"], plan_id, row["starts"], row["ends"]))
    for name, _level, _duration, description in DEMO_ACTIVITIES:
        con.execute("UPDATE activities SET description=? WHERE name=? AND description=''", (description, name))


def _seed_people_and_activities(con):
    for ident, name, role, _email, _password in DEMO_ACCOUNTS:
        con.execute("INSERT INTO people(id,name,role,created_at) VALUES(?,?,?,?)", (ident, name, role, now_iso()))
    for name, level, duration, description in DEMO_ACTIVITIES:
        con.execute("INSERT INTO activities(name,level,duration,description) VALUES(?,?,?,?)",
                    (name, level, duration, description))
    today = date.today()
    for name, days, price, description in [
        ("Essentiel", 30, 250, "Accès à la salle et à 2 cours collectifs par semaine."),
        ("Confort", 90, 650, "Accès illimité à la salle et aux cours collectifs."),
        ("Annuel", 365, 2200, "Accès illimité pendant un an."),
    ]:
        con.execute("INSERT OR IGNORE INTO plans(name,duration_days,price,description) VALUES(?,?,?,?)",
                    (name, days, price, description))
    plan_id = con.execute("SELECT id FROM plans WHERE name='Confort'").fetchone()[0]
    for person in (1, 2):
        con.execute("INSERT INTO subscriptions(person_id,plan_id,starts,ends) VALUES(?,?,?,?)",
                    (person, plan_id, str(today - timedelta(days=10)), str(today + timedelta(days=80))))


def _ensure_demo_accounts(con):
    """Donne des identifiants aux seuls profils de démonstration encore sans compte."""
    for ident, name, _role, email, password in DEMO_ACCOUNTS:
        row = con.execute("SELECT password_hash FROM people WHERE id=? AND name=?", (ident, name)).fetchone()
        taken = con.execute("SELECT 1 FROM people WHERE lower(email)=?", (email,)).fetchone()
        if row and not row[0] and not taken:
            con.execute("UPDATE people SET email=?, password_hash=?, created_at=COALESCE(created_at,?) WHERE id=?",
                        (email, generate_password_hash(password), now_iso(), ident))


def _ensure_upcoming_sessions(con, days=14):
    """Si plus aucune séance n'est à venir, ajoute un planning de démonstration."""
    now = datetime.now().isoformat(timespec="minutes")
    if con.execute("SELECT 1 FROM sessions WHERE archived=0 AND starts>? LIMIT 1", (now,)).fetchone():
        return 0
    coach = con.execute("SELECT id FROM people WHERE role='coach' AND status='actif' ORDER BY id LIMIT 1").fetchone()
    activities = con.execute("SELECT id FROM activities WHERE archived=0 ORDER BY id LIMIT 3").fetchall()
    if not coach or not activities:
        return 0
    created = 0
    for day in range(1, days + 1):
        for index, hour in enumerate((9, 14, 18)):
            start = datetime.combine(date.today() + timedelta(days=day), datetime.min.time()).replace(hour=hour)
            con.execute("INSERT INTO sessions(activity_id,coach_id,starts,capacity,room) VALUES(?,?,?,?,?)",
                        (activities[index % len(activities)][0], coach[0],
                         start.isoformat(timespec="minutes"), 12, f"Studio {index + 1}"))
            created += 1
    return created
