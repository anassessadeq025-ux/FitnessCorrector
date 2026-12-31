"""Tests de l'application : python -m unittest -v"""
import re
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from app import create_app
from fc import db, security

ADMIN = ("admin@fitness.local", "Admin!2026")
COACH = ("coach@fitness.local", "Coach!2026")
MEMBER = ("membre@fitness.local", "Membre!2026")
SAM = ("sam@fitness.local", "Membre!2026")


class Base(unittest.TestCase):
    easy = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.sqlite"
        self.app = create_app({"DATABASE": self.path, "DEMO": True, "TESTING": True,
                               "EASY_LOGIN": self.easy})
        security.clear_failures()

    def tearDown(self):
        self.tmp.cleanup()

    # --- aides -------------------------------------------------------------
    def token(self, client):
        with client.session_transaction() as session:
            return session.setdefault("csrf", "jeton-de-test")

    def post(self, client, url, data=None, follow=True):
        return client.post(url, data={"csrf_token": self.token(client), **(data or {})}, follow_redirects=follow)

    def login(self, account=MEMBER):
        client = self.app.test_client()
        response = self.post(client, "/connexion", {"email": account[0], "password": account[1]}, follow=False)
        self.assertEqual(response.status_code, 302, "connexion refusée")
        return client

    def sql(self, statement, args=()):
        with db.connect(self.path) as con:
            return con.execute(statement, args).fetchall()

    def new_session(self, hours=72, capacity=12, coach=3, room="Test"):
        starts = (datetime.now() + timedelta(hours=hours)).isoformat(timespec="minutes")
        with db.connect(self.path) as con:
            return con.execute("INSERT INTO sessions(activity_id,coach_id,starts,capacity,room) VALUES(1,?,?,?,?)",
                               (coach, starts, capacity, room)).lastrowid

    def text(self, response):
        return response.get_data(as_text=True)


class AuthTests(Base):
    def test_register_login_logout(self):
        client = self.app.test_client()
        form = {"first_name": "Lina", "last_name": "Test", "email": "lina@example.org",
                "password": "Secret123", "confirm": "Secret123", "consent": "on", "role": "admin"}
        self.assertIn("compte est créé", self.text(self.post(client, "/inscription", form)))
        role, stored = self.sql("SELECT role,password_hash FROM people WHERE email='lina@example.org'")[0]
        self.assertEqual(role, "adherent", "le rôle envoyé par le formulaire doit être ignoré")
        self.assertNotIn("Secret123", stored)
        self.assertEqual(client.get("/admin").status_code, 403)
        self.post(client, "/deconnexion")
        self.assertEqual(client.get("/tableau-de-bord").status_code, 302)
        self.login(("lina@example.org", "Secret123"))

    def test_register_rejects_weak_and_duplicate(self):
        form = {"first_name": "A", "last_name": "B", "email": "x@example.org",
                "password": "court", "confirm": "court", "consent": "on"}
        self.assertIn("au moins 8", self.text(self.post(self.app.test_client(), "/inscription", form)))
        form.update(email=MEMBER[0].upper(), password="Secret123", confirm="Secret123")
        self.assertIn("Impossible de créer", self.text(self.post(self.app.test_client(), "/inscription", form)))

    def test_wrong_password_and_lock(self):
        client = self.app.test_client()
        for _ in range(security.MAX_FAILURES):
            r = self.post(client, "/connexion", {"email": MEMBER[0], "password": "non"})
            self.assertIn("incorrect", self.text(r))
        r = self.post(client, "/connexion", {"email": MEMBER[0], "password": MEMBER[1]})
        self.assertEqual(r.status_code, 429)

    def test_csrf_required(self):
        self.assertEqual(self.app.test_client().post("/connexion", data={}).status_code, 400)
        client = self.login()
        self.assertEqual(client.post(f"/seances/{self.new_session()}/reserver").status_code, 400)

    def test_old_cookie_rejected_after_logout(self):
        client = self.login()
        stolen = client.get_cookie("session").value
        self.post(client, "/deconnexion")
        other = self.app.test_client()
        other.set_cookie("session", stolen)
        self.assertEqual(other.get("/reservations").status_code, 302)

    def test_open_redirect_blocked(self):
        for target in ("https://evil.example", "//evil.example", "/\\evil.example"):
            client = self.app.test_client()
            r = self.post(client, "/connexion?next=" + target,
                          {"email": MEMBER[0], "password": MEMBER[1]}, follow=False)
            self.assertEqual(r.headers["Location"], "/tableau-de-bord")

    def test_password_change(self):
        client = self.login()
        r = self.post(client, "/compte", {"form": "password", "current": MEMBER[1],
                                          "password": "Nouveau123", "confirm": "Nouveau123"})
        self.assertIn("Mot de passe modifié", self.text(r))
        self.login((MEMBER[0], "Nouveau123"))


