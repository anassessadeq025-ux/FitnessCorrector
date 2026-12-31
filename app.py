"""Fitness Corrector — point d'entrée de l'application Flask."""
import mimetypes
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, render_template

from fc import db, security, services
from fc.views import admin, auth, member, public, staff

ROOT = Path(__file__).resolve().parent
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")


def _secret_key(folder):
    """Clé de session : variable d'environnement, sinon fichier local généré une fois."""
    if os.environ.get("FC_SECRET_KEY"):
        return os.environ["FC_SECRET_KEY"]
    path = folder / "secret_key"
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="ascii")
    return path.read_text(encoding="ascii").strip()


def create_app(config=None):
    app = Flask(__name__)
    database = Path(os.environ.get("FC_DATABASE") or ROOT / "data" / "fitness.sqlite")
    app.config.update(
        DATABASE=database,
        DEMO=os.environ.get("FC_DEMO", "1") != "0",
        # Entrée sans mot de passe pour la démonstration locale. FC_EASY_LOGIN=0 la désactive.
        EASY_LOGIN=os.environ.get("FC_EASY_LOGIN", "1") != "0",
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FC_HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )
    app.config.update(config or {})
    app.config["EASY_LOGIN"] = app.config["EASY_LOGIN"] and app.config["DEMO"]
    app.secret_key = app.config.get("SECRET_KEY") or _secret_key(Path(app.config["DATABASE"]).parent)
    db.initialize(app.config["DATABASE"], demo=app.config["DEMO"])

    app.teardown_appcontext(db.close_db)
    app.before_request(security.load_user)
    app.before_request(security.check_csrf)
    app.after_request(security.security_headers)
    app.jinja_env.filters.update(fr_date=services.fr_date, fr_datetime=services.fr_datetime)

    app.jinja_env.globals.update(csrf_token=security.csrf_token, ROLES=security.ROLES)

    @app.context_processor
    def inject():
        return {"user": g.get("user"), "demo": app.config["DEMO"], "easy": app.config["EASY_LOGIN"]}

    for module in (public, auth, member, staff, admin):
        app.register_blueprint(module.bp)

    def error_page(error):
        messages = {
            400: ("Requête refusée", getattr(error, "description", "")),
            403: ("Accès refusé", "Votre rôle ne permet pas d'ouvrir cette page."),
            404: ("Page introuvable", "La page demandée n'existe pas."),
            405: ("Action non autorisée", "Cette adresse ne s'utilise pas de cette façon."),
            413: ("Requête trop volumineuse", "Les données envoyées dépassent la limite."),
            500: ("Erreur interne", "Un problème est survenu. Réessayez dans un instant."),
        }
        code = getattr(error, "code", 500)
        title, text = messages.get(code, messages[500])
        g.setdefault("user", None)
        return render_template("error.html", code=code, title=title, text=text), code

    for code in (400, 403, 404, 405, 413, 500):
        app.register_error_handler(code, error_page)
    return app


if __name__ == "__main__":
    port = int(os.environ.get("FC_PORT", "5000"))
    application = create_app()
    print(f"\n  Fitness Corrector : http://127.0.0.1:{port}\n")
    application.run(host="127.0.0.1", port=port, debug=False, threaded=True)
