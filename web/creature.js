// Jellivo's creature: a small jellyfish made of light. assistant/creature.py draws the same one on the desktop, so change both.
// It is all lines and gradients: no pictures and no video. When nothing moves any more, nobody draws it.
const RIBBONS = 7, JOINTS = 9, LINK = 7.4, REACH = 118; // how far it glows around its middle, at its normal size
const VIOLET = [150, 108, 255], BLUE = [47, 155, 255];
const MOODS = { // how it leans, how fast and how far its ribbons sway
  rest: [0, 2.2, 0.32], listening: [0.1, 5, 0.42], thinking: [0, 4.2, 0.5], working: [0, 3.4, 0.3], typing: [0.14, 3, 0.22],
  speaking: [-0.04, 3.2, 0.4], unsure: [0.36, 2, 0.34], done: [0, 5, 0.5], waiting: [0, 0, 0.14], sleep: [0, 0, 0.12],
};
const near = (now, goal, speed, time) => now + (goal - now) * (1 - Math.exp(-speed * time));
const limit = (v, most) => Math.max(-most, Math.min(most, v));
const tint = (c, a) => `rgb(${c[0]} ${c[1]} ${c[2]} / ${a})`;

export class Creature {
  constructor(x = 0, y = 0) {
    Object.assign(this, { x, y, goal: [x, y], look: [0, 0], vx: 0, vy: 0, tilt: 0, squash: 0, wave: 0, loud: 0, swirl: 0, joy: 0, time: 1, since: 0, stroke: 0, mood: 'rest', sparks: [] });
    this.ribbons = Array.from({ length: RIBBONS }, (_, i) => Array.from({ length: JOINTS }, (_, j) => [x + (i - 3) * 11.5, y + 14 + j * LINK]));
  }
  be(mood) {
    if (mood === this.mood) return;
    this.mood = mood; this.since = 0;
    if (mood === 'done') for (let i = 0; i < 14; i++) this.spark(Math.cos(i * 0.449) * (70 + 25 * (i % 3)), Math.sin(i * 0.449) * (70 + 25 * (i % 3)), 0.9, 34);
  }
  spark(vx, vy, life, away = 0) {
    const far = Math.hypot(vx, vy) || 1;
    if (this.sparks.length < 40) this.sparks.push({ x: this.x + vx / far * away, y: this.y + vy / far * away, vx, vy, life, all: life, blue: this.sparks.length % 2 });
  }
  get speed() { return Math.hypot(this.vx, this.vy); }
  get still() { return (this.mood === 'sleep' || this.mood === 'waiting') && this.since > 1.6 && this.speed < 2 && !this.sparks.length; }

