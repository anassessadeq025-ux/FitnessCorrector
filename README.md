# Fitness Corrector

Plateforme web de gestion d'un centre de fitness avec coach visuel (vision par ordinateur).
Projet académique PFA : Flask, Jinja, SQLite, MediaPipe Pose Landmarker dans le navigateur.

## Lancer sous Windows

Double-cliquez sur `run.bat`, ou dans PowerShell depuis ce dossier :

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_vision.py   # une seule fois, avec Internet
.\.venv\Scripts\python.exe app.py
```

Puis ouvrir http://127.0.0.1:5000 (Python 3.10 ou plus). Arrêt : Ctrl+C.

## Entrée facile (activée par défaut)

Sur la page « Entrer », écrivez un prénom : un compte adhérent est créé avec un abonnement actif.
Deux boutons ouvrent l’espace coach ou administrateur, sans mot de passe.
**Toute personne ayant accès à l’application peut donc devenir administrateur.** Pour revenir à la
connexion protégée : `set FC_EASY_LOGIN=0` dans l’invite de commandes, puis `.\run.bat`.

## Comptes de démonstration

| Rôle | E-mail | Mot de passe |
|---|---|---|
| Administrateur | admin@fitness.local | Admin!2026 |
| Administrateur (ancien profil « responsable ») | responsable@fitness.local | Admin!2026 |
| Coach | coach@fitness.local | Coach!2026 |
| Adhérent | membre@fitness.local | Membre!2026 |
| Adhérent | sam@fitness.local | Membre!2026 |

Ces mots de passe sont publics : démonstration locale uniquement.
Pour un usage réel, définir `FC_DEMO=0`, créer un administrateur (`python manage.py create-admin`)
et changer ou suspendre les comptes ci-dessus.

## Rôles

- **Administrateur** : indicateurs, utilisateurs et coachs, activités, séances, réservations, formules, abonnements, export CSV, journal, paramètres.
- **Coach** : ses séances (création, modification, présence), réservations associées, activités (création, modification), adhérents et leurs entraînements.
- **Adhérent** : réservation et annulation, historique, abonnement, profil, catalogue, coach visuel, performances.

## Configuration (variables d'environnement)

| Variable | Effet | Défaut |
|---|---|---|
| `FC_PORT` | Port | 5000 |
| `FC_DATABASE` | Chemin de la base | data/fitness.sqlite |
| `FC_SECRET_KEY` | Clé de session | générée dans data/secret_key |
| `FC_DEMO` | `0` : ni comptes ni séances de démonstration | 1 |
| `FC_EASY_LOGIN` | `0` : connexion par e-mail et mot de passe obligatoire | 1 |
| `FC_HTTPS` | `1` : cookie de session sécurisé (derrière HTTPS) | désactivé |

Avec `FC_DEMO=1`, s'il n'existe plus aucune séance à venir au démarrage, 14 jours de séances sont ajoutés.

## Base de données et sauvegardes

La base est créée ou mise à niveau au démarrage. Avant une évolution de schéma, une copie est placée
dans `data/backups/`. Sauvegarde manuelle : `python manage.py backup`.
Restauration : arrêter l'application, puis recopier la sauvegarde sur `data/fitness.sqlite`.
Autres commandes : `python manage.py migrate`, `create-admin`, `reset-password <e-mail>`.

## Coach visuel

Exercices : squat, curl biceps, pompes. Se placer de **profil**, corps (ou bras) entier visible, bon éclairage.
Les images restent dans le navigateur ; seuls les compteurs sont enregistrés, à la demande.
Sans `static/vision/`, le modèle est chargé depuis Internet.

Limites : angles 2D seulement, seuils non calibrés par un professionnel, une seule personne.
Une vue de face ou un membre masqué fausse la mesure. Voir `docs/recette.md`.

## Tests

```powershell
python -m unittest -v
node --test tests/metrics.test.mjs   # facultatif, nécessite Node.js
```

## Organisation

```
app.py            point d'entrée et configuration
manage.py         commandes d'administration
fc/               base et migrations, sécurité, règles métier, catalogue, routes (fc/views)
templates/        pages (public, auth, member, staff, admin)
static/           style, scripts, coach visuel, GIF, modèle local
data/             base, catalogue préparé et traduit
docs/             conception et recette
prepare_data.py   régénère le catalogue depuis l'archive ExerciseDB d'origine
```
