"""Download MediaPipe runtime assets for local use."""
import io, json, tarfile, urllib.request
from pathlib import Path
root=Path(__file__).resolve().parent / "static" / "vision"
root.mkdir(parents=True, exist_ok=True)
def fetch(url):
    with urllib.request.urlopen(url, timeout=90) as r:
        return r.read()
meta=json.loads(fetch("https://registry.npmjs.org/@mediapipe%2ftasks-vision/0.10.21"))
print("MediaPipe",meta["version"],flush=True)
with tarfile.open(fileobj=io.BytesIO(fetch(meta["dist"]["tarball"])),mode="r:gz") as tar:
    for member in tar.getmembers():
        name=member.name.removeprefix("package/")
        if name=="vision_bundle.mjs" or (name.startswith("wasm/") and member.isfile()):
            out=root / name
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(tar.extractfile(member).read())
(root / "pose_landmarker_lite.task").write_bytes(fetch("https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"))
(root / "VERSION.txt").write_text(meta["version"])
print("Assets ready")
