"""Espace partagé coach / administrateur : activités, séances, membres, réservations."""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import security
from ..db import execute, one, query
from ..services import (EXERCISES, LEVELS, Invalid, cancel, int_field, membership_state, now_minute,
                        session_data, sessions_list, text_field)

bp = Blueprint("staff", __name__, url_prefix="/gestion")
staff_only = security.login_required("admin", "coach")


def is_admin():
    return g.user["role"] == "admin"


def own_session(session_id):
    """Un coach n'agit que sur les séances qui lui sont attribuées."""
    row = one("""SELECT s.*, a.name, a.duration default_duration, p.name coach FROM sessions s
                 JOIN activities a ON a.id=s.activity_id LEFT JOIN people p ON p.id=s.coach_id
                 WHERE s.id=?""", (session_id,))
    if not row:
        abort(404)
    if not is_admin() and row["coach_id"] != g.user["id"]:
        abort(403)
    return row


@bp.get("/coach")
@security.login_required("coach")
def coach_dashboard():
    upcoming = sessions_list(coach=g.user["id"])
    today = date.today().isoformat()
    today_all = query("""SELECT s.*, a.name,
        (SELECT count(*) FROM bookings b WHERE b.session_id=s.id AND b.status='confirmee') taken
        FROM sessions s JOIN activities a ON a.id=s.activity_id
        WHERE s.archived=0 AND s.coach_id=? AND substr(s.starts,1,10)=? ORDER BY s.starts""",
                      (g.user["id"], today))
    workouts = query("""SELECT w.*, p.name FROM workouts w JOIN people p ON p.id=w.person_id
                        WHERE p.role='adherent' ORDER BY w.id DESC LIMIT 8""")
    return render_template(
        "staff/coach_dashboard.html", upcoming=upcoming[:6], today=today_all, workouts=workouts,
        total=len(upcoming), booked=sum(s["taken"] for s in upcoming),
        members=one("SELECT count(*) FROM people WHERE role='adherent' AND status='actif'")[0],
        EXERCISES=EXERCISES)


# --- Activités ---------------------------------------------------------------

@bp.get("/activites")
@staff_only
def activities():
    rows = query("""SELECT a.*, (SELECT count(*) FROM sessions s WHERE s.activity_id=a.id) sessions
                    FROM activities a ORDER BY a.archived, a.name""")
    return render_template("staff/activities.html", rows=rows)


@bp.route("/activites/nouvelle", methods=["GET", "POST"], endpoint="activity_new")
@bp.route("/activites/<int:activity_id>", methods=["GET", "POST"])
@staff_only
def activity_edit(activity_id=None):
    row = None
    if activity_id:
        row = one("SELECT * FROM activities WHERE id=?", (activity_id,)) or abort(404)
    values = row
    if request.method == "POST":
        values = request.form
        try:
            name = text_field(request.form, "name", "Nom", 60)
            level = request.form.get("level", "")
            if level not in LEVELS:
                raise Invalid("Niveau invalide.")
            duration = int_field(request.form, "duration", "Durée (min)", 5, 240)
            description = text_field(request.form, "description", "Description", 500, required=False)
            data = (name, level, duration, description)
            if row:
                execute("UPDATE activities SET name=?,level=?,duration=?,description=? WHERE id=?",
                        data + (activity_id,))
            else:
                execute("INSERT INTO activities(name,level,duration,description) VALUES(?,?,?,?)", data)
        except Invalid as error:
            flash(str(error), "error")
        else:
            security.audit("activité modifiée" if row else "activité créée", name)
            flash("Activité enregistrée.", "success")
            return redirect(url_for("staff.activities"))
    return render_template("staff/activity_form.html", row=row, values=values or {}, levels=LEVELS)


