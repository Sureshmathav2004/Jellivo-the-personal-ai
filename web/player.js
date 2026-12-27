// Plays the voice that the laptop made for this iPhone. An iPhone doesn't let everything through while a page uses the microphone, so
// there are four ways, and the sound check in Settings finds the one that can be heard:
//   page   the page makes the sound itself
//   call   the same, but it goes through a player, like the other side of a video call
//   file   every sentence is a small file, like music. On the first real iPhone this was the only one that stayed silent
//   quiet  the same, and the microphone rests meanwhile
export const WAYS = ['page', 'call', 'file', 'quiet'];
const file = new Audio(), call = new Audio();
let waiting = [], busy = false, open = false, tell = () => {};

/** Where the page's own sound goes: `on(true)` when a sentence begins, `on(false)` when all is said. */
export function begin(context, on) {
  tell = on;
  const stream = context.createMediaStreamDestination(); call.srcObject = stream.stream;
  return stream;
}
/** Within a tap: after that a player may also begin by itself. */
export function unlock(way) {
  if (!open) { open = true; file.src = address(new Int16Array(1600), 16000); file.play().catch(() => { open = false; }); }
  if (way === 'call') call.play().catch(() => {}); else call.pause();
}
export function play(values, rate) { waiting.push(address(values, rate)); if (!busy) next(); }
export function hush() { waiting.forEach(URL.revokeObjectURL); waiting = []; if (busy) { file.pause(); over(); } }

function next() {
  if (!waiting.length) return over();
  if (file.src) URL.revokeObjectURL(file.src);
  busy = true; file.src = waiting.shift();
  file.play().catch((error) => { if (error.name !== 'AbortError') { console.log('The voice didn’t play:', error.message); next(); } });
}
function over() { busy = false; tell(false); }
file.onplaying = () => busy && tell(true);
file.onended = () => busy && next();

function address(values, rate) { // a WAV file
  const head = new DataView(new ArrayBuffer(44)), size = values.byteLength;
  [...'RIFF    WAVEfmt                     data'].forEach((c, i) => head.setUint8(i, c.charCodeAt(0)));
  [[4, 36 + size], [16, 16], [24, rate], [28, rate * 2], [40, size]].forEach(([at, v]) => head.setUint32(at, v, true));
  [[20, 1], [22, 1], [32, 2], [34, 16]].forEach(([at, v]) => head.setUint16(at, v, true));
  return URL.createObjectURL(new Blob([head, values], { type: 'audio/wav' }));
}
