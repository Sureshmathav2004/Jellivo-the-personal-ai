import * as speech from './speech.js?15';
import * as orb from './orb.js?15';
import { lend, feed, stop as lendNoMore } from './lend.js?16';
import * as log from './log.js?19';
import * as player from './player.js?15';
import * as about from './about.js?17';
import * as own from './own.js?16';
import * as job from './job.js?15';
import * as plan from './limit.js?15';
const $ = (id) => document.getElementById(id);
const store = (() => { try { return localStorage; } catch { return {}; } })();
const android = window.jellivoAndroid; // the Android app, see android/
const app = navigator.standalone === true || Boolean(android); // opened from the Home Screen
let ws, role, retry = 0, hasKey = false, mind = 'claude', [token, ...wishes] = location.hash.slice(1).split('&');
let talkSoon = wishes.includes('talk'), aside = wishes.includes('aside'); // aside: this window is hidden, you see only the jellyfish on your desktop
if (token.length > 20) { store.token = token; history.replaceState(null, '', '/'); }

const send = (message) => ws?.readyState === 1 && (ws.send(message instanceof Uint8Array ? message : JSON.stringify(message)), true);
// What you ask for must arrive once, also over a line that breaks: it is sent again until the laptop says that it got it.
const waiting = new Map();
const KEEP = 60000; // after that you may not want it any more
function surely(message, p) {
  const n = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
  if (message.t === 'stop') for (const [old, w] of waiting) if (w.message.t === 'say') { waiting.delete(old); w.p?.classList.remove('waiting'); }
  waiting.set(n, { message: { ...message, n }, at: Date.now(), p });
  if (!send({ ...message, n })) p?.classList.add('waiting');
}
function sendAgain() {
  for (const [n, { message, at, p }] of waiting) {
    if (Date.now() - at < KEEP) { send(message); continue; }
    waiting.delete(n); p?.classList.remove('waiting');
    if (message.t !== 'say') continue;
    const note = line('note', `This didn’t reach your laptop: “${message.text}”`), b = document.createElement('button');
    b.textContent = 'Send it now'; b.onclick = () => { note.remove(); surely({ ...message, n: undefined }, p); }; note.append(b);
  }
}
const status = (text, mood = 'ready') => { $('status').textContent = text; phase = mood; showMood(); };
// What is going on: the circle and the little light show it.
let phase = 'ready', aloud = false, still = 0;
function showMood() {
  const mood = aloud ? 'speaking' : phase;
  document.body.dataset.mood = mood;
  orb.be(mood === 'listening' && !talking ? 'ready' : mood); // another device is listening
}
function voice(on) { // between two sentences it doesn't stop
  clearTimeout(still);
  if (on === aloud) return;
  if (on) { aloud = true; showMood(); send({ t: 'aloud', on }); } else still = setTimeout(() => { aloud = false; showMood(); send({ t: 'aloud', on }); }, 250);
}

// ---- connection ------------------------------------------------------------
let news = 0, asked = 0, again = 0, lost = 0; // when: the laptop was last heard, it was asked if it is there, it is tried again (a timer), the connection was lost
function connect() {
  clearTimeout(again); again = 0; asked = Date.now();
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => send({ t: 'hello', token: store.token || '', hears: speech.able, aside, seen: store.seen || '', at: Date.now() });
  ws.onmessage = ({ data }) => {
    news = Date.now();
    if (typeof data === 'string') return on[JSON.parse(data).t]?.(JSON.parse(data));
    const kind = new Uint8Array(data, 0, 1)[0], body = data.slice(1);
    if (kind === 1) talking && !far ? speech.first(new Int16Array(body)) : feed(body); // what you said right after its name, or the iPhone's microphone
    if (kind === 2 && !unwanted) read(new Int16Array(body));
    if (kind === 3) draw(body);
    if (kind === 4) far || laptopSound?.port.postMessage(new Int16Array(body));
  };
  ws.onclose = gone;
}
function gone({ code }) {
    const phone = role === 'phone' && code !== 4401;
    if (talking && !phone) stopTalking(false);
    if (code === 4401) {
      android?.unpaired();
      $('hint').textContent = app ? 'Scan the code on your laptop again with the camera, then add a new icon from Safari.' : role === 'phone' ? 'Scan the code on your laptop again.' : 'Open this page from the laptop, or scan the code there.';
      return status('Not paired', 'lost');
    }
    lost ||= Date.now(); joining = true;
    for (const { p } of waiting.values()) p?.classList.add('waiting');
    if (phone && talking && Date.now() - lost > 20000) { stopTalking(false); line('note', 'The connection was gone for too long, so I stopped listening. Tap the circle when it’s back.'.replace('circle', $('creature').value === 'off' ? 'circle' : 'jellyfish')); }
    if (phone && Date.now() - lost > 12000 && !$('no-line')) line('note', 'I still can’t reach your laptop. Is it on, and awake? Is Tailscale on, here and there?').id = 'no-line';
    document.body.classList.add('cut'); status(phone ? 'No connection, trying…' : 'Can’t reach your laptop. Trying again…', 'lost');
    again = setTimeout(connect, Math.min(500 * 2 ** retry++, phone ? 3000 : 8000));
}
// A phone that changes from Wi-Fi to mobile data, or wakes up, often keeps a connection that is dead and doesn't say so. So ask, and begin a new one when no answer comes.
function drop() { const old = ws; old.onclose = old.onmessage = old.onopen = null; old.close(); gone({ code: 1006 }); }
function isThere(patience) {
  if (document.hidden || again) return;
  if (ws.readyState > 1 || Date.now() - Math.max(asked, news) > patience) return drop();
}
setInterval(() => {
  if (role !== 'phone' && ws?.readyState !== 0) return;
  isThere(6000);
  if (!document.hidden) send({ t: 'ping', at: Date.now() });
}, 2000);
let looking = 0;
function lookNow() { // it is in your hand again, or has another network
  if (role !== 'phone' || document.hidden) return;
  retry = 0;
  if (again) return connect();
  asked = Date.now(); send({ t: 'ping', at: asked }); clearTimeout(looking);
  looking = setTimeout(() => { if (news < asked && !again && !document.hidden) { drop(); connect(); } }, 2000);
}
for (const what of ['online', 'pageshow']) addEventListener(what, lookNow);
navigator.connection?.addEventListener?.('change', lookNow);