class PermissionTests(Base):
    ADMIN_ONLY = ["/admin", "/admin/utilisateurs", "/admin/utilisateurs/nouveau", "/admin/formules",
                  "/admin/abonnements", "/admin/journal", "/admin/parametres", "/export"]
    STAFF = ["/gestion/activites", "/gestion/seances", "/gestion/seances/nouvelle",
             "/gestion/reservations", "/gestion/membres", "/gestion/membres/1"]

    def test_anonymous_is_redirected(self):
        client = self.app.test_client()
        for url in self.ADMIN_ONLY + self.STAFF + ["/tableau-de-bord", "/reservations", "/coach", "/compte"]:
            r = client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/connexion", r.headers["Location"], url)

    def test_member_is_blocked(self):
        client = self.login()
        for url in self.ADMIN_ONLY + self.STAFF + ["/gestion/coach"]:
            self.assertEqual(client.get(url).status_code, 403, url)

    def test_coach_limits(self):
        client = self.login(COACH)
        for url in self.STAFF + ["/gestion/coach"]:
            self.assertEqual(client.get(url).status_code, 200, url)
        for url in self.ADMIN_ONLY:
            self.assertEqual(client.get(url).status_code, 403, url)
        self.assertEqual(self.post(client, "/gestion/activites/1/supprimer").status_code, 403)
        with db.connect(self.path) as con:
            other = con.execute("INSERT INTO people(name,role) VALUES('Autre coach','coach')").lastrowid
        foreign = self.new_session(coach=other, room="Ailleurs")
        self.assertEqual(client.get(f"/gestion/seances/{foreign}").status_code, 403)
        self.assertEqual(self.post(client, f"/gestion/seances/{foreign}/supprimer").status_code, 403)

    def test_role_spoofing_has_no_effect(self):
        client = self.app.test_client()
        r = client.get("/export?profile=4")
        self.assertEqual(r.status_code, 302)
        self.assertNotEqual(r.mimetype, "text/csv")
        sid = self.new_session()
        self.post(client, f"/seances/{sid}/reserver", {"profile": "1"})
        self.assertEqual(self.sql("SELECT count(*) FROM bookings")[0][0], 0)
        member = self.login()
        self.post(member, f"/seances/{sid}/reserver", {"profile": "2", "person_id": "2"})
        self.assertEqual([tuple(r) for r in self.sql("SELECT person_id FROM bookings")], [(1,)])

    def test_export(self):
        self.sql("UPDATE people SET name='=1+1' WHERE id=2")
        r = self.login(ADMIN).get("/export")
        self.assertEqual((r.status_code, r.mimetype), (200, "text/csv"))
        self.assertIn("'=1+1", self.text(r))
        self.assertNotIn("scrypt", self.text(r))

    def test_suspension_cuts_access(self):
        member, admin = self.login(), self.login(ADMIN)
        self.post(admin, "/admin/utilisateurs/1", {"name": "Alex Martin", "email": MEMBER[0], "role": "adherent",
                                                   "status": "suspendu", "status_reason": "Test"})
        self.assertEqual(member.get("/reservations").status_code, 302)


