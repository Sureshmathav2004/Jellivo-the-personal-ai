// Jellivo's creature, or a plain circle instead. It moves only while something is going on, so a window that just waits costs nothing.
import { Creature } from './creature.js?15';
const canvas = document.querySelector('#orb canvas'), paint = canvas.getContext('2d'), calm = matchMedia('(prefers-reduced-motion: reduce)');
const LIGHTS = [['70 120 255', 1, 0, 0.5], ['214 92 255', -0.8, 2.1, 0.55], ['60 224 255', 1.3, 4.2, 0.62], ['112 70 255', -0.5, 5.2, 0.3]]; // colour, pace, where it starts, how far out
const PACE = { ready: 0, listening: 0.7, speaking: 1.1, working: 4.2 };
const SHOWS = { ready: 'rest', working: 'thinking' }, AWAKE_SECONDS = 12;
const creature = new Creature();
let plain = false, brief = '', until = 0, resting = 0, away = false;
let mood = 'ready', loud = 0, wave = 0, pace = 0, turn = 0.6, swirl = 0, last = 0, running = false;

export function be(name) {
  const before = mood; mood = name in PACE ? name : 'ready';
  if (before === 'working' && mood === 'ready') show('done', 1.5);
  wakeUp();
}
export function level(value) { loud = value; if (value >= 0.08 && !running) wakeUp(); }
export function show(name, seconds) { brief = name; until = performance.now() + seconds * 1000; wakeUp(); } // for a moment, whatever else is going on
export function use(circle) { plain = circle; canvas.parentElement.classList.toggle('creature', !plain); fit(); wakeUp(); draw(); }
export function leave(gone) { away = gone; canvas.parentElement.classList.toggle('away', gone && !plain); wakeUp(); } // it is out on the desktop