  step(time) {
    time = Math.min(time, 0.05); this.time += time; this.since += time;
    const [lean, pace, sway] = MOODS[this.mood], awake = this.mood !== 'sleep' && this.mood !== 'waiting', t = this.time;
    this.wave = near(this.wave, this.mood === 'listening' || this.mood === 'speaking' ? this.loud : 0, this.loud > this.wave ? 18 : 7, time);
    this.swirl = near(this.swirl, this.mood === 'thinking' ? 1 : 0, 5, time);
    // It swims: every stroke of the bell pushes it on.
    const float = awake ? Math.sin(t * 1.4) * 4 : 0, hop = this.mood === 'done' ? Math.abs(Math.sin(this.since * 5.4)) * 40 * Math.max(0, 1 - this.since / 1.4) : 0;
    const dx = this.goal[0] - this.x, dy = this.goal[1] + float - hop - this.y, stroke = 1 + 0.45 * Math.sin(this.stroke * 2);
    this.vx += (dx * 62 * stroke - this.vx * 13) * time; this.vy += (dy * 62 * stroke - this.vy * 13) * time;
    const fast = Math.max(1, this.speed / 2600); this.vx /= fast; this.vy /= fast;
    this.x += this.vx * time; this.y += this.vy * time; this.stroke += time * (1.2 + Math.min(9, this.speed / 90));
    this.tilt = near(this.tilt, lean + limit(this.vx / 900, 0.75) + (this.mood === 'thinking' ? Math.sin(t * 2) * 0.1 : awake ? Math.sin(t * 0.8) * 0.05 : 0), 8, time);
    this.squash = near(this.squash, (awake ? Math.sin(t * 2.4) * 0.035 : 0.05) + Math.min(0.2, this.speed / 2600) * Math.sin(this.stroke * 2) + this.wave * 0.16 * Math.sin(t * 13) + hop * 0.0015, 16, time);
    if (this.speed > 260 && Math.random() < time * 34) this.spark(-this.vx * 0.05 + (Math.random() - 0.5) * 30, -this.vy * 0.05 + 20, 0.6, 20);
    for (const s of this.sparks) { s.x += s.vx * time; s.y += s.vy * time; s.life -= time; }
    this.sparks = this.sparks.filter((s) => s.life > 0);
    const cos = Math.cos(this.tilt), sin = Math.sin(this.tilt), wide = 1 + this.squash, high = 1 - this.squash;
    this.ribbons.forEach((ribbon, i) => {
      const ax = (i - 3) * 11.5 * wide, ay = 13 * high;
      let [px, py] = ribbon[0] = [this.x + ax * cos - ay * sin, this.y + ax * sin + ay * cos];
      const link = LINK * (0.8 + 0.16 * ((i * 2) % 4));
      for (let j = 1; j < JOINTS; j++) {
        const p = ribbon[j];
        const bend = (sway + this.wave * 0.55) * (0.5 + j * 0.09) * Math.sin(t * pace * (1 + this.wave) + i * 0.8 - j * 0.55) + (i - 3) * 0.05 - this.tilt * 0.35
          + this.swirl * j * 0.16 * Math.sin(t * 2.6 + i * 0.9);
        p[0] = near(p[0], px + link * Math.sin(bend), 30 - j * 1.7, time); p[1] = near(p[1], py + link * Math.cos(bend), 30 - j * 1.7, time);
        const far = Math.hypot(p[0] - px, p[1] - py), most = link * 1.12;
        if (far > most) { p[0] = px + (p[0] - px) * most / far; p[1] = py + (p[1] - py) * most / far; }
        [px, py] = p;
      }
    });
  }

