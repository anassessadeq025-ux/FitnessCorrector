"""Inscription, connexion, déconnexion et compte personnel."""
import sqlite3
from datetime import date, timedelta

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import security
from ..db import execute, now_iso, one
from ..services import Invalid, check_password, email_field, text_field

bp = Blueprint("auth", __name__)
# Hachage factice : même temps de réponse que le compte existe ou non.
DUMMY_HASH = generate_password_hash("compte-inexistant")


@bp.route("/connexion", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("member.dashboard"))
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()[:120]
        key = (request.remote_addr, email)
        if security.is_locked(key):
            flash("Trop de tentatives. Réessayez dans quelques minutes.", "error")
            return render_template("auth/login.html", email=email), 429
        user = one("SELECT * FROM people WHERE lower(email)=?", (email,))
        stored = user["password_hash"] if user and user["password_hash"] else DUMMY_HASH
        valid = check_password_hash(stored, request.form.get("password", ""))
        if user and valid and user["status"] == "actif":
            security.clear_failures(key)
            security.sign_in(user)
            security.audit("connexion", user["name"], actor=user["id"])
            return redirect(security.safe_next(request.args.get("next"), url_for("member.dashboard")))
        security.record_failure(key)
        security.audit("échec de connexion", email)
        flash("E-mail ou mot de passe incorrect.", "error")
    return render_template("auth/login.html", email=email)


def _quick_member(name):
    """Retrouve ou crée un adhérent sans mot de passe. Un compte protégé n'est jamais ouvert par son nom."""
    row = one("""SELECT * FROM people WHERE name=? COLLATE NOCASE AND role='adherent' AND status='actif'
                 AND email IS NULL AND password_hash IS NULL""", (name,))
    if row:
        return row
    ident = execute("INSERT INTO people(name,role,created_at) VALUES(?,'adherent',?)", (name, now_iso())).lastrowid
    # Un abonnement est activé pour que la réservation marche tout de suite.
    plan = one("SELECT * FROM plans WHERE archived=0 ORDER BY duration_days=90 DESC, duration_days DESC")
    if plan:
        today = date.today()
        execute("INSERT INTO subscriptions(person_id,plan_id,starts,ends) VALUES(?,?,?,?)",
                (ident, plan["id"], today.isoformat(),
                 (today + timedelta(days=plan["duration_days"] - 1)).isoformat()))
    return one("SELECT * FROM people WHERE id=?", (ident,))


@bp.post("/entrer")
def quick_login():
    if not current_app.config["EASY_LOGIN"]:
        abort(404)
    role = request.form.get("role", "adherent")
    if role in ("coach", "admin"):
        user = one("SELECT * FROM people WHERE role=? AND status='actif' ORDER BY email=? DESC, id",
                   (role, f"{role}@fitness.local"))
        if not user:
            flash("Aucun compte actif pour ce rôle.", "error")
            return redirect(url_for("auth.login"))
    else:
        user = _quick_member(" ".join(request.form.get("name", "").split())[:40] or "Invité")
    security.sign_in(user)
    security.audit("entrée rapide", user["name"], actor=user["id"])
    return redirect(security.safe_next(request.args.get("next"), url_for("member.dashboard")))


@bp.route("/inscription", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("member.dashboard"))
    values = {}
    if request.method == "POST":
        values = request.form
        try:
            first = text_field(request.form, "first_name", "Prénom", 40)
            last = text_field(request.form, "last_name", "Nom", 40)
            email = email_field(request.form)
            password = check_password(request.form.get("password", ""))
            if password != request.form.get("confirm", ""):
                raise Invalid("Les deux mots de passe sont différents.")
            if request.form.get("consent") != "on":
                raise Invalid("Vous devez accepter la politique de confidentialité.")
            # Le rôle est imposé par le serveur.
            cur = execute("""INSERT INTO people(name,role,email,password_hash,created_at)
                             VALUES(?,'adherent',?,?,?)""",
                          (f"{first} {last}", email, generate_password_hash(password), now_iso()))
        except Invalid as error:
            flash(str(error), "error")
        except sqlite3.IntegrityError:
            flash("Impossible de créer ce compte avec cette adresse e-mail.", "error")
        else:
            security.sign_in(one("SELECT * FROM people WHERE id=?", (cur.lastrowid,)))
            security.audit("inscription", email, actor=cur.lastrowid)
            flash("Bienvenue ! Votre compte est créé. Contactez le centre pour activer un abonnement.", "success")
            return redirect(url_for("member.dashboard"))
    return render_template("auth/register.html", values=values)


@bp.post("/deconnexion")
def logout():
    if g.user:
        security.audit("déconnexion", g.user["name"])
        security.revoke_sessions(g.user["id"])
    session.clear()
    flash("Vous êtes déconnecté.", "success")
    return redirect(url_for("auth.login"))


@bp.route("/compte", methods=["GET", "POST"])
@security.login_required()
def account():
    if request.method == "POST":
        try:
            if not g.user["password_hash"]:
                # Compte rapide : ni e-mail ni mot de passe à gérer.
                execute("UPDATE people SET name=?, phone=? WHERE id=?",
                        (text_field(request.form, "name", "Nom", 80),
                         text_field(request.form, "phone", "Téléphone", 30, required=False), g.user["id"]))
                flash("Profil enregistré.", "success")
            elif request.form.get("form") == "password":
                if not check_password_hash(g.user["password_hash"], request.form.get("current", "")):
                    raise Invalid("Mot de passe actuel incorrect.")
                password = check_password(request.form.get("password", ""))
                if password != request.form.get("confirm", ""):
                    raise Invalid("Les deux mots de passe sont différents.")
                execute("UPDATE people SET password_hash=?, session_version=session_version+1 WHERE id=?",
                        (generate_password_hash(password), g.user["id"]))
                security.sign_in(one("SELECT * FROM people WHERE id=?", (g.user["id"],)))
                security.audit("mot de passe modifié", g.user["name"], actor=session["uid"])
                flash("Mot de passe modifié.", "success")
            else:
                name = text_field(request.form, "name", "Nom complet", 80)
                email = email_field(request.form)
                phone = text_field(request.form, "phone", "Téléphone", 30, required=False)
                if email != (g.user["email"] or "").lower() and not check_password_hash(
                        g.user["password_hash"], request.form.get("current", "")):
                    raise Invalid("Saisissez votre mot de passe actuel pour changer d'e-mail.")
                execute("UPDATE people SET name=?, email=?, phone=? WHERE id=?", (name, email, phone, g.user["id"]))
                security.audit("profil modifié", email)
                flash("Profil enregistré.", "success")
        except Invalid as error:
            flash(str(error), "error")
        except sqlite3.IntegrityError:
            flash("Cette adresse e-mail ne peut pas être utilisée.", "error")
        return redirect(url_for("auth.account"))
    return render_template("auth/account.html")