async function pairIcon() { // so that an icon on the Home Screen is paired as well. Safari asks for the manifest only while the page loads
  const { status } = await fetch('/keep', { method: 'POST', body: store.token || '' });
  if (status !== 201 || app || sessionStorage.again) return;
  sessionStorage.again = 1;
  location.reload();
}

let doing = ''; // dictation, or watching how you do something
const busyWith = { dictation: 'Writing what you say', lesson: 'Watching you', job: 'Tell me everything' };
const words = { connecting: 'Connecting…', ready: 'Ready', listening: 'Listening', asleep: 'Resting', stopped: 'Stopped', offline: 'Can’t reach the AI' };
const on = {
  welcome(m) {
    retry = 0; lost = 0; document.body.classList.remove('cut'); $('no-line')?.remove(); role = m.role; hasKey = m.has_key;
    const keys = m.hotkey.replace(/[<>]/g, '').replaceAll('+', ' + ').replace(/\b[a-z]/g, (l) => l.toUpperCase());
    const shortcut = m.hotkey_free ? `Press ${keys} from any app to talk.` : `Click the ${m.creature === 'off' ? 'circle' : 'jellyfish'} to talk. Another app already uses ${keys}: choose other keys under “hotkey” in data\\settings.json.`;
    $('hint').textContent = role === 'laptop' ? `${shortcut} Press Esc twice to stop me.` : `Tap the ${m.creature === 'off' ? 'circle' : 'jellyfish'} and talk. Tap the picture to click, drag with two fingers to scroll, pinch to zoom.`;
    document.title = m.name;
    document.body.classList.toggle('phone', role === 'phone');
    $('screen').hidden = role !== 'phone';
    status('Ready');
    showMind(m); on.phone_app({ app: m.phone_app }); $('claude-model').value = m.claude_model; $('own-pointer').checked = m.own_pointer; on.hey(m.hey); showCreature(m.creature);
    $('starts').hidden = m.autostart == null; on.autostart({ on: m.autostart }); $('quit').textContent = `Quit ${m.name}`;
    own.welcome(m); on.eyes({ on: m.eyes }); on.notes(m); about.learn({ on: m.learn }); about.copies({ on: m.copies }); about.coders({ on: m.coders }); on.doing({ what: m.doing }); $('asks').replaceChildren(); on.job({ state: '' }); log.welcome(m, app);
    voices = m.voices ?? []; sendReader();
    if (role === 'phone') { navigator.serviceWorker?.register('sw.js').catch(() => {}); watch(true); if (laptopSound) send({ t: 'laptop_sound', on: true }); pairIcon(); }
    for (const { who, text } of m.missed ?? []) { // while there was no connection
      if (who === 'ai' && open.ai) { open.ai.textContent = text.trim(); delete open.ai; } else line(who, text.trim());
    }
    store.seen = m.n ?? '';
    if (talking && role === 'phone') send({ t: 'voice', on: true, again: true }); else joining = false;
    sendAgain();
    if (talkSoon) startTalking();
    talkSoon = false;
    if (mind === 'gemini' && !hasKey) on.need_key({});
  },
  status(m) { if (held === 'task' && m.state !== 'working' && m.state !== 'connecting') hold(''); status(m.state === 'working' ? m.detail : m.state === 'listening' && busyWith[doing] || (words[m.state] ?? m.state), { listening: 'listening', working: 'working', offline: 'lost' }[m.state]); if (m.state === 'offline') line('note', `Google’s service refused the connection: ${m.detail}`); },
  speak(m) {
    if (talking) speech.speak(m.text, (v) => { if (v) silences = 0; voice(v > 0); if (far) send({ t: 'saying', text: m.text, on: v > 0 }); }, role === 'phone' ? silent : null);
  },
  sound(m) { // a sentence that the laptop made into sound for this iPhone. The sound itself comes next
    unwanted = !talking && performance.now() > sampling;
    if (unwanted) return;
    rate = m.rate; reading.push(m.text);
    if (playing && far) send({ t: 'saying', text: m.text, on: true });
  },
  got(m) { waiting.get(m.n)?.p?.classList.remove('waiting'); waiting.delete(m.n); },
  pong() {},
  go_on(m) { // you were talking when the connection broke: it goes on, with what you said meanwhile
    if (!talking) return send({ t: 'voice', on: false });
    if (m.got >= 0) { const kept = sounds.filter(([i]) => i >= m.got); joining = false; for (const [, packet] of kept) send(packet); } else { sounds = []; count = 0; joining = false; }
    if (!m.ears && mind !== 'gemini') listen();
    if (held === 'task' || held === 'you') send({ t: 'hold', on: true });
  },
  too_late() {
    if ($('too-late')) return;
    const p = line('note', 'That touch reached the laptop too late, so I left it. Look at the picture, and do it again.'); p.id = 'too-late';
    setTimeout(() => p.remove(), 8000);
  },
  ears(m) { lend(m, send); }, // this page listens for the iPhone
  saying(m) { speech.overhear(m.text, m.on); },
  my_voice: own.know, teach: own.lesson,
  yours() { on.hush(); for (const p of document.querySelectorAll('#talk .maybe')) p.classList.remove('maybe', 'asked'); },
  not_you(m) { // somebody else, or the television
    if (m.forget) { if (!far) speech.forget(); hears?.not(); } else for (const p of document.querySelectorAll('#talk .asked')) p.remove();
    if (!talking) return;
    $('not-you')?.remove();
    const p = line('note', `Not your voice, so I left it: “${m.text}”`), b = document.createElement('button');
    p.id = 'not-you'; b.textContent = 'That was me'; b.onclick = () => { p.id = ''; p.className = 'you'; p.textContent = m.text; send({ t: 'was_me', id: m.id }); };
    p.append(b); scrollDown();
  },
  passed_over(m) { // a few loose words that ask for nothing
    if (!talking) return;
    $('passed-over')?.remove();
    const p = line('note', `“${m.text}” didn’t sound like an instruction.`), b = document.createElement('button');
    p.id = 'passed-over'; b.textContent = 'Do it'; b.onclick = () => { p.remove(); send({ t: 'say', text: m.text, typed: true }); };
    p.append(b); scrollDown();
  },
  hearing(m) { // the laptop listens for this iPhone
    if (!talking || !far || document.body.classList.contains('held')) return;
    if (m.kind !== 'failed' || !speech.able) return hears[m.kind](m.text);
    far = false; speech.listen(source, hears); // then with what the iPhone has itself
  },
  caption(m) { const p = open[m.who] ??= line(m.who === 'ai' ? 'ai' : 'you', ''); p.textContent = m.text.trim(); scrollDown(); },
  caption_end(m) { if (m.who === 'ai' && open.ai?.textContent.endsWith('?')) orb.show('unsure', 4); delete open[m.who]; keepPlace(m); },
  creature(m) { showCreature(m.where); },
  creature_out(m) { orb.leave(m.on); },
  hush() { speech.hush(); player.hush(); speaker?.port.postMessage('hush'); },
  eyes(m) { $('eyes').setAttribute('aria-pressed', m.on); $('eyes').lastElementChild.textContent = $('eyes').ariaLabel = $('eyes').title = m.on ? 'Sees screen' : 'Screen hidden'; },
  voice_off(m) { stopTalking(false); line('note', m.why); },
  shown() { aside = false; tellPlace(); scrollDown(); },
  toggle_voice() { talking ? stopTalking() : startTalking(); },
  error(m) { line('note', m.text); keepPlace(m); },
  autostart(m) { $('autostart').checked = m.on; },
  bye() { // it was turned off
    if (role !== 'laptop') return;
    ws.onclose = null; stopTalking(false); $('settings').close(); status('Off', 'lost'); window.close();
    line('note', 'I’m off now. Double-click Start in my folder to turn me on again.');
  },
  laptop_sound_off(m) { hearLaptop(false); line('note', `The laptop’s sound can’t be passed on: ${m.why}`); },
  hey(m) {
    $('hey-part').hidden = !m.teachable; $('hey').checked = m.on && m.able; $('hey').disabled = !m.able; naming = false;
    $('teach-name').textContent = m.taught ? 'Teach it again' : 'Teach me how you say it';
    $('hey-part').firstElementChild.textContent = `Say “Hey ${m.name}”`;
    $('hey-note').textContent = !m.able ? 'First teach me how you say it.' : m.on && m.note ? `I can’t hear it now: ${m.note}` : 'The laptop listens for the name itself, and sends no sound anywhere until you say it. Windows shows that the microphone is in use.' + (m.taught ? '' : ' If I don’t wake up, teach me how you say it.');
  },
  name_lesson(m) {
    naming = !('done' in m); $('teach-name').textContent = naming ? 'Stop' : 'Teach it again';
    $('hey-note').textContent = naming ? `Say “Hey ${m.name}”, then wait a moment. ${m.got} of ${m.of}. ${m.note}` : m.note || `Done. Now I listen for “Hey ${m.name}” the way you say it.`;
  },
  need_key(m) {
    if (role !== 'laptop') return line('note', 'Add your AI key on the laptop first, under Settings.');
    $('key-note').textContent = m.error || ''; if (!$('settings').open) $('settings').showModal(); $('key').focus(); $('key').select();
  },
  mind(m) { hasKey = m.has_key; showMind(m); if (mind === 'gemini' && !hasKey) on.need_key({}); },
  phone_app(m) { for (const r of document.getElementsByName('phone-app')) r.checked = r.value === m.app; },
  mind_note(m) { $('mind-note').textContent = m.text; },
  key_saved() { hasKey = true; $('key-note').textContent = 'Saved. Close this and start talking.'; $('key').value = ''; },
  pairing(m) {
    $('qr').innerHTML = m.svg; // made by this laptop's own server
    $('qr').append('Last step. Scan this with the app, or with your phone’s camera and open the link. Treat it like a password: whoever scans it can use this laptop.');
  },
  pairing_note(m) {
    $('qr').innerHTML = m.svg ?? ''; $('qr').append(m.text);
    if (m.button) $('qr').append(Object.assign(document.createElement('button'), { type: 'button', className: 'strong', textContent: m.button, onclick: () => send({ t: 'pair', step: m.step }) }));
  },
  notes(m) { log.routines(m.routines); about.notes(m); },
  learn: about.learn, copies: about.copies, coders: about.coders, note_note: about.note,
  doing(m) { doing = m.what; about.doing(doing); if (talking && phase === 'listening') status(busyWith[doing] ?? words.listening, 'listening'); scrollDown(); },
  job(m) { job.show(m, send); scrollDown(); },
  limit: plan.show,
  note(m) { line('note', m.text); keepPlace(m); },
  ask(m) {
    if (held === 'task') hold('asked'); // so that you can answer it with your voice
    const card = document.createElement('div'); card.className = 'ask'; card.id = `ask-${m.id}`;
    const h = document.createElement('h2'), pre = document.createElement('pre'), row = document.createElement('div');
    h.textContent = m.title; pre.textContent = m.detail;
    for (const [label, allow] of [['Don’t', false], ['Allow', true]]) {
      const b = document.createElement('button'); b.textContent = label; if (allow) b.className = 'allow';
      b.onclick = () => surely({ t: 'answer', id: m.id, allow }, b); row.append(b);
    }
    const how = document.createElement('p'); how.textContent = m.say ? `${m.say}, or press a button.` : ''; how.hidden = !m.say;
    card.append(h, pre, how, row); $('asks').append(card); navigator.vibrate?.(80);
  },
  ring(m) {
    const later = (yes) => () => { send({ t: 'ring_done', id: m.id, later: yes }); };
    log.card(m, later(true), later(false)); navigator.vibrate?.(200);
    if (m.aloud) speech.speak(m.say, (v) => { if (talking) voice(v > 0); });
  },
  ring_done(m) { $(`ring-${m.id}`)?.remove(); },
  reminders: log.reminders, town: log.town, town_note: log.townNote, history: log.history, push_state: log.pushState,
  ask_done(m) { $(`ask-${m.id}`)?.remove(); if (held === 'asked' && !$('asks').querySelector('.ask')) hold(phase === 'working' ? 'task' : ''); },
  screen_off(m) { $('screen-note').hidden = false; $('screen-note').textContent = `No picture: ${m.why}`; },
  cursor(m) { cursor = m; place(); },
};