  draw(c) {
    const { x, y, time: t, mood, wave, swirl } = this, asleep = mood === 'sleep', bright = asleep ? 0.55 : 1;
    glow(c, x, y, REACH * (0.92 + wave * 0.16), [104, 92, 255], (0.36 + 0.2 * wave + 0.12 * swirl) * bright);
    if (mood === 'listening' || wave > 0.05) for (let i = 0; i < 3; i++) { // your voice arriving
      const far = (t * 0.6 + i / 3) % 1;
      c.strokeStyle = tint([120, 170, 255], (1 - far) * (0.14 + 0.55 * Math.min(1, wave * 1.6))); c.lineWidth = 1.8;
      c.beginPath(); c.arc(x, y, 54 + far * (30 + 34 * Math.min(1, wave)), 0, 7); c.stroke();
    }
    this.orbit(c, false);
    for (const s of this.sparks) star(c, s.x, s.y, 4.6 * s.life / s.all + 0.6, tint(s.blue ? [120, 200, 255] : [205, 170, 255], s.life / s.all));
    this.ribbons.forEach((ribbon, i) => {
      const [ax, ay] = ribbon[0], [ex, ey] = ribbon[JOINTS - 1], fade = c.createLinearGradient(ax, ay, ex, ey), colour = i % 2 ? BLUE : VIOLET;
      fade.addColorStop(0, tint(colour, 0.95 * bright)); fade.addColorStop(1, tint(i % 2 ? [120, 220, 255] : [190, 160, 255], 0.35 * bright));
      c.fillStyle = fade; ribbonPath(c, ribbon, i % 2 ? 2 : 3); c.fill();
    });
    c.save(); c.translate(x, y); c.rotate(this.tilt); c.scale(1 + this.squash, 1 - this.squash);
    const skin = c.createLinearGradient(-40, -46, 40, 26);
    skin.addColorStop(0, '#c3aaff'); skin.addColorStop(0.48, '#7c5cff'); skin.addColorStop(1, '#2f9bff');
    c.globalAlpha = asleep ? 0.8 : 0.96; c.fillStyle = skin; c.beginPath(); c.moveTo(-46, 14); c.bezierCurveTo(-50, -62, 50, -62, 46, 14);
    for (let i = 0; i < 5; i++) { const u = 46 - i * 18.4; c.quadraticCurveTo(u - 9.2, 25 + Math.sin(t * (asleep ? 0 : 4) + i) * 3, u - 18.4, 14); }
    c.fill(); c.globalAlpha = 1;
    c.strokeStyle = 'rgb(255 255 255 / .38)'; c.lineWidth = 1.4; c.beginPath(); c.moveTo(-44.5, 8); c.bezierCurveTo(-47, -59, 47, -59, 44.5, 8); c.stroke();
    glow(c, 0, -26, 24 + 5 * Math.sin(t * 2.4), [255, 240, 255], (0.4 + 0.3 * swirl + 0.3 * wave) * bright); // the star that it is named after
    star(c, 0, -27, 6.5 + 2 * swirl + 2 * wave, `rgb(255 255 255 / ${0.92 * bright})`);
    c.fillStyle = 'rgb(255 255 255 / .34)'; c.beginPath(); c.ellipse(-22, -27, 10, 5, -0.7, 0, 7); c.fill();
    this.face(c); c.restore();
    this.orbit(c, true);
    if (mood === 'unsure') question(c, x + 40, y - 62 + Math.sin(t * 3) * 3, Math.min(1, this.since * 3));
  }

  face(c) {
    const { mood, time: t, wave } = this, far = Math.hypot(...this.look) || 1, near_ = Math.min(1, far / 40);
    const lx = this.look[0] / far * 3 * near_, ly = this.look[1] / far * 3.4 * near_ - (mood === 'thinking' ? 2.6 : 0);
    c.lineCap = 'round'; c.strokeStyle = '#fff'; c.lineWidth = 3;
    const shut = mood === 'done' ? 1 : mood === 'sleep' ? -1 : 0, blink = t % 3.7 < 0.14 ? 0.12 : 1, big = mood === 'listening' ? 1.12 : 1;
    for (const e of [-15, 15]) {
      if (shut) { c.beginPath(); shut > 0 ? c.arc(e, -1, 6, 3.5, 5.9) : c.arc(e, -6, 6, 0.4, 2.74); c.stroke(); continue; }
      const h = 9 * blink * big * (mood === 'unsure' && e > 0 ? 1.16 : 1);
      c.fillStyle = '#fff'; c.beginPath(); c.ellipse(e, -4, 7 * big, h, 0, 0, 7); c.fill();
      if (blink === 1) {
        c.fillStyle = '#1d1446'; c.beginPath(); c.arc(e + lx, -4 + ly, 4, 0, 7); c.fill();
        c.fillStyle = '#fff'; c.beginPath(); c.arc(e + lx + 1.4, -5.6 + ly, 1.3, 0, 7); c.fill();
      }
    }
    c.lineWidth = 2.2; c.beginPath();
    if (mood === 'unsure') c.arc(0, 10, 2.6, 0, 7);
    else if (mood === 'speaking' && wave > 0.08) { c.fillStyle = '#1d1446'; c.ellipse(0, 9, 4.4, 1.4 + 5 * Math.min(1, wave), 0, 0, 7); c.fill(); }
    else if (mood === 'sleep') { c.moveTo(-2.5, 9); c.lineTo(2.5, 9); }
    else c.arc(0, 5, mood === 'done' ? 6 : 5, 0.4, 2.74);
    c.stroke();
  }
  orbit(c, front) { // the sparks that circle it while it thinks
    if (this.swirl < 0.03) return;
    for (let i = 0; i < 6; i++) {
      const a = this.time * 2.4 + i * Math.PI / 3;
      if (Math.sin(a) > 0 === front) star(c, this.x + Math.cos(a) * 72, this.y - 4 + Math.sin(a) * 22, (3.4 + 1.6 * Math.sin(a)) * this.swirl, tint(i % 2 ? [120, 210, 255] : [205, 170, 255], 0.55 + 0.4 * Math.sin(a) * (front ? 1 : -0.2)));
    }
  }
}

