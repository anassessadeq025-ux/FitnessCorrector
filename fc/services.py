"""Règles métier partagées : séances, réservations, abonnements, validation."""
import re
from datetime import date, datetime, timedelta

from .db import get_db, now_iso, one, query

LEVELS = ["Tous niveaux", "Débutant", "Intermédiaire", "Avancé"]
EXERCISES = {"squat": "Squat", "curl": "Curl biceps", "pushup": "Pompes"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
DAYS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]


class Invalid(ValueError):
    """Erreur de saisie dont le message peut être montré à l'utilisateur."""


def now_minute():
    return datetime.now().isoformat(timespec="minutes")


def fr_date(value):
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        return value or "—"
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]} {d.year}"


def fr_datetime(value):
    if not value:
        return "—"
    return f"{fr_date(value)} à {str(value)[11:16]}"


# --- Validation -------------------------------------------------------------

def text_field(form, name, label, maximum=80, required=True):
    value = " ".join(form.get(name, "").split())
    if required and not value:
        raise Invalid(f"{label} : champ obligatoire.")
    if len(value) > maximum:
        raise Invalid(f"{label} : {maximum} caractères au maximum.")
    return value


def int_field(form, name, label, minimum, maximum):
    raw = form.get(name, "").strip()
    if not re.fullmatch(r"\d{1,6}", raw) or not minimum <= int(raw) <= maximum:
        raise Invalid(f"{label} : saisissez un nombre entre {minimum} et {maximum}.")
    return int(raw)


def date_field(form, name, label):
    try:
        return date.fromisoformat(form.get(name, "")).isoformat()
    except ValueError:
        raise Invalid(f"{label} : date invalide.")


def email_field(form, name="email"):
    value = form.get(name, "").strip().lower()
    if len(value) > 120 or not EMAIL_RE.match(value):
        raise Invalid("Adresse e-mail invalide.")
    return value


def check_password(password):
    if len(password) < 8 or len(password) > 128 or not re.search(r"[A-Za-z]", password) \
            or not re.search(r"\d", password):
        raise Invalid("Le mot de passe doit contenir au moins 8 caractères, dont une lettre et un chiffre.")
    return password


def session_data(form, session_id=None, forced_coach=None):
    """Valide une séance (création ou modification) et détecte les conflits."""
    activity = one("SELECT * FROM activities WHERE id=? AND archived=0",
                   (int_field(form, "activity_id", "Activité", 1, 999999),))
    if not activity:
        raise Invalid("Activité introuvable ou archivée.")
    coach_id = forced_coach or int_field(form, "coach_id", "Coach", 1, 999999)
    if not one("SELECT 1 FROM people WHERE id=? AND role='coach' AND status='actif'", (coach_id,)):
        raise Invalid("Coach introuvable ou inactif.")
    try:
        # Format strict du champ datetime-local : heure locale du centre, sans fuseau.
        starts = datetime.strptime(form.get("starts", ""), "%Y-%m-%dT%H:%M")
    except ValueError:
        raise Invalid("Date et heure invalides.")
    if starts <= datetime.now():
        raise Invalid("La séance doit commencer dans le futur.")
    if starts > datetime.now() + timedelta(days=366):
        raise Invalid("La séance ne peut pas être planifiée à plus d'un an.")
    capacity = int_field(form, "capacity", "Capacité", 1, 200)
    duration = int_field(form, "duration", "Durée (min)", 5, 240) if form.get("duration", "").strip() \
        else activity["duration"]
    room = text_field(form, "room", "Salle", 40)
    if session_id:
        taken = one("SELECT count(*) FROM bookings WHERE session_id=? AND status='confirmee'", (session_id,))[0]
        if capacity < taken:
            raise Invalid(f"Capacité insuffisante : {taken} places sont déjà réservées.")
    end = starts + timedelta(minutes=duration)
    for other in query("""SELECT s.*, COALESCE(s.duration,a.duration) minutes FROM sessions s
                          JOIN activities a ON a.id=s.activity_id
                          WHERE s.archived=0 AND s.id!=? AND substr(s.starts,1,10)=?""",
                       (session_id or 0, starts.date().isoformat())):
        other_start = datetime.fromisoformat(other["starts"])
        if other_start < end and starts < other_start + timedelta(minutes=other["minutes"]):
            if other["coach_id"] == coach_id:
                raise Invalid("Ce coach a déjà une séance sur ce créneau.")
            if other["room"].lower() == room.lower():
                raise Invalid("Cette salle est déjà occupée sur ce créneau.")
    return (activity["id"], coach_id, starts.isoformat(timespec="minutes"), capacity, room, duration)


# --- Séances ----------------------------------------------------------------