class BookingTests(Base):
    def test_cycle_and_filters_kept(self):
        client, sid = self.login(), self.new_session()
        r = self.post(client, f"/seances/{sid}/reserver", {"next": "/planning?day=2030-01-01"}, follow=False)
        self.assertEqual(r.headers["Location"], "/planning?day=2030-01-01")
        self.assertIn("Séance déjà réservée", self.text(self.post(client, f"/seances/{sid}/reserver")))
        self.assertIn("Réservation annulée", self.text(self.post(client, f"/seances/{sid}/annuler")))
        self.assertIn("Aucune réservation active", self.text(self.post(client, f"/seances/{sid}/annuler")))
        self.assertIn("Réservation confirmée", self.text(self.post(client, f"/seances/{sid}/reserver")))
        self.assertIn("Confirmée", self.text(client.get("/reservations?periode=avenir&statut=confirmee")))

    def test_cancellation_delay(self):
        client, sid = self.login(), self.new_session(hours=1)
        self.post(client, f"/seances/{sid}/reserver")
        self.assertIn("Annulation impossible", self.text(self.post(client, f"/seances/{sid}/annuler")))

    def test_past_and_expired(self):
        client = self.login()
        past = self.new_session(hours=-48, room="PASSEE")
        self.assertNotIn("PASSEE", self.text(client.get("/planning")))
        self.assertIn("Séance indisponible", self.text(self.post(client, f"/seances/{past}/reserver")))
        self.sql("UPDATE subscriptions SET ends='2000-01-01' WHERE person_id=1")
        r = self.post(client, f"/seances/{self.new_session()}/reserver")
        self.assertIn("Abonnement inactif", self.text(r))

    def test_capacity_under_concurrency(self):
        first, second = self.login(MEMBER), self.login(SAM)
        for attempt in range(10):
            sid = self.new_session(hours=72 + attempt, capacity=1)
            jobs = []
            for client in (first, second):
                token = self.token(client)
                jobs.append(threading.Thread(target=client.post, args=(f"/seances/{sid}/reserver",),
                                             kwargs={"data": {"csrf_token": token}}))
            for job in jobs:
                job.start()
            for job in jobs:
                job.join()
            self.assertEqual(self.sql("SELECT count(*) FROM bookings WHERE session_id=?", (sid,))[0][0], 1)


class CrudTests(Base):
    def test_activity(self):
        admin = self.login(ADMIN)
        form = {"name": "Yoga", "level": "Débutant", "duration": "50", "description": "Calme"}
        self.post(admin, "/gestion/activites/nouvelle", form)
        ident = self.sql("SELECT id FROM activities WHERE name='Yoga'")[0][0]
        self.post(admin, f"/gestion/activites/{ident}", dict(form, name="Yoga doux"))
        self.assertIn("Yoga doux", self.text(admin.get("/activites")))
        self.post(admin, f"/gestion/activites/{ident}/archiver")
        self.assertNotIn("Yoga doux", self.text(admin.get("/activites")))
        self.post(admin, f"/gestion/activites/{ident}/supprimer")
        self.assertFalse(self.sql("SELECT 1 FROM activities WHERE id=?", (ident,)))

    def test_session_validation_and_crud(self):
        admin = self.login(ADMIN)
        start = (datetime.now() + timedelta(days=40)).replace(hour=11, minute=0).strftime("%Y-%m-%dT%H:%M")
        good = {"activity_id": "1", "coach_id": "3", "starts": start, "capacity": "10", "room": "Salle A"}
        for change in ({"starts": start + "+01:00"}, {"starts": "2020-01-01T10:00"}, {"capacity": str(10 ** 30)},
                       {"capacity": "0"}, {"capacity": "-3"}, {"room": "   "}, {"coach_id": "1"},
                       {"activity_id": "999"}, {"duration": "abc"}):
            r = self.post(admin, "/gestion/seances/nouvelle", dict(good, **change))
            self.assertEqual(r.status_code, 200, change)
            self.assertFalse(self.sql("SELECT 1 FROM sessions WHERE starts LIKE ?", (start[:10] + "%T11%",)), change)
        self.post(admin, "/gestion/seances/nouvelle", good)
        ident = self.sql("SELECT id FROM sessions WHERE room='Salle A'")[0][0]
        self.assertIn("déjà une séance", self.text(self.post(admin, "/gestion/seances/nouvelle", dict(good, room="B"))))
        self.post(admin, f"/gestion/seances/{ident}/modifier", dict(good, room="Salle C"))
        self.assertEqual(self.sql("SELECT room FROM sessions WHERE id=?", (ident,))[0][0], "Salle C")
        self.post(admin, f"/gestion/seances/{ident}/supprimer")
        self.assertFalse(self.sql("SELECT 1 FROM sessions WHERE id=?", (ident,)))

    def test_coach_creates_only_for_self(self):
        coach = self.login(COACH)
        start = (datetime.now() + timedelta(days=41)).replace(hour=11, minute=0).strftime("%Y-%m-%dT%H:%M")
        self.post(coach, "/gestion/seances/nouvelle",
                  {"activity_id": "1", "coach_id": "99", "starts": start, "capacity": "5", "room": "Coach"})
        self.assertEqual(self.sql("SELECT coach_id FROM sessions WHERE room='Coach'")[0][0], 3)

    def test_users(self):
        admin = self.login(ADMIN)
        form = {"name": "Coach Deux", "email": "c2@example.org", "role": "coach", "status": "actif",
                "password": "Secret123"}
        self.post(admin, "/admin/utilisateurs/nouveau", form)
        ident = self.sql("SELECT id FROM people WHERE email='c2@example.org'")[0][0]
        self.post(admin, f"/admin/utilisateurs/{ident}", dict(form, name="Coach Bis", password=""))
        self.login(("c2@example.org", "Secret123"))
        self.post(admin, f"/admin/utilisateurs/{ident}/supprimer")
        self.assertFalse(self.sql("SELECT 1 FROM people WHERE id=?", (ident,)))
        self.post(admin, "/admin/utilisateurs/1/supprimer")
        self.assertEqual(self.sql("SELECT status FROM people WHERE id=1")[0][0], "archive")
        r = self.post(admin, "/admin/utilisateurs/5", {"name": "Admin", "email": ADMIN[0],
                                                       "role": "adherent", "status": "actif"})
        self.assertIn("vos propres droits", self.text(r))
        self.assertIn("séances à venir", self.text(self.post(admin, "/admin/utilisateurs/3/supprimer")))

    def test_plans_and_subscriptions(self):
        admin = self.login(ADMIN)
        self.post(admin, "/admin/formules", {"name": "Test", "duration_days": "10", "price": "100"})
        plan = self.sql("SELECT id FROM plans WHERE name='Test'")[0][0]
        data = {"person_id": "1", "plan_id": str(plan), "starts": "2035-01-01", "status": "actif"}
        self.post(admin, "/admin/abonnements", data)
        ident, ends = self.sql("SELECT id,ends FROM subscriptions WHERE plan_id=?", (plan,))[0]
        self.assertEqual(ends, "2035-01-10")
        self.assertIn("déjà un abonnement", self.text(self.post(admin, "/admin/abonnements", data)))
        self.post(admin, f"/admin/abonnements/{ident}/supprimer")
        self.post(admin, f"/admin/formules/{plan}/supprimer")
        self.assertFalse(self.sql("SELECT 1 FROM plans WHERE id=?", (plan,)))