@bp.post("/activites/<int:activity_id>/<any(archiver, restaurer, supprimer):action>")
@security.login_required("admin")
def activity_action(activity_id, action):
    row = one("SELECT * FROM activities WHERE id=?", (activity_id,)) or abort(404)
    if action == "supprimer":
        if one("SELECT 1 FROM sessions WHERE activity_id=?", (activity_id,)):
            flash("Cette activité possède des séances : archivez-la pour garder l'historique.", "error")
            return redirect(url_for("staff.activities"))
        execute("DELETE FROM activities WHERE id=?", (activity_id,))
    elif action == "archiver" and one("SELECT 1 FROM sessions WHERE activity_id=? AND archived=0 AND starts>?",
                                      (activity_id, now_minute())):
        flash("Cette activité a des séances à venir : supprimez-les avant de l'archiver.", "error")
        return redirect(url_for("staff.activities"))
    else:
        execute("UPDATE activities SET archived=? WHERE id=?", (1 if action == "archiver" else 0, activity_id))
    security.audit(f"activité : {action}", row["name"])
    flash({"archiver": "Activité archivée.", "restaurer": "Activité restaurée.",
           "supprimer": "Activité supprimée."}[action], "success")
    return redirect(url_for("staff.activities"))


# --- Séances -----------------------------------------------------------------

@bp.get("/seances")
@staff_only
def sessions():
    past = request.args.get("periode") == "passees"
    coach = request.args.get("coach", "") if is_admin() else g.user["id"]
    rows = sessions_list(upcoming=not past, day=request.args.get("day", ""), coach=coach,
                         activity=request.args.get("activity", ""))
    return render_template(
        "staff/sessions.html", rows=rows, past=past,
        coaches=query("SELECT id,name FROM people WHERE role='coach' ORDER BY name"),
        activities=query("SELECT id,name FROM activities ORDER BY name"))


@bp.route("/seances/nouvelle", methods=["GET", "POST"], endpoint="session_new")
@bp.route("/seances/<int:session_id>/modifier", methods=["GET", "POST"])
@staff_only
def session_edit(session_id=None):
    row = own_session(session_id) if session_id else None
    if row and (row["starts"] <= now_minute() or row["archived"]):
        flash("Une séance passée ou archivée ne peut plus être modifiée.", "error")
        return redirect(url_for("staff.sessions"))
    values = dict(row, duration=row["duration"] or row["default_duration"]) if row else {}
    if request.method == "POST":
        values = request.form
        try:
            data = session_data(request.form, session_id, None if is_admin() else g.user["id"])
        except Invalid as error:
            flash(str(error), "error")
        else:
            if row:
                execute("""UPDATE sessions SET activity_id=?,coach_id=?,starts=?,capacity=?,room=?,duration=?
                           WHERE id=?""", data + (session_id,))
            else:
                execute("""INSERT INTO sessions(activity_id,coach_id,starts,capacity,room,duration)
                           VALUES(?,?,?,?,?,?)""", data)
            security.audit("séance modifiée" if row else "séance créée", data[2])
            flash("Séance enregistrée.", "success")
            return redirect(url_for("staff.sessions"))
    return render_template(
        "staff/session_form.html", row=row, values=values,
        activities=query("SELECT id,name,duration FROM activities WHERE archived=0 ORDER BY name"),
        coaches=query("SELECT id,name FROM people WHERE role='coach' AND status='actif' ORDER BY name"))


@bp.post("/seances/<int:session_id>/supprimer")
@staff_only
def session_delete(session_id):
    row = own_session(session_id)
    if one("SELECT 1 FROM bookings WHERE session_id=?", (session_id,)):
        execute("UPDATE sessions SET archived=1 WHERE id=?", (session_id,))
        if row["starts"] > now_minute():
            execute("UPDATE bookings SET status='annulee' WHERE session_id=?", (session_id,))
        flash("Séance archivée ; les réservations restent dans l'historique.", "success")
    else:
        execute("DELETE FROM sessions WHERE id=?", (session_id,))
        flash("Séance supprimée.", "success")
    security.audit("séance supprimée", f"{row['name']} {row['starts']}")
    return redirect(url_for("staff.sessions"))


