"""Authentification, rôles, CSRF, limitation des tentatives et en-têtes HTTP."""
import hmac
import secrets
import time
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

from .db import execute, now_iso, one

ROLES = {"admin": "Administrateur", "coach": "Coach", "adherent": "Adhérent"}
MAX_FAILURES = 5
LOCK_SECONDS = 300
_failures = {}

CSP = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; "
    "connect-src 'self' https://cdn.jsdelivr.net https://storage.googleapis.com; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    expected = session.get("csrf", "")
    if not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
        abort(400, "Jeton de sécurité absent ou expiré. Rechargez la page puis recommencez.")


def load_user():
    """L'identité vient uniquement du cookie de session signé, jamais de la requête."""
    g.user = None
    ident = session.get("uid")
    if ident is None:
        return
    row = one("SELECT * FROM people WHERE id=?", (ident,))
    if row and row["status"] == "actif" and row["session_version"] == session.get("ver"):
        g.user = row
    else:
        session.clear()


def sign_in(user):
    session.clear()
    session.permanent = True
    session["uid"] = user["id"]
    session["ver"] = user["session_version"]


def revoke_sessions(person_id):
    execute("UPDATE people SET session_version=session_version+1 WHERE id=?", (person_id,))


def login_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Connectez-vous pour continuer.", "info")
                target = request.full_path.rstrip("?") if request.method == "GET" else url_for("public.planning")
                return redirect(url_for("auth.login", next=target))
            if roles and g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def safe_next(target, fallback):
    """N'autorise que les redirections internes."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target \
            and all(ch >= " " for ch in target):
        return target
    return fallback


def is_locked(key):
    count, since = _failures.get(key, (0, 0))
    if time.monotonic() - since > LOCK_SECONDS:
        _failures.pop(key, None)
        return False
    return count >= MAX_FAILURES


def record_failure(key):
    count, since = _failures.get(key, (0, time.monotonic()))
    _failures[key] = (count + 1, since)


def clear_failures(key=None):
    if key is None:
        _failures.clear()
    else:
        _failures.pop(key, None)


def audit(action, detail="", actor=None):
    actor = actor if actor is not None else (g.user["id"] if g.get("user") else None)
    execute("INSERT INTO audit_log(created_at,actor_id,action,detail) VALUES(?,?,?,?)",
            (now_iso(), actor, action, detail[:300]))


def security_headers(response):
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=()")
    if g.get("user") is not None:
        response.headers.setdefault("Cache-Control", "no-store")
    return response