function wakeUp() {
  resting = 0;
  if (running) return;
  running = true; last = performance.now(); requestAnimationFrame(step);
}
function step(now) {
  if (now - last < 30) return requestAnimationFrame(step); // about 30 pictures a second are plenty
  const time = Math.min(0.1, (now - last) / 1000), ease = 1 - Math.exp(-time * 9); last = now;
  if (!plain) return move(now, time);
  const sound = mood === 'speaking' ? 0.42 + 0.3 * Math.sin(now / 130) * Math.sin(now / 310) : mood === 'listening' ? loud : 0;
  wave += (sound - wave) * ease * (sound > wave ? 1.6 : 0.8); pace += (PACE[mood] - pace) * ease * 0.5; swirl += ((mood === 'working') - swirl) * ease * 0.5;
  turn += pace * time;
  draw();
  if (mood === 'ready' && wave < 0.01 && pace < 0.02 && swirl < 0.01 || calm.matches) running = false;
  else requestAnimationFrame(step);
}
function move(now, time) {
  if (brief === 'unsure' && mood === 'speaking' && now < until) until = now + 4000; // it asks, and then waits for your answer
  const short = now < until && !(brief === 'unsure' && (mood === 'speaking' || loud > 0.12)) ? brief : '';
  resting = (mood === 'ready' || mood === 'listening' && loud < 0.08) && !short ? resting + time : 0;
  creature.be(short || (resting > AWAKE_SECONDS ? mood === 'ready' ? 'sleep' : 'waiting' : SHOWS[mood] ?? mood));
  creature.loud = mood === 'speaking' ? 0.42 + 0.3 * Math.sin(now / 130) * Math.sin(now / 310) : loud;
  creature.step(time); draw();
  if (creature.still || away || calm.matches) running = false;
  else requestAnimationFrame(step);
}
function outline(middle, radius, ripple) {
  paint.beginPath();
  for (let i = 0; i < 60; i++) {
    const a = i / 30 * Math.PI, r = radius * (1 + ripple * (0.55 * Math.sin(3 * a + turn * 4) + 0.35 * Math.sin(5 * a - turn * 6) + 0.2 * Math.sin(2 * a + turn * 3)));
    paint.lineTo(middle + r * Math.cos(a), middle + r * Math.sin(a));
  }
  paint.closePath();
}
function glow(x, y, radius, colour, strength) {
  const light = paint.createRadialGradient(x, y, 0, x, y, radius);
  light.addColorStop(0, `rgb(${colour} / ${strength})`); light.addColorStop(0.45, `rgb(${colour} / ${strength * 0.45})`); light.addColorStop(1, `rgb(${colour} / 0)`);
  paint.fillStyle = light; paint.fillRect(x - radius, y - radius, 2 * radius, 2 * radius);
}
export function draw() {
  if (!plain) return drawCreature();
  const size = canvas.width, c = size / 2, r = size * 0.31 * (1 + wave * 0.1), ripple = 0.012 + wave * 0.075;
  paint.clearRect(0, 0, size, size);
  glow(c, c, c, '104 84 255', 0.42 + 0.35 * wave + 0.12 * swirl);
  // rings that run ahead of your voice
  for (const [far, strength] of [[0.16, 0.55], [0.34, 0.28]]) {
    if (wave < 0.02) break;
    outline(c, r * (1.02 + far * (0.4 + wave * 1.1)), ripple * 1.5);
    paint.strokeStyle = `rgb(140 170 255 / ${strength * Math.min(1, wave * 2)})`; paint.lineWidth = size * 0.007; paint.stroke();
  }
  paint.save(); outline(c, r, ripple);
  const ball = paint.createRadialGradient(c - r * 0.35, c - r * 0.45, r * 0.1, c, c, r * 1.15);
  ball.addColorStop(0, '#8d74ff'); ball.addColorStop(0.5, '#4a2fe0'); ball.addColorStop(1, '#0d0838');
  paint.fillStyle = ball; paint.fill(); paint.clip();
  paint.globalCompositeOperation = 'lighter';
  for (const [colour, way, start, far] of LIGHTS) {
    const a = start + turn * way * (1 - swirl) + turn * swirl, out = r * (far + 0.2 * swirl);
    glow(c + out * Math.cos(a), c + out * Math.sin(a), r * (0.86 - 0.15 * swirl), colour, 0.5 + 0.35 * wave);
  }
  paint.globalCompositeOperation = 'source-over';
  const shade = paint.createRadialGradient(c, c - r * 0.25, r * 0.55, c, c, r * 1.12);
  shade.addColorStop(0, 'rgb(6 4 30 / 0)'); shade.addColorStop(1, 'rgb(6 4 30 / .62)');
  paint.fillStyle = shade; paint.fillRect(0, 0, size, size);
  glow(c - r * 0.34, c - r * 0.58, r * 0.42, '255 255 255', 0.42); // the shine on the glass
  outline(c, r * 0.985, ripple);
  const rim = paint.createLinearGradient(0, c - r, 0, c + r);
  rim.addColorStop(0, 'rgb(255 255 255 / .75)'); rim.addColorStop(0.4, 'rgb(255 255 255 / .08)'); rim.addColorStop(1, 'rgb(120 200 255 / .55)');
  paint.strokeStyle = rim; paint.lineWidth = size * 0.008; paint.stroke();
  paint.restore();
  if (swirl > 0.02) { // a light that runs around it while it thinks
    const tail = paint.createConicGradient(turn * 1.6, c, c);
    tail.addColorStop(0, 'rgb(110 230 255 / 0)'); tail.addColorStop(0.72, `rgb(130 110 255 / ${0.25 * swirl})`); tail.addColorStop(0.985, `rgb(190 240 255 / ${0.95 * swirl})`); tail.addColorStop(1, 'rgb(110 230 255 / 0)');
    paint.strokeStyle = tail; paint.lineWidth = size * 0.014; paint.beginPath(); paint.arc(c, c, r * 1.2, 0, 7); paint.stroke();
  }
}
function drawCreature() {
  const size = canvas.width, scale = size / 252;
  paint.setTransform(1, 0, 0, 1, 0, 0); paint.clearRect(0, 0, size, size);
  if (away) return;
  paint.setTransform(scale, 0, 0, scale, size / 2, size / 2 - 6 * scale); creature.draw(paint); paint.setTransform(1, 0, 0, 1, 0, 0);
}
addEventListener('pointermove', (e) => { // it looks where your mouse is
  if (plain || e.pointerType === 'touch') return;
  const box = canvas.getBoundingClientRect(); creature.look = [e.clientX - box.x - box.width / 2, e.clientY - box.y - box.height / 2]; wakeUp();
}, { passive: true });
export function fit() { // sharp at every size
  const size = Math.round(canvas.clientWidth * Math.min(2, devicePixelRatio));
  if (size && size !== canvas.width) { canvas.width = canvas.height = size; draw(); }
}
new ResizeObserver(fit).observe(canvas); use(true);
