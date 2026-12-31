import { configs, measure, Counter } from "./metrics.mjs";

const $ = id => document.getElementById(id);
const video = $("video"), canvas = $("overlay"), ctx = canvas.getContext("2d");
const CDN = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21";
const MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";
const EDGES = [[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],[23,25],[25,27],[24,26],[26,28]];

const counter = new Counter($("exercise").value);
let stream = null, landmarker = null, running = false, starting = false, generation = 0;
let frame = 0, lastTime = -1, elapsed = 0, tick = 0, saved = false, spoken = 0, announced = false;

function chip(id, text, tone) {
  const node = $(id);
  if (node.textContent === text) return;
  node.textContent = text;
  node.className = "badge " + tone;
}
function feedback(message, state = "unknown") {
  if ($("feedback").textContent !== message) $("feedback").textContent = message;
  $("feedback").dataset.state = state;
}
function say(text) {
  if (!$("voice").checked || !window.speechSynthesis) return;
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "fr-FR";
  speechSynthesis.speak(utterance);
}
const clock = ms => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;

function render() {
  $("reps").textContent = counter.reps;
  $("good").textContent = counter.good;
  $("partial").textContent = counter.partial;
  $("quality").textContent = counter.quality === null ? "—" : counter.quality + " %";
  $("time").textContent = clock(elapsed);
  const target = Math.max(1, Number($("target").value) || 10);
  $("goal").max = target;
  $("goal").value = counter.reps;
  $("save").disabled = saved || counter.reps === 0;
}
function reset() {
  counter.reset($("exercise").value);
  elapsed = 0; saved = false; spoken = 0; announced = false;
  $("angle").textContent = "—";
  $("range").value = 0;
  $("saved").textContent = "";
  $("hint").textContent = configs[$("exercise").value].hint;
  render();
}

function draw(points) {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!points) return;
  const visible = p => p && (p.visibility ?? 0) >= 0.55;
  const size = Math.max(3, canvas.width / 200);
  ctx.strokeStyle = "#2dd4bf"; ctx.lineWidth = size; ctx.fillStyle = "#f5a524";
  for (const [a, b] of EDGES) {
    if (!visible(points[a]) || !visible(points[b])) continue;
    ctx.beginPath();
    ctx.moveTo(points[a].x * canvas.width, points[a].y * canvas.height);
    ctx.lineTo(points[b].x * canvas.width, points[b].y * canvas.height);
    ctx.stroke();
  }
  for (const i of new Set(EDGES.flat())) {
    if (!visible(points[i])) continue;
    ctx.beginPath();
    ctx.arc(points[i].x * canvas.width, points[i].y * canvas.height, size * 1.2, 0, Math.PI * 2);
    ctx.fill();
  }
}

function stop() {
  generation++; running = false; starting = false;
  cancelAnimationFrame(frame);
  stream?.getTracks().forEach(t => t.stop());
  stream = null;
  video.srcObject = null;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  $("camera").classList.remove("live");
  $("start").disabled = false; $("stop").disabled = true; $("exercise").disabled = false;
  chip("chip-camera", "Caméra : éteinte", "neutral");
  chip("chip-pose", "Personne : non détectée", "neutral");
}

function analyse() {
  if (!running) return;
  try {
    if (video.readyState >= 2 && video.currentTime !== lastTime) {
      lastTime = video.currentTime;
      if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
        canvas.width = video.videoWidth; canvas.height = video.videoHeight;
      }
      const now = performance.now();
      const points = landmarker.detectForVideo(video, now).landmarks?.[0];
      draw(points);
      chip("chip-pose", points ? "Personne : détectée" : "Personne : non détectée", points ? "ok" : "warn");
      const before = counter.reps + counter.partial;
      const result = counter.update(measure(points, $("exercise").value, canvas.width, canvas.height), now);
      // La durée ne court que lorsqu'une personne est visible.
      if (points && tick) elapsed += Math.min(now - tick, 500);
      tick = now;
      feedback(result.message, result.state);
      $("angle").textContent = result.angle === undefined ? "—" : result.angle + "°";
      $("range").value = Math.round(result.progress * 100);
      if (counter.reps + counter.partial !== before) {
        saved = false;
        say(counter.reps !== spoken ? String(counter.reps) : "Amplitude insuffisante");
        spoken = counter.reps;
      }
      if (!announced && counter.reps >= Number($("target").value)) {
        announced = true;
        $("saved").textContent = "Objectif atteint ! Pensez à enregistrer votre série.";
        say("Objectif atteint");
      }
      render();
    }
    frame = requestAnimationFrame(analyse);
  } catch (e) {
    running = false;
    $("start").disabled = false;
    chip("chip-model", "Modèle : erreur", "bad");
    feedback("Analyse interrompue : " + e.message, "warn");
  }
}

