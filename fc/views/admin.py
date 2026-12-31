"""Administration : indicateurs, utilisateurs, formules, abonnements, journal."""
import csv
import io
import sqlite3
from datetime import date, timedelta

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .. import security
from ..db import execute, now_iso, one, query
from ..services import (Invalid, cancel_hours, check_password, date_field, email_field, int_field,
                        membership_state, now_minute, text_field)

bp = Blueprint("admin", __name__)
admin_only = security.login_required("admin")


def count(sql, args=()):
    return one(sql, args)[0]


@bp.get("/admin")
@admin_only
def dashboard():
    now = now_minute()
    states = {"Actif": 0, "Expire sous 14 jours": 0, "Expiré ou absent": 0}
    for row in query("SELECT id FROM people WHERE role='adherent' AND status='actif'"):
        state = membership_state(row["id"])
        key = {"ok": "Actif", "warn": "Expire sous 14 jours"}.get(state["tone"], "Expiré ou absent")
        states[key] += 1
    popular = query("""SELECT a.name, count(b.person_id) total FROM activities a
        LEFT JOIN sessions s ON s.activity_id=a.id
        LEFT JOIN bookings b ON b.session_id=s.id AND b.status='confirmee'
        WHERE a.archived=0 GROUP BY a.id ORDER BY total DESC, a.name LIMIT 8""")
    fill = one("""SELECT coalesce(sum(s.capacity),0) seats, coalesce(sum(
        (SELECT count(*) FROM bookings b WHERE b.session_id=s.id AND b.status='confirmee')),0) taken
        FROM sessions s WHERE s.archived=0 AND s.starts>?""", (now,))
    return render_template(
        "admin/dashboard.html", states=states, popular=popular, fill=fill,
        stats={
            "members": count("SELECT count(*) FROM people WHERE role='adherent' AND status!='archive'"),
            "coaches": count("SELECT count(*) FROM people WHERE role='coach' AND status!='archive'"),
            "activities": count("SELECT count(*) FROM activities WHERE archived=0"),
            "bookings": count("SELECT count(*) FROM bookings WHERE status='confirmee'"),
            "upcoming": count("SELECT count(*) FROM sessions WHERE archived=0 AND starts>?", (now,)),
        },
        log=query("""SELECT l.*, p.name actor FROM audit_log l LEFT JOIN people p ON p.id=l.actor_id
                     ORDER BY l.id DESC LIMIT 8"""),
        recent=query("SELECT name,role,created_at FROM people ORDER BY created_at DESC, id DESC LIMIT 5"),
        failures=count("SELECT count(*) FROM audit_log WHERE action='échec de connexion' AND created_at>=?",
                       ((date.today() - timedelta(days=1)).isoformat(),)))


# --- Utilisateurs ------------------------------------------------------------

@bp.get("/admin/utilisateurs")
@admin_only
def users():
    role = request.args.get("role", "")
    term = request.args.get("q", "").strip()
    sql = "SELECT * FROM people WHERE (name LIKE ? OR coalesce(email,'') LIKE ?)"
    args = [f"%{term}%", f"%{term}%"]
    if role in security.ROLES:
        sql += " AND role=?"
        args.append(role)
    return render_template("admin/users.html", rows=query(sql + " ORDER BY name", args), role=role, q=term)


def _check_role_change(row, role, status):
    """Protège le compte courant, le dernier administrateur et les séances à venir."""
    if row["id"] == g.user["id"] and (role != "admin" or status != "actif"):
        raise Invalid("Vous ne pouvez pas retirer vos propres droits d'administrateur.")
    if row["role"] == "coach" and (role != "coach" or status != "actif") and one(
            "SELECT 1 FROM sessions WHERE coach_id=? AND archived=0 AND starts>?", (row["id"], now_minute())):
        raise Invalid("Ce coach a des séances à venir : réattribuez-les ou supprimez-les d'abord.")