const chromeListens = ' Chrome turns your voice into text with Google’s free service, and reads the answers out.';
const minds = {
  claude: `Uses the limits of your own Claude plan, through Claude Code on this laptop.${chromeListens}`,
  codex: `Uses the limits of your own ChatGPT plan, through Codex on this laptop.${chromeListens}`,
  gemini: 'Google’s own live voice. It needs a free Google key.',
  other: `The command that starts an agent which speaks the Agent Client Protocol. It keeps its own tools too, so set there what it may do without asking.${chromeListens}`,
};
function showMind(m) {
  mind = m.mind; $('agent-form').hidden = mind !== 'other'; $('agent-command').value = m.agent_command; $('claude-part').hidden = mind !== 'claude'; document.body.classList.toggle('gemini', mind === 'gemini');
  for (const r of document.getElementsByName('mind')) { r.checked = r.value === mind; r.disabled = false; }
  $('mind-note').textContent = minds[mind];
}

// ---- conversation ------------------------------------------------------------
const open = {};
function line(kind, text) {
  const p = document.createElement('p'); p.className = kind; p.textContent = text;
  $('talk').append(p); document.body.classList.remove('fresh'); while ($('talk').childElementCount > 80) $('talk').firstChild.remove();
  scrollDown(); return p;
}
function scrollDown() { $('talk').scrollTop = $('talk').scrollHeight; }
function ask(text) { surely({ t: 'say', text, typed: true }, line('you', text)); }
function keepPlace(m) { if (m.n) store.seen = m.n; }
const hour = new Date().getHours();
$('greeting').textContent = `Good ${hour < 5 || hour > 17 ? 'evening' : hour < 12 ? 'morning' : 'afternoon'}.\nWhat shall we do?`;
for (const idea of $('ideas').children) idea.onclick = () => ask(idea.textContent);