async function loadModel() {
  let vision, base = CDN, model = MODEL_URL;
  const local = await fetch("/static/vision/VERSION.txt").catch(() => null);
  if (local?.ok) {
    base = "/static/vision";
    model = base + "/pose_landmarker_lite.task";
  }
  vision = await import(base + "/vision_bundle.mjs");
  const files = await vision.FilesetResolver.forVisionTasks(base + "/wasm");
  const options = delegate => ({
    baseOptions: { modelAssetPath: model, delegate }, runningMode: "VIDEO", numPoses: 1,
    minPoseDetectionConfidence: 0.55, minPosePresenceConfidence: 0.55, minTrackingConfidence: 0.55
  });
  try {
    return await vision.PoseLandmarker.createFromOptions(files, options("GPU"));
  } catch {
    return await vision.PoseLandmarker.createFromOptions(files, options("CPU"));
  }
}

function cameraError(e) {
  if (e.name === "NotAllowedError") return "Accès refusé. Autorisez la caméra dans les paramètres du site.";
  if (e.name === "NotFoundError") return "Aucune caméra détectée. Branchez une webcam puis réessayez.";
  if (e.name === "NotReadableError") return "Caméra occupée. Fermez les autres applications qui l’utilisent.";
  return "Erreur caméra : " + (e.message || e.name);
}

async function start() {
  if (starting || running) return;
  const current = ++generation;
  starting = true;
  $("start").disabled = true;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("ouvrez la page sur http://127.0.0.1 ou en HTTPS.");
    if (!stream) {
      feedback("Autorisez l’accès à la caméra…");
      const acquired = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } }, audio: false
      });
      if (current !== generation) { acquired.getTracks().forEach(t => t.stop()); return; }
      stream = acquired;
      video.srcObject = stream;
      await video.play();
    }
    if (current !== generation) return;
    $("camera").classList.add("live");
    chip("chip-camera", "Caméra : active", "ok");
    $("stop").disabled = false;
    $("exercise").disabled = true;
  } catch (e) {
    if (current === generation) { stop(); chip("chip-camera", "Caméra : erreur", "bad"); feedback(cameraError(e), "warn"); }
    return;
  }
  try {
    if (!landmarker) {
      chip("chip-model", "Modèle : chargement…", "warn");
      feedback("Chargement du modèle d’analyse…");
      const loaded = await loadModel();
      if (current !== generation) { loaded.close(); return; }
      landmarker = loaded;
    }
    if (current !== generation) return;
    chip("chip-model", "Modèle : prêt", "ok");
    lastTime = -1; tick = 0; running = true;
    counter.restart();
    feedback("Analyse active. Placez-vous de profil.");
    frame = requestAnimationFrame(analyse);
  } catch (e) {
    if (current === generation) {
      chip("chip-model", "Modèle : indisponible", "bad");
      feedback("Modèle indisponible : aucune analyse n’est faite. Vérifiez Internet ou lancez « python download_vision.py ». " + e.message, "warn");
      $("start").disabled = false;
      $("exercise").disabled = false;
    }
  } finally {
    if (current === generation) starting = false;
  }
}

async function save() {
  $("save").disabled = true;
  try {
    const response = await fetch("/api/workouts", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": $("save").dataset.csrf },
      body: JSON.stringify({
        exercise: counter.exercise, reps: counter.reps, good: counter.good,
        seconds: Math.max(1, Math.round(elapsed / 1000))
      })
    });
    const data = await response.json().catch(() => ({ error: "Session expirée : reconnectez-vous." }));
    if (!response.ok) throw new Error(data.error);
    saved = true;
    $("saved").textContent = "✓ " + data.message + " Remettez à zéro pour la série suivante.";
  } catch (e) {
    $("saved").textContent = "Enregistrement impossible : " + e.message;
    render();
  }
}

$("start").onclick = start;
$("stop").onclick = () => { stop(); feedback("Caméra arrêtée."); };
$("reset").onclick = reset;
$("exercise").onchange = reset;
$("target").onchange = () => { announced = false; render(); };
$("save").onclick = save;
$("mirror").onchange = () => $("camera").classList.toggle("mirror", $("mirror").checked);
window.addEventListener("pagehide", stop);
reset();