class IntegrityTests(Base):
    def test_archive_refused_with_upcoming_sessions(self):
        admin = self.login(ADMIN)
        r = self.post(admin, "/gestion/activites/1/archiver")
        self.assertIn("séances à venir", self.text(r))
        self.assertEqual(self.sql("SELECT archived FROM activities WHERE id=1")[0][0], 0)

    def test_edit_form_keeps_suspended_member_and_archived_plan(self):
        self.sql("UPDATE people SET status='suspendu' WHERE id=2")
        self.sql("UPDATE plans SET archived=1 WHERE name='Confort'")
        sub = self.sql("SELECT id,plan_id FROM subscriptions WHERE person_id=2")[0]
        page = self.text(self.login(ADMIN).get(f"/admin/abonnements?edit={sub[0]}"))
        self.assertRegex(page, r'value="2" selected')
        self.assertRegex(page, rf'value="{sub[1]}" selected')


class EasyLoginTests(Base):
    easy = True

    def enter(self, **data):
        client = self.app.test_client()
        return client, self.post(client, "/entrer", data)

    def test_name_only_then_book(self):
        client, r = self.enter(name="Anas")
        self.assertIn("Bonjour Anas", self.text(r))
        self.assertIn("Réservation confirmée", self.text(self.post(client, f"/seances/{self.new_session()}/reserver")))
        self.enter(name="anas")
        self.assertEqual(self.sql("SELECT count(*) FROM people WHERE name='Anas'")[0][0], 1)
        self.assertEqual(client.get("/admin").status_code, 403)
        self.assertEqual(client.get("/compte").status_code, 200)
        self.assertIn("Profil enregistré", self.text(self.post(client, "/compte", {"name": "Anas B"})))

    def test_protected_account_not_opened_by_name(self):
        client, _ = self.enter(name="Admin Démo")
        self.assertEqual(client.get("/admin").status_code, 403)

    def test_role_buttons_and_empty_name(self):
        self.assertEqual(self.enter(role="admin")[0].get("/admin").status_code, 200)
        self.assertEqual(self.enter(role="coach")[0].get("/gestion/coach").status_code, 200)
        self.assertIn("Bonjour Invité", self.text(self.enter(name="   ")[1]))
        self.assertIn("Votre prénom", self.text(self.app.test_client().get("/connexion")))


