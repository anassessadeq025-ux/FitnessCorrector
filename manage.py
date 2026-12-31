"""Outils en ligne de commande : python manage.py <commande>."""
import getpass
import sys

from werkzeug.security import generate_password_hash

from app import create_app
from fc import db, services


def main(argv):
    command = argv[0] if argv else ""
    if command not in ("migrate", "backup", "create-admin", "reset-password"):
        print("Commandes : migrate | backup | create-admin | reset-password <e-mail>")
        return 1
    path = create_app({"DEMO": False}).config["DATABASE"]  # applique aussi les migrations
    if command == "migrate":
        print("Base à jour :", path)
    elif command == "backup":
        print("Sauvegarde :", db.backup(path, "manuelle"))
    else:
        email = argv[1] if command == "reset-password" and len(argv) > 1 else input("E-mail : ")
        email = email.strip().lower()
        password = services.check_password(getpass.getpass("Nouveau mot de passe : "))
        with db.connect(path) as con:
            if command == "create-admin":
                con.execute("INSERT INTO people(name,role,email,password_hash,created_at) VALUES(?,'admin',?,?,?)",
                            (input("Nom complet : ").strip() or "Administrateur", email,
                             generate_password_hash(password), db.now_iso()))
            elif not con.execute("UPDATE people SET password_hash=?, session_version=session_version+1 "
                                 "WHERE lower(email)=?", (generate_password_hash(password), email)).rowcount:
                print("Compte introuvable.")
                return 1
        print("Enregistré.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
