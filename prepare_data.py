"""Prepare the supplied ExerciseDB sample without modifying the archive."""
import csv
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
DEFAULT_ARCHIVE = Path.home() / "Downloads" / "archive (3).zip"


def prepare(archive=DEFAULT_ARCHIVE):
    clean = ROOT / "data" / "clean"
    images = ROOT / "static" / "exercises"
    clean.mkdir(parents=True, exist_ok=True)
    images.mkdir(parents=True, exist_ok=True)
    prefix = "exercisedb_v1_sample/"
    report = {"input_rows": 0, "accepted": 0, "duplicates": 0, "invalid": 0, "missing_gifs": []}
    rows, seen = [], set()
    with ZipFile(archive) as z:
        raw = json.loads(z.read(prefix + "exercises.json"))
        report["input_rows"] = len(raw)
        for item in raw:
            ident = str(item.get("exerciseId", "")).strip()
            name = str(item.get("name", "")).strip()
            if not ident.isalnum() or not name:
                report["invalid"] += 1
                continue
            if ident in seen:
                report["duplicates"] += 1
                continue
            seen.add(ident)
            row = {"id": ident, "name": name}
            for key in ("targetMuscles", "bodyParts", "equipments", "secondaryMuscles", "instructions"):
                values = item.get(key) or []
                row[key] = list(dict.fromkeys(str(v).strip() for v in values if str(v).strip()))
            gif = prefix + "gifs_360x360/" + ident + ".gif"
            if gif in z.namelist():
                (images / (ident + ".gif")).write_bytes(z.read(gif))
                row["gif"] = ident + ".gif"
            else:
                row["gif"] = ""
                report["missing_gifs"].append(ident)
            rows.append(row)
    report["accepted"] = len(rows)
    (clean / "exercises.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (clean / "quality_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with (clean / "exercises.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "name", "targetMuscles", "bodyParts", "equipments", "secondaryMuscles", "instructions", "gif"])
        writer.writeheader()
        for row in rows:
            writer.writerow({k: " | ".join(v) if isinstance(v, list) else v for k, v in row.items()})
    return report


if __name__ == "__main__":
    import sys
    print(prepare(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_ARCHIVE))
