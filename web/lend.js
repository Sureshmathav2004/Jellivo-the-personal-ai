// This page listens for the iPhone: the sound comes over the network instead of from a microphone.
import * as speech from './speech.js?15';
let gate = null, context = null;
export async function lend({ on, language, patient }, send) {
  stop();
  if (!on) return;
  const mine = context = new AudioContext({ sampleRate: 16000, latencyHint: 'interactive' }), early = [];
  gate = { port: { postMessage: (m) => early.push(m) } };
  await mine.audioWorklet.addModule('audio-worklet.js?15'); await mine.resume();
  if (context !== mine) return;
  const tell = (kind) => (text) => send({ t: 'hearing', kind, text });
  const source = { context: mine, connect(node) { gate = node; return node; }, disconnect() {} };
  speech.listen(source, { language, partly: tell('partly'), paused: tell('paused'), heard: tell('heard'), failed: tell('failed'),
    waiting: patient ? (gone) => send({ t: 'hearing', kind: gone ? 'gone' : 'back', text: '' }) : undefined }); // patient: it goes on when the internet is back
  for (const m of early) gate.port.postMessage(m);
}
export const feed = (body) => gate?.port.postMessage({ sound: new Int16Array(body) });
export function stop() {
  if (!context) return;
  speech.deaf(); context.close(); context = gate = null;
}
