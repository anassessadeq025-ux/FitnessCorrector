"""Pages publiques : accueil, activités, planning, catalogue, contact."""
from datetime import date, timedelta

from flask import Blueprint, abort, g, render_template, request

from ..catalogue import filter_exercises, load_exercises
from ..db import query
from ..services import cancel_hours, sessions_list

bp = Blueprint("public", __name__)


@bp.get("/")
def home():
    activities = query("SELECT * FROM activities WHERE archived=0 ORDER BY name")
    plans = query("SELECT * FROM plans WHERE archived=0 ORDER BY duration_days")
    return render_template("public/home.html", activities=activities, plans=plans,
                           sessions=sessions_list(limit=3))


@bp.get("/activites")
def activities():
    rows = query("""SELECT a.*,
        (SELECT group_concat(DISTINCT p.name) FROM sessions s JOIN people p ON p.id=s.coach_id
         WHERE s.activity_id=a.id AND s.archived=0) coaches,
        (SELECT max(capacity) FROM sessions s WHERE s.activity_id=a.id AND s.archived=0) capacity
        FROM activities a WHERE a.archived=0 ORDER BY a.name""")
    return render_template("public/activities.html", activities=rows)


@bp.get("/planning")
def planning():
    filters = {key: request.args.get(key, "") for key in ("day", "activity", "coach")}
    view = "semaine" if request.args.get("view") == "semaine" else "liste"
    user_id = g.user["id"] if g.user else 0
    sessions = sessions_list(user_id, **filters)
    week = []
    if view == "semaine":
        try:
            first = date.fromisoformat(filters["day"])
        except ValueError:
            first = date.today()
        sessions = sessions_list(user_id, activity=filters["activity"], coach=filters["coach"])
        for offset in range(7):
            day = (first + timedelta(days=offset)).isoformat()
            week.append((day, [s for s in sessions if s["starts"].startswith(day)]))
    return render_template(
        "public/planning.html", sessions=sessions, week=week, view=view, filters=filters,
        hours=cancel_hours(),
        activities=query("SELECT id,name FROM activities WHERE archived=0 ORDER BY name"),
        coaches=query("SELECT id,name FROM people WHERE role='coach' AND status='actif' ORDER BY name"))


@bp.get("/catalogue")
def catalogue():
    filters = {key: request.args.get(key, "").strip()[:60] for key in ("q", "muscle", "niveau", "materiel")}
    exercises = load_exercises()
    return render_template(
        "public/catalogue.html", rows=filter_exercises(exercises, **filters), total=len(exercises),
        filters=filters,
        muscles=sorted({m for e in exercises for m in e["muscles"]}),
        equipments=sorted({m for e in exercises for m in e["materiel"]}),
        levels=["Débutant", "Intermédiaire", "Avancé"])


@bp.get("/catalogue/<ident>")
def exercise(ident):
    row = next((e for e in load_exercises() if e["id"] == ident), None)
    if not row:
        abort(404)
    return render_template("public/exercise.html", e=row)


@bp.get("/contact")
def contact():
    return render_template("public/contact.html", hours=cancel_hours())


@bp.get("/confidentialite")
def privacy():
    return render_template("public/privacy.html")
