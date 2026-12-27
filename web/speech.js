// Listening and speaking with what the browser already has: free, and it takes none of the laptop's memory.
const Ears = window.SpeechRecognition ?? window.webkitSpeechRecognition;
export const able = Boolean(Ears);
// Inside an Android app the browser can't read anything out. There the laptop's voices do it.
const speechSynthesis = window.speechSynthesis ?? { speaking: false, getVoices: () => [], speak() {}, resume() {}, cancel() {} };
const SpeechSynthesisUtterance = window.SpeechSynthesisUtterance ?? class { constructor(text) { this.text = text; } };
const store = (() => { try { return localStorage; } catch { return {}; } })();
const split = (text) => text.trim().split(/\s+/).filter(Boolean);
const plain = (words) => words.map((w) => w.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')).filter(Boolean);
export const language = () => store.language || navigator.language || 'en-GB';
export function chooseLanguage(name) { store.language = name; }

let ears = null;
const saying = new Set(); // the words of each sentence that is being read out now

// source: the microphone, in an audio context with audio-worklet.js.
// partly(text) as you speak, paused(text) after a moment of silence, heard(text) when you have surely finished, failed(why) if it can't go on.
// waiting(gone) when the internet is gone, and when it is back: until then it keeps trying. Without waiting() it gives up.
export function listen(source, { partly, paused = () => {}, heard, failed, waiting, language: accent = language() }) {
  deaf();
  if (!Ears) return failed('This browser can’t turn speech into text. Use Chrome.');
  const gate = new AudioWorkletNode(source.context, 'patient', { outputChannelCount: [1] }), out = source.context.createMediaStreamDestination();
  source.connect(gate).connect(out);
  let words = [], given = [], before = [], open = false, echo = false, troubles = 0; // given: the words that were handed over already, before: from a round that broke off
  let rested = ''; // what paused() was told last
  let left = 0; // until when words still come in that somebody else has said
  let retry = 0, tries = 0; // it went silent: when it may begin again, and how often it did
  let news = 0, voice = 0, quiet = 0, gave = 0; // when: the last word came in, you began to speak, you stopped (0 while you speak), it was handed over
  gate.port.onmessage = ({ data }) => { if (data) { voice = performance.now(); quiet = 0; } else quiet = performance.now() - 150; };
  const me = new Ears(), track = out.stream.getAudioTracks()[0];
  Object.assign(me, { continuous: true, interimResults: true, lang: accent, processLocally: store.ears === 'laptop' });
  const fresh = (list) => {
    const rest = list.slice(after(given, list));
    if (given.length && voice < gave && rest.length < 2) return before; // one more word, but you said nothing: only another spelling
    const old = plain(before), next = plain(rest);
    let twice = Math.min(old.length, next.length, 6); // words that it heard again after it broke off
    while (twice && old.slice(-twice).join(' ') !== next.slice(0, twice).join(' ')) twice--;
    return [...before, ...rest.slice(twice)];
  };
  const pass = (list) => { before = []; rested = ''; if (list.length && performance.now() > left && !(echo && isEcho(list))) heard(list.join(' ')); };
  const timer = setInterval(() => {
    const list = fresh(words), now = performance.now();
    if (!open) return;
    // You spoke and no word came back, for much longer than it ever takes: begin again and let it hear the same once more.
    if (quiet > news + 300 && now > retry) {
      if (now - quiet > 2500) { retry = now + 8000 * ++tries; me.abort(); }
      return;
    }
    if (!list.length) return;
    const sofar = list.join(' ');
    if (quiet && now - quiet > 200 && sofar !== rested && !(echo && isEcho(list))) paused(rested = sofar);
    // Normally the browser itself says that a sentence is over, 0.8 seconds after it. This is for when it doesn't. It can be
    // more than a second behind, so wait until you are silent and no more words come in. Some rooms are never silent.
    if (quiet && now - quiet > 1500 && now - news > 1200 || now - news > 2500) { pass(list); given = words; gave = now; }
  }, 50);
  me.onresult = ({ results, resultIndex }) => {
    const now = performance.now(), come = [...results].slice(resultIndex), text = (which) => split(which.map((r) => r[0].transcript).join(' '));
    const over = come.some((r) => r.isFinal);
    let rest = text(come.filter((r) => !r.isFinal)), done = text(come.filter((r) => r.isFinal));
    if (over && !done.length) done = words; // it can take a short word back at the end
    if (!done.length && !rest.length) { // or find no word at all in what you said, mostly in a single "stop". It does when it hears that afresh
      if (over && voice > news && now > retry) { retry = now + 8000 * ++tries; me.abort(); }
      return;
    }
    back(); tries = 0; news = now;
    if (done.length) {
      const cut = after(done, words), more = words.slice(cut), known = more.length > 1 ? given.slice(cut) : [];
      pass(fresh(done)); given = known; words = []; echo = false;
      if (!rest.length && more.length > 1) rest = more; // you went on without a pause: that part is still to come
      else if (!rest.length && quiet && news > quiet) { given = []; return me.abort(); } // begin afresh for the next request: it hears a short one much better then
    }
    if (rest.length && !words.length) echo = saying.size > 0; // it began while the laptop was speaking
    words = rest; if (now < left) given = words;
    const list = fresh(words);
    if (list.length && !(echo && isEcho(list))) partly(list.join(' '));
  };
  me.onerror = ({ error }) => {
    if (error === 'no-speech' || error === 'aborted') return;
    if (error === 'network' && (troubles++ < 5 || waiting)) { if (troubles === 5) waiting?.(true); return; } // it starts again by itself
    deaf();
    failed({ 'not-allowed': 'I need the microphone. Allow it for this page and try again.', network: 'Speech recognition can’t reach the internet.' }[error] ?? `Speech recognition stopped: ${error}`);
  };
  const back = () => { if (troubles >= 5) waiting?.(false); troubles = 0; };
  me.onstart = () => {
    open = true; gate.port.postMessage({ hold: false });
    const before = troubles;
    if (before) setTimeout(() => open && troubles === before && back(), 5000); // without internet it would have said so by now
  };
  // The browser stops by itself after a while. What it didn't get to, it hears again.
  me.onend = () => {
    if (ears?.me !== me) return;
    const now = performance.now(), missed = !quiet || quiet > news; // you said something after the last word that came in
    gate.port.postMessage({ hold: true, again: missed ? (now - Math.max(voice - 300, news - 1200)) / 1000 : 0 });
    before = fresh(words); given = words = []; open = false;
    if (!missed && now - quiet > 700) pass(before); // you had finished
    setTimeout(() => ears?.me === me && begin(me, track), Math.min(troubles * 500, 5000));
  };
  // That was somebody else. The last of it is still on its way here.
  const forget = () => { given = words; before = []; rested = ''; gave = 0; left = performance.now() + 350; };
  // What you said before the microphone was on, in 16 kHz.
  const first = (sound) => {
    const step = 16000 / source.context.sampleRate, out = new Int16Array(Math.floor((sound.length - 1) / step));
    for (let i = 0; i < out.length; i++) { const at = i * step, k = Math.floor(at); out[i] = sound[k] + (sound[k + 1] - sound[k]) * (at - k); }
    gate.port.postMessage({ first: out });
  };
  ears = { me, forget, first, end() { clearInterval(timer); me.abort(); source.disconnect(gate); } };
  begin(me, track);
}
function begin(me, track) {
  try { me.start(track); } catch { try { me.start(); } catch { /* it is running already */ } } // older browsers only take the microphone itself
}
export function first(sound) { ears?.first(sound); }
export function forget() { ears?.forget(); }
export function deaf() { const old = ears; ears = null; old?.end(); }

// Where the new words start, after those that were handed over already. The browser may have written these a little differently since.
function after(given, list) {
  const said = plain(given), all = plain(list);
  for (const back of [1, 2]) for (const shift of [0, -1, 1, -2, 2]) {
    if (said.length >= back && said.at(-back) === all[said.length - back + shift]) return given.length + shift;
  }
  return given.length;
}

// What the iPhone reads out, while this page listens for it.
const others = {};
export function overhear(text, on) {
  if (on) saying.add(others[text] = new Set(plain(split(text)))); else { const words = others[text]; delete others[text]; setTimeout(() => saying.delete(words), 400); }
}
// The microphone can hear the laptop's own voice.
function isEcho(list) {
  const said = new Set([...saying].flatMap((s) => [...s])), words = plain(list);
  return words.filter((w) => said.has(w)).length >= 0.7 * words.length;
}

export function voices() {
  const mine = language().slice(0, 2);
  const rank = (v) => (/natural/i.test(v.name) ? 0 : /^google/i.test(v.name) ? 1 : 2) + (v.lang.replace('_', '-') === language() ? 0 : 0.5);
  return speechSynthesis.getVoices().filter((v) => v.lang.slice(0, 2) === mine).sort((a, b) => rank(a) - rank(b));
}
export function chooseVoice(name) { store.voice = name; }
export const chosenVoice = () => { const list = voices(); return list.find((v) => v.name === store.voice) ?? list[0] ?? null; };
speechSynthesis.getVoices(); // the browser only starts to load them when it is asked
// What is still to be said. An iPhone sometimes takes a sentence and then never says it, so nothing is forgotten before it is over.
const queue = [];
let late = 0;
const expect = (silent) => { clearTimeout(late); if (silent && queue.length) late = setTimeout(silent, 2000); };
// silent() is called when a sentence doesn't begin.
export function speak(text, level = () => {}, silent = null) {
  const say = new SpeechSynthesisUtterance(text), words = new Set(plain(split(text))), item = { text, level, silent, say };
  say.voice = chosenVoice();
  say.lang = say.voice?.lang ?? language(); say.rate = 1.05;
  say.onstart = () => { clearTimeout(late); saying.add(words); level(0.5); };
  say.onend = say.onerror = () => {
    level(0); setTimeout(() => saying.delete(words), 400);
    if (!queue.includes(item)) return;
    queue.splice(0, queue.indexOf(item) + 1); expect(silent);
  };
  queue.push(item); if (queue.length === 1) expect(silent);
  speechSynthesis.speak(say);
}
export function again() { const rest = queue.splice(0); hush(); speechSynthesis.resume(); for (const { text, level, silent } of rest) speak(text, level, silent); }
// An iPhone ignores everything a page says until the page has spoken at the very moment of a tap. Call this in one, before anything else.
export function wake() { const breath = new SpeechSynthesisUtterance('.'); breath.volume = 0; speechSynthesis.speak(breath); }
export const speaking = () => speechSynthesis.speaking;
export function hush() { queue.length = 0; clearTimeout(late); speechSynthesis.cancel(); }
