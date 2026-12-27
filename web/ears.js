// The page of the Chrome without a window.
import * as speech from './speech.js?15';
import { lend, feed } from './lend.js?16';
const ws = new WebSocket(`ws://${location.host}/ws`), send = (message) => ws.readyState === 1 && ws.send(JSON.stringify(message));
ws.binaryType = 'arraybuffer';
ws.onopen = () => send({ t: 'hello', token: location.hash.slice(1).split('&')[0], hears: speech.able, only: location.hash.split('&')[1] ?? 'ears' });
ws.onmessage = ({ data }) => {
  if (typeof data !== 'string') return feed(data.slice(1));
  const m = JSON.parse(data);
  if (m.t === 'ears') lend({ ...m, language: m.language || undefined }, send);
  if (m.t === 'saying') speech.overhear(m.text, m.on);
  if (m.t === 'not_you') speech.forget();
};
ws.onclose = () => window.close(); // the assistant stopped