function glow(c, x, y, r, colour, strength) {
  const light = c.createRadialGradient(x, y, 0, x, y, r);
  light.addColorStop(0, tint(colour, strength)); light.addColorStop(0.5, tint(colour, strength * 0.4)); light.addColorStop(1, tint(colour, 0));
  c.fillStyle = light; c.beginPath(); c.arc(x, y, r, 0, 7); c.fill();
}
function star(c, x, y, r, colour) {
  c.fillStyle = colour; c.beginPath();
  for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4, far = i % 2 ? r * 0.36 : r; c.lineTo(x + Math.sin(a) * far, y - Math.cos(a) * far); }
  c.closePath(); c.fill();
}
function ribbonPath(c, points, thick) { // it gets thinner towards the end
  const left = [], right = [];
  for (let j = 0; j < points.length; j++) {
    const [x, y] = points[j], [ax, ay] = points[Math.max(0, j - 1)], [bx, by] = points[Math.min(points.length - 1, j + 1)];
    const far = Math.hypot(bx - ax, by - ay) || 1, w = thick * (1 - 0.72 * j / (points.length - 1));
    left.push([x + (by - ay) / far * w, y - (bx - ax) / far * w]); right.unshift([x - (by - ay) / far * w, y + (bx - ax) / far * w]);
  }
  const round = [...left, ...right];
  c.beginPath(); c.moveTo((round.at(-1)[0] + round[0][0]) / 2, (round.at(-1)[1] + round[0][1]) / 2);
  round.forEach(([x, y], i) => { const [nx, ny] = round[(i + 1) % round.length]; c.quadraticCurveTo(x, y, (x + nx) / 2, (y + ny) / 2); });
}
function question(c, x, y, strength) {
  c.save(); c.globalAlpha = strength; c.lineCap = 'round'; c.strokeStyle = '#d9ccff'; c.lineWidth = 4; c.shadowColor = '#8a6bff'; c.shadowBlur = 10;
  c.beginPath(); c.arc(x, y - 6, 7, -2.9, 1.1); c.quadraticCurveTo(x, y + 3, x, y + 7); c.stroke();
  c.beginPath(); c.arc(x, y + 14.5, 0.6, 0, 7); c.stroke(); c.restore();
}
// The ring that it draws around what Jellivo is clicking. t: seconds since it began. Says whether there is still something to see.
export function ring(c, [left, top, right, bottom], t) {
  const gone = Math.max(0, (t - 0.75) / 0.35), drawn = Math.min(1, t / 0.32);
  if (gone >= 1) return false;
  const pad = 7, x = left - pad, y = top - pad, w = right - left + 2 * pad, h = bottom - top + 2 * pad, r = Math.min(14, h / 2, w / 2), all = 2 * (w + h) - 8 * r + 2 * Math.PI * r;
  c.save(); c.globalAlpha = 1 - gone; c.lineCap = 'round';
  for (const [width, colour] of [[9, 'rgb(110 92 255 / .28)'], [3, '#8f7bff']]) {
    c.strokeStyle = colour; c.lineWidth = width; c.setLineDash([all * drawn, all]); c.beginPath(); c.roundRect(x, y, w, h, r); c.stroke();
  }
  c.restore();
  return true;
}