// ---- voice ---------------------------------------------------------------
let audio, mic, stream, source, speaker, hears, awake, talking = false, starting = false, far = false; // far: the laptop listens for this page
// An iPhone is often silent when it should read something out. So it plays one of the laptop's voices, if there are any.
let voices = [], reading = [], playing = false, unwanted = false, sampling = 0;
let rate = 0, way = player.WAYS.includes(store.way) ? store.way : 'page'; // rate: of the sentence that comes next, 0 for Gemini's own voice
const reader = () => voices.find((v) => v.id === store.reader) ?? voices.find((v) => v.language === speech.language()) ?? voices[0];
const sendReader = () => { if (voices.length) send({ t: 'reader', voice: reader().id }); };
const level = (v) => orb.level(Math.min(1, v * 1.8));
let worklets, limit;
let sounds = [], count = 0, joining = false; // the last ten seconds of the microphone, how many pieces there were, and: they wait until the connection is back

async function openAudio() { // begins within a tap, so an iPhone allows it
  if (!audio) {
    audio = new AudioContext({ latencyHint: 'interactive' });
    worklets = audio.audioWorklet.addModule('audio-worklet.js?15');
    if (role === 'phone') {
      limit = new DynamicsCompressorNode(audio, { threshold: -6, knee: 3, ratio: 12, attack: 0.003, release: 0.1 });
      limit.connect(audio.destination); limit.call = player.begin(audio, reads);
    }
  }
  if (role === 'phone') through(way);
  await Promise.all([audio.resume(), worklets]);
}
function through(chosen) { // which way the voice goes, on an iPhone
  way = chosen; player.unlock(way);
  limit.disconnect(); limit.connect(way === 'call' ? limit.call : audio.destination);
}
function openSpeaker() {
  if (speaker) return;
  speaker = new AudioWorkletNode(audio, 'speaker', { numberOfInputs: 0, outputChannelCount: [2] });
  speaker.port.onmessage = ({ data }) => reads(data > 0);
  if (role === 'phone') speaker.connect(new GainNode(audio, { gain: 1.6 })).connect(limit); // it plays more quietly while the microphone is on
  else speaker.connect(audio.destination);
}
function read(sound) {
  if (rate && (way === 'file' || way === 'quiet')) { if (way === 'quiet') rest(true); player.play(sound, rate); } else { speaker?.port.postMessage(rate || 24000); speaker?.port.postMessage(sound); }
  rate = 0;
}
function reads(on) { // the voice begins, or is over
  voice(on);
  if (playing === on) return;
  playing = on;
  if (far) for (const text of reading) send({ t: 'saying', text, on });
  if (on) return;
  reading = []; rest(false);
  if (!talking && !laptopSound && !checking) audio.suspend();
}
const session = (type) => { if (navigator.audioSession) navigator.audioSession.type = type; }; // so that the iPhone also plays with its silent switch on
// The microphone rests while Jellivo speaks, on an iPhone that would be silent otherwise.
let resting = 0;
async function rest(on) {
  clearTimeout(resting);
  if (on) {
    if (!stream) return;
    if (!far) speech.deaf();
    stream.getTracks().forEach((t) => t.stop()); source.disconnect(); stream = source = null;
    return session('playback');
  }
  if (way !== 'quiet' || stream || !talking) return;
  resting = setTimeout(async () => { // the next sentence may follow at once
    session('play-and-record');
    const again = await navigator.mediaDevices.getUserMedia(MICROPHONE).catch(() => null);
    if (!again) return stopTalking();
    if (!talking || stream || playing) return again.getTracks().forEach((t) => t.stop());
    stream = again; hold(held); source = audio.createMediaStreamSource(stream); source.connect(mic); audio.resume(); watchMic();
    if (!far) speech.listen(source, hears);
  }, 350);
}
// "all": also what other apps play, such as a video in another browser. Browsers that don't know the word take it for a yes.
const MICROPHONE = { audio: { echoCancellation: 'all', noiseSuppression: true, autoGainControl: true } };
let laptopSound = null; // what the laptop plays, on the iPhone
async function hearLaptop(on) {
  $('laptop-sound').checked = on; send({ t: 'laptop_sound', on });
  if (!on) { laptopSound?.disconnect(); laptopSound = null; return; }
  if (!talking) session('playback');
  await openAudio();
  laptopSound ??= new AudioWorkletNode(audio, 'speaker', { numberOfInputs: 0, outputChannelCount: [2], processorOptions: { most: 9600 } });
  laptopSound.connect(audio.destination);
}
$('laptop-sound').onchange = ({ target }) => hearLaptop(target.checked);
async function startTalking() {
  own.stop();
  if (talking || starting || ws.readyState !== 1) return; // the line at the top says why there is no connection
  if (role === 'phone') { if (!voices.length) speech.wake(); silences = 0; session('play-and-record'); }
  if (mind === 'gemini' && !hasKey) return on.need_key({}); // the microphone stays off until it is of use
  starting = true;
  try {
    if (aside && (await navigator.permissions.query({ name: 'microphone' })).state !== 'granted') throw new DOMException('', 'NotAllowedError'); // nobody would see the question
    await openAudio();
    openSpeaker();
    stream = await navigator.mediaDevices.getUserMedia(MICROPHONE);
    if (role === 'laptop') send({ t: 'echo', gone: String(stream.getAudioTracks()[0].getSettings().echoCancellation) });
    takeSound(() => mind === 'gemini' || far || own.only()); // else the browser listens itself, below
    lendNoMore();
    sounds = []; count = 0; joining = false; talking = true; android?.talking(true); send({ t: 'voice', on: true }); $('hold').hidden = role !== 'phone'; hold('');
    if (mind !== 'gemini') listen();
    if (role === 'phone') { stayOn(); watchMic(); }
    $('orb').setAttribute('aria-pressed', 'true'); $('orb').setAttribute('aria-label', 'Stop talking');
  } catch (error) {
    const why = error.name === 'NotAllowedError' && !/system/i.test(error.message) ? `I need the microphone. ${aside ? 'Open my window, click the jellyfish there' : 'Allow it for this page'} and ${aside ? 'allow it once.' : 'try again.'}` : noMicrophone(error);
    line('note', why); if (aside) send({ t: 'trouble', text: why });
  } finally { starting = false; }
}
const system = navigator.platform.startsWith('Mac') ? 'macOS' : 'Windows';  // of the laptop, when this is its window
if (system === 'macOS') $('starts').firstElementChild.textContent = $('starts').textContent.trim().replace('Windows', 'this Mac');
async function stayOn() { awake = await navigator.wakeLock?.request('screen').catch(() => null); } // the screen stays on while you talk
// A phone call or Siri takes the microphone away, and an iPhone doesn't always give it back by itself.
function watchMic() {
  const track = stream?.getAudioTracks()[0]; if (!track) return;
  track.onended = hearAgain;
  track.onmute = () => { if (talking && !document.hidden) status('The phone uses the microphone for something else', 'lost'); };
  track.onunmute = () => { audio.resume(); if (talking && phase === 'lost' && !joining) status(words.listening, 'listening'); };
}
let hearing = false;
async function hearAgain() {
  if (!talking || document.hidden || hearing || !stream) return; // hidden: when you are back
  if (awake?.released !== false) stayOn();
  audio.resume();
  if (stream?.getAudioTracks()[0]?.readyState === 'live') return;
  hearing = true;
  try {
    const fresh = await navigator.mediaDevices.getUserMedia(MICROPHONE);
    if (!talking) return fresh.getTracks().forEach((t) => t.stop());
    source?.disconnect(); stream = fresh; hold(held); source = audio.createMediaStreamSource(stream); source.connect(mic); watchMic();
    if (!far && mind !== 'gemini') speech.listen(source, hears);
  } catch (error) { stopTalking(); line('note', `I can’t hear you any more: ${noMicrophone(error)}`); } finally { hearing = false; }
}
function noMicrophone(error) {
  if (error.name === 'NotFoundError') return 'I can’t find a microphone. Plug one in or turn it on, then try again. You can also type to me.';
  if (error.name === 'NotAllowedError' || error.name === 'NotReadableError') return `${role === 'laptop' ? system : 'Your phone'} doesn’t let me use the microphone.${role === 'laptop' ? ` Look in the ${system} settings under Privacy & security, Microphone, and close other apps that use it.` : ''} You can also type to me.`;
  return `The microphone didn’t start: ${error.message}`;
}
function takeSound(wanted) {
  mic = new AudioWorkletNode(audio, 'mic', { numberOfOutputs: 0 });
  mic.port.onmessage = ({ data }) => {
    let peak = 0; for (let i = 0; i < data.length; i += 8) peak = Math.max(peak, Math.abs(data[i]));
    level(peak / 32768);
    if (!wanted()) return;
    const packet = new Uint8Array(1 + data.byteLength); packet[0] = 1; packet.set(new Uint8Array(data.buffer), 1);
    if (role === 'phone' && talking) { sounds.push([count++, packet]); if (sounds.length > 250) sounds.shift(); }
    if (!joining) send(packet);
  };
  source = audio.createMediaStreamSource(stream);
  source.connect(mic);
}
function closeMic() {
  stream?.getTracks().forEach((t) => t.stop());
  if (mic) { mic.port.onmessage = null; source?.disconnect(); mic.disconnect(); }
  mic = stream = null;
}
async function forLesson(on) { // the microphone, only for learning your voice
  if (talking) stopTalking();
  if (!on) { closeMic(); return level(0); }
  if (role === 'phone') session('play-and-record');
  await openAudio();
  stream = await navigator.mediaDevices.getUserMedia(MICROPHONE);
  takeSound(() => true);
}
function listen() {
  let now = null, stops = 0; // the line with what you are saying
  hears = {
    partly(text) {
      clearTimeout(stops);
      if (!doing && /^(please )?(stop|cancel)$/i.test(text)) stops = setTimeout(() => send({ t: 'stop' }), 250); // without waiting for a pause. But it may become "stop listening"
      if ((speech.speaking() || playing) && text.includes(' ') && !own.only()) on.hush();
      send({ t: 'partly', text }); // the laptop can look at the screen in the meantime
      (now ??= line(own.only() ? 'you maybe' : 'you', '')).textContent = `${text}…`; scrollDown();
    },
    paused(text) { send({ t: 'paused', text }); },
    heard(text) { if (!own.only()) on.hush(); (now ??= line(own.only() ? 'you maybe' : 'you', '')).textContent = text; now.classList.toggle('asked', own.only()); now = null; scrollDown(); role === 'phone' && !far ? surely({ t: 'say', text }) : send({ t: 'say', text }); },
    not() { now?.remove(); now = null; },
    failed(why) { stopTalking(); line('note', why); if (aside) send({ t: 'trouble', text: why }); },
    waiting(gone) {
      const text = gone ? 'The internet is gone, so I can’t hear you. I’ll listen again as soon as it’s back.' : 'The internet is back. I’m listening again.';
      line('note', text); scrollDown(); if (aside) send({ t: 'trouble', text, still: true });
    },
  };
  far = role === 'phone';
  if (far) send({ t: 'ears', language: speech.language() }); else speech.listen(source, hears);
}
// The iPhone didn't begin to speak. Try once more by itself, then ask for a tap: right after one it always may.
let silences = 0;
function silent() {
  if (silences++ === 0) return speech.again();
  const p = line('note', ''), b = document.createElement('button');
  b.textContent = 'Tap to hear me'; b.onclick = () => { p.remove(); silences = 0; speech.again(); };
  p.append(b); scrollDown();
}
function stopTalking(tell = true) {
  speech.deaf(); speech.hush(); hold(''); $('hold').hidden = true;
  closeMic(); awake?.release(); awake = null; far = false;
  talking = false; android?.talking(false); level(0); voice(false); player.hush(); speaker?.port.postMessage('hush');
  if (tell) send({ t: 'voice', on: false });
  if (laptopSound) session('playback');
  $('orb').setAttribute('aria-pressed', 'false'); $('orb').setAttribute('aria-label', 'Start talking');
  if (tell) status('Ready');
}
// While it works, other people's voices could get in its way. So it goes on with the task and doesn't listen, until the task is over or it has a question.
let held = ''; // task: until this one is over, asked: it listens for your answer and rests again then, you: until you tap again
function hold(why) {
  const on = why === 'task' || why === 'you';
  if (why !== held && talking) send({ t: 'hold', on });
  held = why; stream?.getAudioTracks().forEach((t) => { t.enabled = !on; });
  document.body.classList.toggle('held', on); if (on) { if (phase !== 'working') hears?.not(); level(0); }
  $('hold').setAttribute('aria-pressed', on); $('hold').lastElementChild.textContent = on ? 'Tap to listen again' : 'Hold';
  $('hold').title = on ? '' : 'Stop listening while I go on with the task';
}
$('hold').onclick = () => hold(held === 'task' || held === 'you' ? '' : phase === 'working' ? 'task' : 'you');
$('orb').onclick = () => (talking ? stopTalking() : startTalking());