class DisabledEasyLoginTests(Base):
    def test_route_absent(self):
        self.assertEqual(self.post(self.app.test_client(), "/entrer", {"role": "admin"}).status_code, 404)


class PageAndWorkoutTests(Base):
    def test_every_page(self):
        public = ["/", "/activites", "/planning", "/planning?view=semaine", "/catalogue", "/contact",
                  "/catalogue?q=curl&niveau=D%C3%A9butant", "/catalogue/4dUn2iv", "/confidentialite",
                  "/connexion", "/inscription"]
        anonymous = self.app.test_client()
        for url in public:
            self.assertEqual(anonymous.get(url).status_code, 200, url)
        sid = self.new_session()
        pages = {
            MEMBER: ["/tableau-de-bord", "/reservations", "/abonnement", "/performances", "/coach", "/compte", "/"],
            COACH: ["/gestion/coach", f"/gestion/seances/{sid}", f"/gestion/seances/{sid}/modifier", "/coach",
                    "/gestion/activites/1", "/gestion/activites/nouvelle", "/planning"],
            ADMIN: PermissionTests.ADMIN_ONLY + PermissionTests.STAFF + [
                "/admin/utilisateurs/1", "/admin/formules?edit=1", "/admin/abonnements?edit=1",
                "/gestion/seances?periode=passees", "/gestion/reservations?statut=confirmee&q=a"],
        }
        for account, urls in pages.items():
            client = self.login(account)
            for url in urls:
                self.assertEqual(client.get(url).status_code, 200, f"{account[0]} {url}")
        self.assertEqual(anonymous.get("/absent").status_code, 404)

    def test_workouts(self):
        client = self.login()
        headers = {"X-CSRF-Token": self.token(client)}
        good = {"exercise": "squat", "reps": 8, "good": 6, "seconds": 40}
        self.assertEqual(client.post("/api/workouts", json=good, headers=headers).status_code, 201)
        for bad in ({"reps": 0}, {"good": 9}, {"reps": "8"}, {"exercise": "x"}):
            r = client.post("/api/workouts", json=dict(good, **bad), headers=headers)
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(client.post("/api/workouts", json=good).status_code, 400)
        self.assertIn("75 %", self.text(client.get("/performances")))


class MigrationTests(unittest.TestCase):
    def test_legacy_database_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.sqlite"
            con = sqlite3.connect(path)
            for statement in db.BASE_TABLES:
                con.execute(statement)
            con.executescript("""
              INSERT INTO people VALUES(1,'Alex Martin','adherent'),(3,'Nina Bernard','coach'),
                (4,'Yassine Amrani','responsable'),(9,'Personne Réelle','adherent');
              INSERT INTO activities VALUES(1,'Mon cours','Débutant',30,0);
              INSERT INTO sessions VALUES(7,1,3,'2020-01-01T09:00',5,'S1',0);
              INSERT INTO memberships VALUES(1,'Confort','2026-01-01','2027-06-01');
              INSERT INTO bookings VALUES(1,7,'confirmee');""")
            con.close()
            db.initialize(path, demo=True)
            db.initialize(path, demo=True)  # idempotent
            with db.connect(path) as con:
                value = lambda sql: [tuple(r) for r in con.execute(sql)]
                self.assertEqual(value("SELECT person_id,session_id,status FROM bookings"), [(1, 7, "confirmee")])
                self.assertEqual(value("SELECT name FROM activities"), [("Mon cours",)])
                self.assertEqual(value("SELECT role FROM people WHERE id=4"), [("admin",)])
                self.assertEqual(value("SELECT count(*) FROM subscriptions"), [(1,)])
                self.assertEqual(value("SELECT email FROM people WHERE id=9"), [(None,)])
                self.assertEqual(value("PRAGMA integrity_check"), [("ok",)])
            self.assertEqual(len(list((Path(folder) / "backups").glob("*.sqlite"))), 1)


if __name__ == "__main__":
    unittest.main()
