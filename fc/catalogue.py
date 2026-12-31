"""Catalogue d'exercices : données ExerciseDB + traductions françaises."""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MUSCLES = {
    "calves": "Mollets", "glutes": "Fessiers", "delts": "Épaules", "forearms": "Avant-bras",
    "pectorals": "Pectoraux", "biceps": "Biceps", "triceps": "Triceps", "abs": "Abdominaux",
    "lats": "Grand dorsal", "upper back": "Haut du dos", "spine": "Lombaires",
}
EQUIPMENTS = {
    "sled machine": "Presse (chariot)", "dumbbell": "Haltères", "barbell": "Barre", "cable": "Poulie",
    "kettlebell": "Kettlebell", "body weight": "Poids du corps", "smith machine": "Smith machine",
    "weighted": "Lest", "leverage machine": "Machine à leviers", "assisted": "Avec assistance",
}


@lru_cache(maxsize=1)
def load_exercises():
    source = ROOT / "data" / "clean" / "exercises.json"
    overlay = ROOT / "data" / "catalogue_fr.json"
    if not source.exists():
        return []
    french = json.loads(overlay.read_text(encoding="utf-8")) if overlay.exists() else {}
    rows = []
    for item in json.loads(source.read_text(encoding="utf-8")):
        fr = french.get(item["id"], {})
        rows.append({
            "id": item["id"],
            "nom": fr.get("nom") or item["name"],
            "original": item["name"],
            "description": fr.get("description", ""),
            "niveau": fr.get("niveau", "Intermédiaire"),
            "coach": fr.get("coach", ""),
            "muscles": [MUSCLES.get(m, m) for m in item["targetMuscles"]],
            "secondaires": [MUSCLES.get(m, m) for m in item["secondaryMuscles"]],
            "materiel": [EQUIPMENTS.get(m, m) for m in item["equipments"]],
            "etapes": fr.get("etapes") or item["instructions"],
            "gif": item.get("gif", ""),
        })
    return sorted(rows, key=lambda row: row["nom"].lower())


def filter_exercises(rows, q="", muscle="", niveau="", materiel=""):
    needle = q.casefold()
    return [
        r for r in rows
        if (not needle or needle in f"{r['nom']} {r['original']} {r['description']}".casefold())
        and (not muscle or muscle in r["muscles"])
        and (not niveau or niveau == r["niveau"])
        and (not materiel or materiel in r["materiel"])
    ]