// ---- controls --------------------------------------------------------------
$('say').onsubmit = (e) => { e.preventDefault(); const text = $('text').value.trim(); if (!text) return; ask(text); $('text').value = ''; };
$('write').onclick = () => { const on = document.body.classList.toggle('writing'); $('write').setAttribute('aria-expanded', on); if (on) $('text').focus(); };
$('install').hidden = app;
$('stop').onclick = () => surely({ t: 'stop' }, $('stop'));
$('eyes').onclick = () => send({ t: 'eyes', on: $('eyes').getAttribute('aria-pressed') !== 'true' });
$('settings').onclick = (e) => { if (e.target === $('settings')) $('settings').close(); }; // a tap beside it
$('open-settings').onclick = () => { $('voice').replaceChildren(...(voices.length ? voices.map((v) => new Option(v.name, v.id, false, v === reader())) : speech.voices().map((v) => new Option(v.name, v.name, false, v === speech.chosenVoice())))); $('language').value = speech.language(); $('settings').showModal(); };
$('key-form').onsubmit = (e) => { e.preventDefault(); if ($('key').value.trim()) { $('key-note').textContent = 'Checking it with Google…'; send({ t: 'set_key', key: $('key').value }); } };
$('pair').onclick = () => send({ t: 'pair' });
$('autostart').onchange = ({ target }) => send({ t: 'autostart', on: target.checked });
$('quit').onclick = ({ target }) => { // it asks once more, because the iPhone can't turn it on again
  if (target.dataset.sure) return send({ t: 'quit' });
  const name = target.textContent; target.dataset.sure = 'yes'; target.textContent = 'Sure? Your phone can’t start me again';
  setTimeout(() => { delete target.dataset.sure; target.textContent = name; }, 5000);
};
$('unpair').onclick = () => send({ t: 'unpair' });
for (const r of document.getElementsByName('mind')) r.onchange = () => { for (const other of document.getElementsByName('mind')) other.disabled = true; send({ t: 'mind', mind: r.value, command: $('agent-command').value }); };
$('agent-form').onsubmit = (e) => { e.preventDefault(); send({ t: 'mind', mind: 'other', command: $('agent-command').value }); };
for (const r of document.getElementsByName('phone-app')) r.onchange = () => send({ t: 'phone_app', app: r.value });
$('limit').onclick = () => plan.open(send);
$('claude-model').onchange = ({ target }) => send({ t: 'claude_model', model: target.value });
function showCreature(where) { $('creature').value = where; orb.use(where === 'off'); orb.leave(false); tellPlace(); }
function tellPlace() { // so that it can set off from here to the desktop
  const box = $('orb').getBoundingClientRect(), d = devicePixelRatio;
  if (role === 'laptop' && !aside) send({ t: 'place', x: Math.round((box.x + box.width / 2) * d), up: Math.round((innerHeight - box.y - box.height / 2) * d) });
}
new ResizeObserver(tellPlace).observe($('orb')); addEventListener('resize', tellPlace);
$('creature').onchange = ({ target }) => send({ t: 'creature', where: target.value });
$('hey').onchange = ({ target }) => send({ t: 'hey', on: target.checked });
let naming = false; // you are teaching it its name
$('teach-name').onclick = () => { send({ t: 'teach_name', on: !naming }); };
$('own-pointer').onchange = ({ target }) => send({ t: 'own_pointer', on: target.checked });
async function sample() {
  on.hush();
  if (!voices.length) return speech.speak('This is how I sound.');
  if (!talking) session('playback');
  sampling = performance.now() + 5000; await openAudio(); openSpeaker(); send({ t: 'sample', voice: reader().id });
}
$('voice').onchange = ({ target }) => { if (voices.length) store.reader = target.value; else speech.chooseVoice(target.value); sample(); };
$('hear-voice').onclick = sample;