def sessions_list(user_id=0, upcoming=True, day="", activity="", coach="", limit=None):
    sql = """SELECT s.*, a.name, a.level, a.description, COALESCE(s.duration,a.duration) minutes,
        p.name coach,
        (SELECT count(*) FROM bookings b WHERE b.session_id=s.id AND b.status='confirmee') taken,
        (SELECT status FROM bookings b WHERE b.session_id=s.id AND b.person_id=?) booking
        FROM sessions s JOIN activities a ON a.id=s.activity_id LEFT JOIN people p ON p.id=s.coach_id
        WHERE s.archived=0 AND a.archived=0"""
    args = [user_id]
    sql += " AND s.starts>?" if upcoming else " AND s.starts<=?"
    args.append(now_minute())
    if day:
        sql += " AND substr(s.starts,1,10)=?"
        args.append(day)
    if str(activity).isdigit():
        sql += " AND s.activity_id=?"
        args.append(int(activity))
    if str(coach).isdigit():
        sql += " AND s.coach_id=?"
        args.append(int(coach))
    sql += " ORDER BY s.starts" + ("" if upcoming else " DESC")
    if limit:
        sql += f" LIMIT {int(limit)}"
    return query(sql, args)


# --- Abonnements ------------------------------------------------------------

def subscription_on(person_id, day):
    """Abonnement actif couvrant la date donnée, ou None."""
    return one("""SELECT s.*, p.name plan, p.description FROM subscriptions s JOIN plans p ON p.id=s.plan_id
        WHERE s.person_id=? AND s.status='actif' AND s.starts<=? AND s.ends>=? ORDER BY s.ends DESC""",
               (person_id, day, day))


def membership_state(person_id):
    current = subscription_on(person_id, date.today().isoformat())
    if current:
        left = (date.fromisoformat(current["ends"]) - date.today()).days
        return {"label": "Actif", "tone": "warn" if left <= 14 else "ok", "sub": current, "days_left": left}
    last = one("""SELECT s.*, p.name plan, p.description FROM subscriptions s JOIN plans p ON p.id=s.plan_id
        WHERE s.person_id=? ORDER BY s.ends DESC""", (person_id,))
    if not last:
        label = "Aucun abonnement"
    elif last["status"] == "suspendu":
        label = "Suspendu"
    elif last["starts"] > date.today().isoformat():
        label = "À venir"
    else:
        label = "Expiré"
    return {"label": label, "tone": "bad", "sub": last, "days_left": None}


# --- Réservations -----------------------------------------------------------

def cancel_hours():
    row = one("SELECT value FROM settings WHERE key='cancel_hours'")
    return int(row[0]) if row else 2


def book(person_id, session_id):
    """Réserve dans une transaction exclusive : aucun dépassement de capacité possible."""
    con = get_db()
    con.execute("BEGIN IMMEDIATE")
    try:
        session = one("""SELECT s.* FROM sessions s JOIN activities a ON a.id=s.activity_id
                         WHERE s.id=? AND s.archived=0 AND a.archived=0""", (session_id,))
        if not session or session["starts"] <= now_minute():
            return False, "Séance indisponible."
        if not subscription_on(person_id, date.today().isoformat()) \
                or not subscription_on(person_id, session["starts"][:10]):
            return False, ("Abonnement inactif à la date de la séance. "
                           "Contactez le responsable du centre pour le renouveler.")
        existing = one("SELECT status FROM bookings WHERE person_id=? AND session_id=?", (person_id, session_id))
        if existing and existing["status"] == "confirmee":
            return False, "Séance déjà réservée."
        taken = one("SELECT count(*) FROM bookings WHERE session_id=? AND status='confirmee'", (session_id,))[0]
        if taken >= session["capacity"]:
            return False, "Séance complète."
        stamp = now_iso()
        con.execute("""INSERT INTO bookings(person_id,session_id,status,created_at,updated_at)
                       VALUES(?,?,'confirmee',?,?)
                       ON CONFLICT(person_id,session_id) DO UPDATE SET status='confirmee', updated_at=excluded.updated_at""",
                    (person_id, session_id, stamp, stamp))
        return True, "Réservation confirmée."
    finally:
        con.commit()


def cancel(person_id, session_id, enforce_delay=True):
    row = one("""SELECT s.starts, b.status FROM bookings b JOIN sessions s ON s.id=b.session_id
                 WHERE b.person_id=? AND b.session_id=?""", (person_id, session_id))
    if not row or row["status"] != "confirmee":
        return False, "Aucune réservation active à annuler pour cette séance."
    if row["starts"] <= now_minute():
        return False, "Cette séance a déjà commencé."
    hours = cancel_hours()
    if enforce_delay and datetime.fromisoformat(row["starts"]) - datetime.now() < timedelta(hours=hours):
        return False, f"Annulation impossible à moins de {hours} h du début de la séance."
    con = get_db()
    con.execute("UPDATE bookings SET status='annulee', updated_at=? WHERE person_id=? AND session_id=?",
                (now_iso(), person_id, session_id))
    con.commit()
    return True, "Réservation annulée."
