"""Tableau de bord, réservations, abonnement et suivi d'entraînement."""
from datetime import date, datetime, timedelta

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from .. import security
from ..db import execute, now_iso, one, query
from ..services import (EXERCISES, book, cancel, cancel_hours, membership_state, now_minute,
                        sessions_list)

bp = Blueprint("member", __name__)


@bp.get("/tableau-de-bord")
@security.login_required()
def dashboard():
    if g.user["role"] == "admin":
        return redirect(url_for("admin.dashboard"))
    if g.user["role"] == "coach":
        return redirect(url_for("staff.coach_dashboard"))
    uid = g.user["id"]
    mine = [s for s in sessions_list(uid) if s["booking"] == "confirmee"]
    available = [s for s in sessions_list(uid) if s["booking"] != "confirmee" and s["taken"] < s["capacity"]]
    stats = one("""SELECT count(*) total, coalesce(sum(reps),0) reps, coalesce(sum(good_reps),0) good
                   FROM workouts WHERE person_id=?""", (uid,))
    attended = one("""SELECT count(*) FROM bookings b JOIN sessions s ON s.id=b.session_id
                      WHERE b.person_id=? AND b.status='confirmee' AND s.starts<=?""", (uid, now_minute()))[0]
    return render_template(
        "member/dashboard.html", membership=membership_state(uid), mine=mine, available=available[:4],
        stats=stats, attended=attended,
        workouts=query("SELECT * FROM workouts WHERE person_id=? ORDER BY id DESC LIMIT 5", (uid,)),
        EXERCISES=EXERCISES)


@bp.post("/seances/<int:session_id>/<any(reserver, annuler):action>")
@security.login_required("adherent")
def booking(session_id, action):
    # L'adhérent concerné est toujours celui de la session authentifiée.
    done, message = (book if action == "reserver" else cancel)(g.user["id"], session_id)
    if done:
        security.audit("réservation" if action == "reserver" else "annulation", f"séance {session_id}")
    flash(message, "success" if done else "error")
    return redirect(security.safe_next(request.form.get("next"), url_for("public.planning")))


@bp.get("/reservations")
@security.login_required("adherent")
def reservations():
    period = request.args.get("periode", "")
    status = request.args.get("statut", "")
    day = request.args.get("day", "")
    sql = """SELECT b.status, b.attendance, s.id, s.starts, s.room, s.archived, a.name, p.name coach
             FROM bookings b JOIN sessions s ON s.id=b.session_id JOIN activities a ON a.id=s.activity_id
             LEFT JOIN people p ON p.id=s.coach_id WHERE b.person_id=?"""
    args = [g.user["id"]]
    if period in ("avenir", "passees"):
        sql += " AND s.starts>?" if period == "avenir" else " AND s.starts<=?"
        args.append(now_minute())
    if status in ("confirmee", "annulee"):
        sql += " AND b.status=?"
        args.append(status)
    if day:
        sql += " AND substr(s.starts,1,10)=?"
        args.append(day)
    limit = (datetime.now() + timedelta(hours=cancel_hours())).isoformat(timespec="minutes")
    return render_template("member/reservations.html", rows=query(sql + " ORDER BY s.starts DESC", args),
                           now=now_minute(), cancel_limit=limit, hours=cancel_hours(),
                           period=period, status=status, day=day)


@bp.get("/abonnement")
@security.login_required("adherent")
def subscription():
    history = query("""SELECT s.*, p.name plan, p.price FROM subscriptions s JOIN plans p ON p.id=s.plan_id
                       WHERE s.person_id=? ORDER BY s.starts DESC""", (g.user["id"],))
    return render_template("member/subscription.html", membership=membership_state(g.user["id"]),
                           history=history, today=date.today().isoformat(),
                           plans=query("SELECT * FROM plans WHERE archived=0 ORDER BY duration_days"))


@bp.get("/coach")
@security.login_required()
def coach():
    exercise = request.args.get("exercise", "")
    return render_template("member/coach.html", EXERCISES=EXERCISES,
                           selected=exercise if exercise in EXERCISES else "squat")


@bp.get("/performances")
@security.login_required()
def performances():
    rows = query("SELECT * FROM workouts WHERE person_id=? ORDER BY id DESC LIMIT 100", (g.user["id"],))
    totals = query("""SELECT exercise, count(*) sessions, sum(reps) reps, sum(good_reps) good, max(reps) best
                      FROM workouts WHERE person_id=? GROUP BY exercise ORDER BY exercise""", (g.user["id"],))
    return render_template("member/performances.html", rows=rows, totals=totals, EXERCISES=EXERCISES)


@bp.post("/api/workouts")
@security.login_required()
def save_workout():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Données invalides."), 400
    exercise = data.get("exercise")
    numbers = [data.get(key) for key in ("reps", "good", "seconds")]
    if exercise not in EXERCISES or any(type(n) is not int for n in numbers):
        return jsonify(error="Données invalides."), 400
    reps, good, seconds = numbers
    if not (1 <= reps <= 500 and 0 <= good <= reps and 1 <= seconds <= 7200):
        return jsonify(error="Valeurs hors limites (au moins une répétition est nécessaire)."), 400
    execute("INSERT INTO workouts(person_id,exercise,reps,good_reps,seconds,created_at) VALUES(?,?,?,?,?,?)",
            (g.user["id"], exercise, reps, good, seconds, now_iso()))
    return jsonify(message="Séance d'entraînement enregistrée."), 201