// Which way can be heard on this iPhone? It says a number each way, with the microphone on, because that is when an iPhone goes quiet.
let checking = false;
$('sound-check').onclick = async () => {
  if (checking || !voices.length) return;
  if (talking) stopTalking();
  checking = true; on.hush(); session('play-and-record');
  const box = $('check-note'), before = way, facts = { icon: app, session: navigator.audioSession?.type ?? 'none', ways: {} };
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
  box.textContent = 'Listen, and push the volume up. I’ll say four numbers…';
  try {
    player.unlock('call'); await openAudio(); openSpeaker();
    let used = await navigator.mediaDevices.getUserMedia(MICROPHONE); await pause(400);
    for (const [i, one] of player.WAYS.entries()) {
      if (one === 'quiet') { used.getTracks().forEach((t) => t.stop()); session('playback'); await pause(300); }
      through(one); if (audio.state !== 'running') await Promise.race([audio.resume(), pause(500)]);
      box.textContent = `Number ${i + 1}…`; sampling = performance.now() + 5000; send({ t: 'sample', voice: reader().id, number: i + 1 });
      const asked = performance.now(); let began = 0;
      while (performance.now() - asked < 5000) { await pause(30); if (playing) began ||= performance.now(); else if (began) break; }
      facts.ways[one] = [began ? Math.round(performance.now() - began) : 0, audio.state, audio.sampleRate]; await pause(500);
    }
    box.textContent = 'Which one did you hear best?';
    box.append(document.createElement('br'), ...[1, 2, 3, 4, 0].map((n) => Object.assign(document.createElement('button'), { type: 'button', textContent: n || 'None', onclick: () => {
      through(n ? player.WAYS[n - 1] : before); if (n) store.way = way;
      send({ t: 'sound_check', heard: n, facts });
      box.textContent = n ? 'Good. That’s how I’ll speak from now on.' : 'Then something on the phone keeps it silent. Swipe down from the top: turn off silent mode (the bell) and Bluetooth, push the volume up, and try again.';
    } })));
  } catch (error) { box.textContent = `That didn’t work: ${error.message}`; send({ t: 'sound_check', heard: -1, facts: { ...facts, error: `${error.name} ${error.message}` } }); } finally { checking = false; if (!playing) audio?.suspend(); }
};
$('language').onchange = ({ target }) => { speech.chooseLanguage(target.value); sendReader(); if (talking) { stopTalking(); startTalking(); } };
log.start(send); about.start(send); own.start(send, forLesson);
$('settings').addEventListener('close', () => { $('qr').replaceChildren(); if (naming) $('teach-name').click(); if (!$('lesson').hidden) { send({ t: 'teach', on: false }); own.stop(); } });
document.querySelectorAll('[data-key]').forEach((b) => { b.onclick = () => send({ t: 'keys', keys: b.dataset.key, at: Date.now() }); });
$('right-click').onclick = (e) => e.target.setAttribute('aria-pressed', e.target.getAttribute('aria-pressed') !== 'true');