@bp.get("/seances/<int:session_id>")
@staff_only
def session_detail(session_id):
    row = own_session(session_id)
    participants = query("""SELECT p.id, p.name, b.status, b.attendance FROM bookings b
                            JOIN people p ON p.id=b.person_id WHERE b.session_id=?
                            ORDER BY b.status DESC, p.name""", (session_id,))
    return render_template("staff/session_detail.html", s=row, participants=participants,
                           started=row["starts"] <= now_minute())


@bp.post("/seances/<int:session_id>/presence/<int:person_id>")
@staff_only
def attendance(session_id, person_id):
    row = own_session(session_id)
    value = request.form.get("attendance", "")
    if value not in ("present", "absent", ""):
        abort(400)
    if row["starts"][:10] > date.today().isoformat():
        flash("La présence se saisit le jour de la séance ou après.", "error")
    else:
        execute("""UPDATE bookings SET attendance=? WHERE session_id=? AND person_id=?
                   AND status='confirmee'""", (value, session_id, person_id))
        flash("Présence enregistrée.", "success")
    return redirect(url_for("staff.session_detail", session_id=session_id))


# --- Réservations et membres -------------------------------------------------

@bp.get("/reservations")
@staff_only
def reservations():
    sql = """SELECT b.person_id, b.session_id, b.status, p.name member, s.starts, a.name, c.name coach
             FROM bookings b JOIN people p ON p.id=b.person_id JOIN sessions s ON s.id=b.session_id
             JOIN activities a ON a.id=s.activity_id LEFT JOIN people c ON c.id=s.coach_id WHERE 1=1"""
    args = []
    if not is_admin():
        sql += " AND s.coach_id=?"
        args.append(g.user["id"])
    status = request.args.get("statut", "")
    if status in ("confirmee", "annulee"):
        sql += " AND b.status=?"
        args.append(status)
    term = request.args.get("q", "").strip()
    if term:
        sql += " AND (p.name LIKE ? OR a.name LIKE ?)"
        args += [f"%{term}%"] * 2
    rows = query(sql + " ORDER BY s.starts DESC LIMIT 300", args)
    return render_template("staff/reservations.html", rows=rows, status=status, q=term, now=now_minute())


@bp.post("/reservations/<int:session_id>/<int:person_id>/annuler")
@staff_only
def reservation_cancel(session_id, person_id):
    own_session(session_id)
    done, message = cancel(person_id, session_id, enforce_delay=False)
    if done:
        security.audit("annulation par le centre", f"séance {session_id}, adhérent {person_id}")
    flash(message, "success" if done else "error")
    return redirect(url_for("staff.reservations"))


@bp.get("/membres")
@staff_only
def members():
    term = request.args.get("q", "").strip()
    like = f"%{term}%"
    rows = query("""SELECT id,name,email,status FROM people WHERE role='adherent'
                    AND (name LIKE ? OR coalesce(email,'') LIKE ? OR cast(id AS TEXT)=?)
                    ORDER BY name""", (like, like, term))
    return render_template("staff/members.html", rows=[(r, membership_state(r["id"])) for r in rows], q=term)


@bp.get("/membres/<int:person_id>")
@staff_only
def member_detail(person_id):
    person = one("SELECT * FROM people WHERE id=? AND role='adherent'", (person_id,)) or abort(404)
    bookings = query("""SELECT b.status, b.attendance, s.starts, a.name FROM bookings b
                        JOIN sessions s ON s.id=b.session_id JOIN activities a ON a.id=s.activity_id
                        WHERE b.person_id=? AND (? OR s.coach_id=?) ORDER BY s.starts DESC LIMIT 50""",
                     (person_id, is_admin(), g.user["id"]))
    workouts = query("SELECT * FROM workouts WHERE person_id=? ORDER BY id DESC LIMIT 30", (person_id,))
    return render_template("staff/member_detail.html", person=person, bookings=bookings, workouts=workouts,
                           membership=membership_state(person_id), EXERCISES=EXERCISES)
