# Conception

## Architecture
Navigateur (HTML/Jinja, CSS, JavaScript) → Flask (blueprints public, auth, member, staff, admin) → SQLite.
La vision s'exécute dans le navigateur avec MediaPipe Tasks Vision 0.10.21 ; le serveur ne reçoit que des compteurs.

Le cahier des charges mentionne React, FastAPI, SQLAlchemy et OpenCV : le prototype conserve Flask et `sqlite3`
et utilise MediaPipe. Cet écart est à faire valider par l'encadrante.

## Modèle (schéma version 1)
- `people` : identité, rôle (`admin`, `coach`, `adherent`), e-mail, mot de passe haché, statut et motif.
- `activities`, `sessions` (coach, début, durée, capacité, salle), `bookings` (clé composée, statut, présence).
- `plans`, `subscriptions` (historique), `workouts`, `audit_log`, `settings`.
- `memberships` : ancienne table conservée, recopiée dans `subscriptions` lors de la migration.

Les anciens rôles « responsable » et « administrateur » sont fusionnés en `admin`.

## Règles
- Réservation : compte adhérent connecté, abonnement actif aujourd'hui et à la date de la séance, séance future, place libre.
- Transaction `BEGIN IMMEDIATE` : pas de dépassement de capacité.
- Annulation : réservation active, avant le délai paramétré (2 h par défaut) ; le centre peut annuler sans délai.
- Séance : future, capacité 1 à 200, salle obligatoire, pas de chevauchement de coach ou de salle.
- Les éléments ayant un historique sont archivés plutôt que supprimés.

## Sécurité
Avec l'entrée facile (défaut en démonstration), aucun mot de passe n'est demandé, y compris pour le coach et
l'administrateur. Les points ci-dessous s'appliquent pleinement avec `FC_EASY_LOGIN=0`.
Mots de passe hachés (Werkzeug), identité issue du cookie signé, rôle vérifié sur chaque route, jeton CSRF,
verrouillage de 5 minutes après 5 échecs, révocation des sessions à la déconnexion, en-têtes CSP,
export CSV réservé à l'administrateur et protégé contre l'injection de formules.

Non couvert : HTTPS et serveur de production, réinitialisation de mot de passe par e-mail,
verrouillage persistant entre redémarrages, anonymisation automatisée.