// ---- the laptop screen ---------------------------------------------------------
const canvas = $('view'), paint = canvas.getContext('2d');
let zoom = { s: 1, x: 0, y: 0 }, cursor = { x: -1, y: -1 };
const watch = (on) => send({ t: 'view', on, width: Math.min(1920, Math.round(innerWidth * devicePixelRatio)) });
document.addEventListener('visibilitychange', () => {
  if (role !== 'phone') return;
  lookNow(); watch(!document.hidden);
  if (!document.hidden && talking) hearAgain();
});

async function draw(bytes) {
  const read = () => createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
  try {
    const picture = await read().catch(read); // Safari now and then fails at the first try
    if (canvas.width !== picture.width || canvas.height !== picture.height) { canvas.width = picture.width; canvas.height = picture.height; }
    paint.drawImage(picture, 0, 0); picture.close(); $('screen-note').hidden = true; place();
  } catch (error) { console.log('A picture was lost:', error.message); } finally { send({ t: 'seen' }); }
}
// The picture as large as it fits, and where that leaves room, in the middle.
function room() {
  const w = $('stage').clientWidth, h = $('stage').clientHeight, wide = canvas.width / canvas.height;
  return { w, h, pw: Math.min(w, h * wide), ph: Math.min(h, w / wide) };
}
function place() {
  const { w, h, pw, ph } = room(), within = (at, size, all) => (size <= all ? (all - size) / 2 : Math.min(0, Math.max(all - size, at)));
  zoom.s = Math.min(6, Math.max(1, zoom.s)); zoom.x = within(zoom.x, pw * zoom.s, w); zoom.y = within(zoom.y, ph * zoom.s, h);
  canvas.style.width = `${pw}px`; canvas.style.transform = `translate(${zoom.x}px,${zoom.y}px) scale(${zoom.s})`;
  $('pointer').style.transform = `translate(${50 + zoom.x + cursor.x * pw * zoom.s}px,${zoom.y + cursor.y * ph * zoom.s}px)`;
  $('fill').textContent = zoom.s > 1 ? 'Zoom out' : 'Zoom in';
}
$('fill').onclick = () => { // the whole height, around the pointer. Again: the whole picture
  const { w, h, pw, ph } = room(), s = zoom.s > 1 ? 1 : Math.max(2, h / ph);
  zoom = { s, x: w / 2 - Math.max(0, cursor.x) * pw * s, y: h / 2 - Math.max(0, cursor.y) * ph * s }; place();
};
const fingers = new Map(); let gesture = null;
const spot = (px, py) => { const r = $('stage').getBoundingClientRect(), { pw, ph } = room(); return { x: (px - r.left - zoom.x) / (pw * zoom.s), y: (py - r.top - zoom.y) / (ph * zoom.s) }; };
const inside = ({ x, y }) => x >= 0 && x <= 1 && y >= 0 && y <= 1;
const pair = () => { const [a, b] = [...fingers.values()]; return { d: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }; };
$('stage').addEventListener('pointerdown', (e) => {
  $('stage').setPointerCapture(e.pointerId); fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (fingers.size === 1) gesture = { kind: 'tap', x: e.clientX, y: e.clientY, t: Date.now() };
  if (fingers.size === 2) gesture = { kind: 'two', from: pair(), last: pair(), carry: 0 };
});
$('stage').addEventListener('pointermove', (e) => {
  if (!fingers.has(e.pointerId) || !gesture) return;
  fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (gesture.kind === 'tap' && Math.hypot(e.clientX - gesture.x, e.clientY - gesture.y) > 10) gesture.kind = zoom.s > 1 ? 'pan' : 'drag';
  if (gesture.kind === 'pan') { zoom.x += e.clientX - (gesture.px ?? gesture.x); zoom.y += e.clientY - (gesture.py ?? gesture.y); gesture.px = e.clientX; gesture.py = e.clientY; place(); }
  if (gesture.kind === 'two' || gesture.kind === 'pinch' || gesture.kind === 'scroll') {
    const now = pair(), { from, last } = gesture;
    if (gesture.kind === 'two') { if (Math.abs(now.d - from.d) > 24) gesture.kind = 'pinch'; else if (Math.hypot(now.x - from.x, now.y - from.y) > 12) gesture.kind = 'scroll'; }
    if (gesture.kind === 'pinch') {
      const r = $('stage').getBoundingClientRect(), cx = now.x - r.left, cy = now.y - r.top, s = Math.min(6, Math.max(1, zoom.s * now.d / last.d));
      zoom.x = cx - (cx - zoom.x) * s / zoom.s; zoom.y = cy - (cy - zoom.y) * s / zoom.s; zoom.s = s; place();
    }
    if (gesture.kind === 'scroll') { gesture.carry += (now.y - last.y) / 22; const dy = Math.trunc(gesture.carry); if (dy) { gesture.carry -= dy; send({ t: 'scroll', dy, ...spot(from.x, from.y), at: Date.now() }); } }
    gesture.last = now;
  }
});
const lift = (e) => {
  if (!fingers.delete(e.pointerId) || !gesture || e.type === 'pointercancel') { gesture = fingers.size ? gesture : null; return; }
  if (gesture.kind === 'tap') {
    const right = $('right-click').getAttribute('aria-pressed') === 'true' || Date.now() - gesture.t > 550;
    const at = spot(gesture.x, gesture.y);
    if (inside(at)) { send({ t: 'tap', ...at, button: right ? 'right' : 'left', at: Date.now() }); $('right-click').setAttribute('aria-pressed', 'false'); }
  }
  if (gesture.kind === 'drag') { const a = spot(gesture.x, gesture.y), b = spot(e.clientX, e.clientY); if (inside(a) && inside(b)) send({ t: 'drag', x1: a.x, y1: a.y, x2: b.x, y2: b.y, at: Date.now() }); }
  gesture = fingers.size ? { kind: 'done' } : null;
};
$('stage').addEventListener('pointerup', lift); $('stage').addEventListener('pointercancel', lift);
new ResizeObserver(place).observe($('stage'));
connect();