@bp.route("/admin/utilisateurs/nouveau", methods=["GET", "POST"], endpoint="user_new")
@bp.route("/admin/utilisateurs/<int:person_id>", methods=["GET", "POST"])
@admin_only
def user_edit(person_id=None):
    row = None
    if person_id:
        row = one("SELECT * FROM people WHERE id=?", (person_id,)) or abort(404)
    values = row
    if request.method == "POST":
        values = request.form
        try:
            name = text_field(request.form, "name", "Nom complet", 80)
            email = email_field(request.form)
            phone = text_field(request.form, "phone", "Téléphone", 30, required=False)
            role = request.form.get("role", "")
            status = request.form.get("status", "actif")
            if role not in security.ROLES or status not in ("actif", "suspendu", "archive"):
                raise Invalid("Rôle ou statut invalide.")
            reason = text_field(request.form, "status_reason", "Motif", 200, required=status != "actif")
            password = request.form.get("password", "")
            if password or not row:
                check_password(password)
            if row:
                _check_role_change(row, role, status)
                execute("""UPDATE people SET name=?,email=?,phone=?,role=?,status=?,status_reason=?,
                           session_version=session_version+? WHERE id=?""",
                        (name, email, phone, role, status, reason,
                         int(role != row["role"] or status != row["status"]), person_id))
                if password:
                    execute("UPDATE people SET password_hash=?, session_version=session_version+1 WHERE id=?",
                            (generate_password_hash(password), person_id))
                    if person_id == g.user["id"]:
                        security.sign_in(one("SELECT * FROM people WHERE id=?", (person_id,)))
            else:
                execute("""INSERT INTO people(name,email,phone,role,status,status_reason,password_hash,created_at)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (name, email, phone, role, status, reason, generate_password_hash(password), now_iso()))
        except Invalid as error:
            flash(str(error), "error")
        except sqlite3.IntegrityError:
            flash("Cette adresse e-mail est déjà utilisée.", "error")
        else:
            security.audit("utilisateur modifié" if row else "utilisateur créé", f"{email} ({role}, {status})")
            flash("Utilisateur enregistré.", "success")
            return redirect(url_for("admin.users"))
    return render_template("admin/user_form.html", row=row, values=values or {})


@bp.post("/admin/utilisateurs/<int:person_id>/supprimer")
@admin_only
def user_delete(person_id):
    row = one("SELECT * FROM people WHERE id=?", (person_id,)) or abort(404)
    try:
        _check_role_change(row, "", "archive")
    except Invalid as error:
        flash(str(error), "error")
        return redirect(url_for("admin.users"))
    linked = any(one(f"SELECT 1 FROM {table} WHERE {column}=?", (person_id,)) for table, column in (
        ("bookings", "person_id"), ("subscriptions", "person_id"), ("memberships", "person_id"),
        ("sessions", "coach_id"), ("workouts", "person_id")))
    if linked:
        execute("""UPDATE people SET status='archive', status_reason='Supprimé par un administrateur',
                   session_version=session_version+1 WHERE id=?""", (person_id,))
        flash("Compte archivé : son historique est conservé.", "success")
    else:
        execute("DELETE FROM people WHERE id=?", (person_id,))
        flash("Compte supprimé.", "success")
    security.audit("utilisateur supprimé", row["email"] or row["name"])
    return redirect(url_for("admin.users"))


# --- Formules et abonnements -------------------------------------------------

@bp.get("/admin/formules")
@admin_only
def plans():
    rows = query("""SELECT p.*, (SELECT count(*) FROM subscriptions s WHERE s.plan_id=p.id) used
                    FROM plans p ORDER BY p.archived, p.duration_days""")
    edit = one("SELECT * FROM plans WHERE id=?", (request.args.get("edit", 0),))
    return render_template("admin/plans.html", rows=rows, edit=edit)


@bp.post("/admin/formules")
@admin_only
def plan_save():
    try:
        name = text_field(request.form, "name", "Nom", 40)
        days = int_field(request.form, "duration_days", "Durée (jours)", 1, 1095)
        price = int_field(request.form, "price", "Prix (DH)", 0, 999999)
        description = text_field(request.form, "description", "Accès et conditions", 300, required=False)
        ident = request.form.get("id", "")
        if ident:
            execute("UPDATE plans SET name=?,duration_days=?,price=?,description=? WHERE id=?",
                    (name, days, price, description, ident))
        else:
            execute("INSERT INTO plans(name,duration_days,price,description) VALUES(?,?,?,?)",
                    (name, days, price, description))
        security.audit("formule enregistrée", name)
        flash("Formule enregistrée.", "success")
    except Invalid as error:
        flash(str(error), "error")
    except sqlite3.IntegrityError:
        flash("Une formule porte déjà ce nom.", "error")
    return redirect(url_for("admin.plans"))


@bp.post("/admin/formules/<int:plan_id>/<any(supprimer, restaurer):action>")
@admin_only
def plan_action(plan_id, action):
    row = one("SELECT * FROM plans WHERE id=?", (plan_id,)) or abort(404)
    if action == "restaurer":
        execute("UPDATE plans SET archived=0 WHERE id=?", (plan_id,))
        message = "Formule restaurée."
    elif one("SELECT 1 FROM subscriptions WHERE plan_id=?", (plan_id,)):
        execute("UPDATE plans SET archived=1 WHERE id=?", (plan_id,))
        message = "Formule archivée (elle est utilisée par des abonnements)."
    else:
        execute("DELETE FROM plans WHERE id=?", (plan_id,))
        message = "Formule supprimée."
    security.audit(f"formule : {action}", row["name"])
    flash(message, "success")
    return redirect(url_for("admin.plans"))


@bp.get("/admin/abonnements")
@admin_only
def subscriptions():
    rows = query("""SELECT s.*, m.name member, p.name plan FROM subscriptions s
                    JOIN people m ON m.id=s.person_id JOIN plans p ON p.id=s.plan_id ORDER BY s.ends DESC""")
    edit = one("SELECT * FROM subscriptions WHERE id=?", (request.args.get("edit", 0),))
    return render_template(
        "admin/subscriptions.html", rows=rows, edit=edit, today=date.today().isoformat(),
        preselected=request.args.get("member", type=int),
        # L'adhérent et la formule de l'abonnement modifié restent proposés même suspendus ou archivés.
        members=query("""SELECT id,name FROM people WHERE role='adherent' AND (status='actif' OR id=?)
                         ORDER BY name""", (edit["person_id"] if edit else 0,)),
        plans=query("SELECT * FROM plans WHERE archived=0 OR id=? ORDER BY duration_days",
                    (edit["plan_id"] if edit else 0,)))


@bp.post("/admin/abonnements")
@admin_only
def subscription_save():
    try:
        ident = request.form.get("id", "")
        person = int_field(request.form, "person_id", "Adhérent", 1, 999999)
        plan = one("SELECT * FROM plans WHERE id=?", (int_field(request.form, "plan_id", "Formule", 1, 999999),))
        if not plan or not one("SELECT 1 FROM people WHERE id=? AND role='adherent'", (person,)):
            raise Invalid("Adhérent ou formule introuvable.")
        starts = date_field(request.form, "starts", "Début")
        if request.form.get("ends"):
            ends = date_field(request.form, "ends", "Fin")
        else:
            ends = (date.fromisoformat(starts) + timedelta(days=plan["duration_days"] - 1)).isoformat()
        if ends < starts:
            raise Invalid("La date de fin doit suivre la date de début.")
        status = request.form.get("status", "actif")
        if status not in ("actif", "suspendu"):
            raise Invalid("Statut invalide.")
        if status == "actif" and one("""SELECT 1 FROM subscriptions WHERE person_id=? AND status='actif'
                AND id!=? AND starts<=? AND ends>=?""", (person, ident or 0, ends, starts)):
            raise Invalid("Cet adhérent a déjà un abonnement actif sur cette période.")
        data = (person, plan["id"], starts, ends, status)
        if ident:
            execute("UPDATE subscriptions SET person_id=?,plan_id=?,starts=?,ends=?,status=? WHERE id=?",
                    data + (ident,))
        else:
            execute("INSERT INTO subscriptions(person_id,plan_id,starts,ends,status) VALUES(?,?,?,?,?)", data)
        security.audit("abonnement enregistré", f"adhérent {person}, {starts} → {ends}")
        flash("Abonnement enregistré.", "success")
    except (Invalid, OverflowError) as error:
        flash(str(error) if isinstance(error, Invalid) else "Date invalide.", "error")
    return redirect(url_for("admin.subscriptions"))


@bp.post("/admin/abonnements/<int:sub_id>/supprimer")
@admin_only
def subscription_delete(sub_id):
    execute("DELETE FROM subscriptions WHERE id=?", (sub_id,))
    security.audit("abonnement supprimé", f"n° {sub_id}")
    flash("Abonnement supprimé.", "success")
    return redirect(url_for("admin.subscriptions"))


def _csv_safe(value):
    """Neutralise les formules qu'un tableur pourrait exécuter."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@bp.get("/export")
@admin_only
def export():
    rows = query("""SELECT m.name, m.email, p.name, s.starts, s.ends, s.status FROM subscriptions s
                    JOIN people m ON m.id=s.person_id JOIN plans p ON p.id=s.plan_id ORDER BY m.name""")
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Adhérent", "E-mail", "Formule", "Début", "Fin", "Statut"])
    writer.writerows([_csv_safe(v) for v in row] for row in rows)
    security.audit("export des abonnements")
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=abonnements.csv"})


@bp.get("/admin/journal")
@admin_only
def journal():
    rows = query("""SELECT l.*, p.name actor FROM audit_log l LEFT JOIN people p ON p.id=l.actor_id
                    ORDER BY l.id DESC LIMIT 200""")
    return render_template("admin/journal.html", rows=rows)


@bp.route("/admin/parametres", methods=["GET", "POST"])
@admin_only
def settings():
    if request.method == "POST":
        try:
            hours = int_field(request.form, "cancel_hours", "Délai d'annulation (h)", 0, 72)
            execute("INSERT OR REPLACE INTO settings VALUES('cancel_hours',?)", (str(hours),))
            security.audit("paramètres modifiés", f"délai d'annulation : {hours} h")
            flash("Paramètres enregistrés.", "success")
        except Invalid as error:
            flash(str(error), "error")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", hours=cancel_hours())
