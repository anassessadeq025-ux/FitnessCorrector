# Recette

## Vérifié automatiquement
- `python -m unittest` : authentification, rôles, CSRF, réservations et concurrence, CRUD, export, pages, migration.
- `node --test tests/metrics.test.mjs` : compteur de répétitions sur des séquences d'angles synthétiques.

## Vérifié dans Microsoft Edge (30/12/2026)
- Pages des trois rôles en 1366, 820 et 390 px : aucune erreur console ni débordement horizontal.
- Coach visuel avec une caméra factice alimentée par les animations du catalogue (personnages 3D) :
  détection de pose et comptage du squat fonctionnels ; enregistrement de la série ; refus caméra et modèle absent signalés.
- Curl : détection de la pose, mais aucune répétition comptée sur l'animation de face (poignet mal placé par le modèle).
- Pompes : seul le refus en position debout a été observé.

## À faire avant la soutenance, avec une vraie webcam
- [ ] Squat de profil : 5 répétitions, comparer au comptage.
- [ ] Curl de profil : 5 répétitions.
- [ ] Pompes de profil, caméra au sol : 5 répétitions.
- [ ] Vérifier les messages de correction (buste incliné, coude écarté, hanches non alignées).
