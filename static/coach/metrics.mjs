// Analyse géométrique 2D (en pixels), prévue pour une vue de profil.
export function angle(a, b, c) {
  const u = [a.x - b.x, a.y - b.y], v = [c.x - b.x, c.y - b.y];
  const d = Math.hypot(...u) * Math.hypot(...v);
  if (d < 1e-8) return null;
  return Math.acos(Math.max(-1, Math.min(1, (u[0] * v[0] + u[1] * v[1]) / d))) * 180 / Math.PI;
}

// Inclinaison d'un segment par rapport à la verticale : 0° debout, 90° à l'horizontale.
export function tilt(a, b) {
  return Math.atan2(Math.abs(a.x - b.x), Math.abs(a.y - b.y)) * 180 / Math.PI;
}

export const configs = {
  squat: { label: "Squat", high: 155, low: 110, points: [11, 23, 25, 27],
    hint: "Placez-vous de profil, de la tête aux pieds. Descendez jusqu’à fléchir nettement les genoux, puis remontez." },
  curl: { label: "Curl biceps", high: 150, low: 65, points: [11, 13, 15],
    hint: "De profil, bras et poignet visibles. Partez bras tendu, montez la charge en gardant le coude près du corps." },
  pushup: { label: "Pompes", high: 155, low: 100, points: [11, 13, 15, 23, 27],
    hint: "Caméra de profil au niveau du sol, corps entier visible. Corps gainé et aligné." }
};

export const MIN_VISIBILITY = 0.55;
export const MIN_REP_MS = 600;
const LOST_FRAMES = 8;

export function measure(landmarks, exercise, width, height) {
  const cfg = configs[exercise];
  if (!cfg || !landmarks) return null;
  // Côté gauche (indices impairs) ou droit : le mieux visible est retenu.
  const sides = [0, 1].map(side => {
    const raw = cfg.points.map(i => landmarks[i + side]);
    return {
      confidence: Math.min(...raw.map(p => p?.visibility ?? 0)),
      points: raw.map(p => p ? { x: p.x * width, y: p.y * height } : null)
    };
  }).sort((a, b) => b.confidence - a.confidence);
  const { confidence, points: p } = sides[0];
  if (confidence < MIN_VISIBILITY || p.some(x => !x)) return null;

  let value, warning = "", blocked = false;
  if (exercise === "squat") {
    const [shoulder, hip, knee, ankle] = p;
    value = angle(hip, knee, ankle);
    if (tilt(shoulder, hip) > 50) warning = "Buste trop incliné : redressez la poitrine.";
  } else if (exercise === "curl") {
    const [shoulder, elbow, wrist] = p;
    value = angle(shoulder, elbow, wrist);
    if (tilt(shoulder, elbow) > 35) warning = "Gardez le coude près du corps, sans balancer le bras.";
  } else {
    const [shoulder, elbow, wrist, hip, ankle] = p;
    value = angle(shoulder, elbow, wrist);
    const line = angle(shoulder, hip, ankle);
    if (tilt(shoulder, ankle) < 50) {
      warning = "Mettez-vous en position de pompe (corps proche de l’horizontale).";
      blocked = true;
    } else if (line !== null && line < 155) {
      warning = "Alignez épaules, hanches et chevilles.";
    }
  }
  return value === null ? null : { angle: value, warning, blocked };
}

export class Counter {
  constructor(exercise) { this.reset(exercise); }

  reset(exercise) {
    this.exercise = exercise;
    this.reps = 0;
    this.good = 0;
    this.partial = 0;
    this.last = null;
    this.restart();
  }

  restart() {
    this.phase = "waiting";
    this.samples = [];
    this.smoothed = null;
    this.lost = 0;
    this.lowest = 180;
    this.startedAt = 0;
  }

  get quality() { return this.reps ? Math.round(100 * this.good / this.reps) : null; }

  update(m, now) {
    if (!m) {
      // Une brève perte de détection ne doit pas annuler la répétition en cours.
      if (++this.lost >= LOST_FRAMES) this.restart();
      return { message: "Points du corps insuffisants. Reculez et mettez-vous de profil.", state: "unknown", progress: 0 };
    }
    this.lost = 0;
    if (m.blocked) {
      this.phase = "waiting";
      this.smoothed = null;
      return { message: m.warning, state: "warn", angle: Math.round(m.angle), progress: 0 };
    }
    this.smoothed = this.smoothed === null ? m.angle : 0.55 * this.smoothed + 0.45 * m.angle;
    const a = this.smoothed, c = configs[this.exercise];

    if (this.phase === "waiting" && a >= c.high) this.phase = "up";
    if (this.phase === "up" && a < c.high - 12) {
      this.phase = "moving";
      this.samples = [];
      this.lowest = a;
      this.startedAt = now ?? 0;
      this.last = null;
    }
    if (this.phase === "moving" || this.phase === "bottom") {
      this.samples.push(m.warning);
      this.lowest = Math.min(this.lowest, a);
      if (a <= c.low) this.phase = "bottom";
      if (a >= c.high) {
        if (this.phase === "bottom" && (now === undefined || now - this.startedAt >= MIN_REP_MS)) {
          this.reps++;
          const warnings = this.samples.filter(Boolean);
          const issue = warnings.length > this.samples.length * 0.25;
          if (!issue) this.good++;
          this.last = issue ? { text: "À corriger : " + warnings[0], state: "warn" }
            : { text: "Répétition correcte, bien joué !", state: "ok" };
        } else if (this.phase === "moving" && this.lowest < c.high - 30) {
          this.partial++;
          this.last = { text: "Amplitude insuffisante : répétition non comptée.", state: "warn" };
        }
        this.phase = "up";
      }
    }

    let message = {
      waiting: "Commencez en position haute (membre tendu).",
      up: "Position de départ correcte. Lancez le mouvement.",
      moving: "Continuez jusqu’à l’amplitude cible.",
      bottom: "Amplitude atteinte, revenez en position haute."
    }[this.phase];
    let state = this.phase === "waiting" ? "unknown" : "ok";
    if (this.phase === "up" && this.last) ({ text: message, state } = this.last);
    if (m.warning) { message = m.warning; state = "warn"; }
    const progress = Math.max(0, Math.min(1, (c.high - a) / (c.high - c.low)));
    return { message, state, angle: Math.round(a), progress };
  }
}
