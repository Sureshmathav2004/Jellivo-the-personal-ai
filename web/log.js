// Reminders, the history, the fix list, and the modes in Settings.
const $ = (id) => document.getElementById(id);
let send, pushKey = '', mistakes = [];
const make = (tag, props = {}, ...inside) => { const e = Object.assign(document.createElement(tag), props); e.append(...inside); return e; };
const button = (text, onclick, className = '') => make('button', { type: 'button', textContent: text, className, onclick });
const day = (ts) => {
  const d = new Date(ts * 1000), away = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 864e5);
  return { 0: 'Today', 1: 'Tomorrow', [-1]: 'Yesterday' }[away] ?? d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' });
};
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
const EVERY = { day: 'Every day', weekday: 'Every weekday', week: 'Every week' };

export function welcome(m, app) {
  pushKey = m.push_key; $('read-reminders').checked = m.read_reminders; $('ask-meetings').checked = m.ask_meetings;
  reminders(m); town(m);
  if (m.role === 'phone') showPush(app);
}
export function start(sender) {
  send = sender;
  $('open-log').onclick = () => { send({ t: 'history' }); $('log').showModal(); };
  $('log').onclick = (e) => { if (e.target === $('log')) $('log').close(); };
  for (const r of document.getElementsByName('which')) r.onchange = () => { for (const name of ['reminders', 'history', 'wrong']) $(`in-${name}`).hidden = name !== r.value; };
  $('ask-meetings').onchange = ({ target }) => send({ t: 'ask_meetings', on: target.checked });
  $('read-reminders').onchange = ({ target }) => send({ t: 'read_reminders', on: target.checked });
  $('town-form').onsubmit = (e) => { e.preventDefault(); $('town-note').textContent = 'Looking for it…'; send({ t: 'town', town: $('town').value }); if (!$('town').value.trim()) $('town-note').textContent = ''; };
  $('push').onchange = ({ target }) => (target.checked ? turnOn() : turnOff());
  $('copy').onclick = copy;
  for (const b of document.querySelectorAll('.wipe')) b.onclick = () => {
    if (b.dataset.sure) { delete b.dataset.sure; b.textContent = b.dataset.name; return send({ t: b.dataset.wipe, id: null }); }
    b.dataset.name = b.textContent; b.dataset.sure = 'yes'; b.textContent = 'Sure? It can’t be brought back';
    setTimeout(() => { delete b.dataset.sure; b.textContent = b.dataset.name; }, 5000);
  };
}

// ---- reminders ---------------------------------------------------------------
export function reminders({ reminders: list, watches, meetings = [] }) {
  $('in-meetings').hidden = !meetings.length;
  $('meetings').replaceChildren(...meetings.map((r) => make('li', {},
    make('div', {}, make('b', { textContent: r.title }), make('small', { textContent: `${EVERY[r.every] ? `${EVERY[r.every]}, next ` : ''}${EVERY[r.every] ? day(r.at).toLowerCase() : day(r.at)} at ${clock(r.at)}, notes in ${r.notes_in === 'word' ? 'Word' : 'Notepad'}` })),
    button('Cancel', () => send({ t: 'meeting_cancel', id: r.id }), 'quiet'))));
  $('reminders').replaceChildren(...list.map((r) => make('li', {},
    make('div', {}, make('b', { textContent: r.text }), make('small', { textContent: `${EVERY[r.every] ? `${EVERY[r.every]}, next ` : ''}${EVERY[r.every] ? day(r.at).toLowerCase() : day(r.at)} at ${clock(r.at)}` })),
    button('Cancel', () => send({ t: 'remind_cancel', id: r.id }), 'quiet'))));
  if (!list.length) $('reminders').append(make('li', { textContent: 'None yet. Say “remind me at 6 to call mum”.' }));
  $('in-watches').hidden = !watches.length;
  $('watches').replaceChildren(...watches.map((w) => make('li', {}, make('b', { textContent: w.what }), button('Stop', () => send({ t: 'unwatch', id: w.id }), 'quiet'))));
}
export function card(m, later, done) {
  $(`ring-${m.id}`)?.remove();
  $('asks').append(make('div', { className: m.id < 0 ? 'ask said' : 'ask', id: `ring-${m.id}` }, make('h2', { textContent: m.text }), make('p', { textContent: m.note }),
    make('div', {}, ...(m.id < 0 ? [] : [button('In 10 minutes', later)]), button('Done', done, 'allow'))));
}

// ---- notifications on the iPhone ----------------------------------------------
const able = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
const subscription = async () => (await (await navigator.serviceWorker?.getRegistration())?.pushManager?.getSubscription()) ?? null;
const same = (sub) => { const k = sub.options?.applicationServerKey; return !k || btoa(String.fromCharCode(...new Uint8Array(k))).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '') === pushKey; };
async function showPush(app) {
  $('push').disabled = !able;
  if (!able) { $('push-note').textContent = window.jellivoAndroid ? 'The Android app can’t do this yet. The laptop still rings.' : app ? 'This needs iOS 16.4 or newer.' : 'This works in the icon on your Home Screen, not in Safari.'; return; }
  const sub = await subscription();
  $('push').checked = Boolean(sub && Notification.permission === 'granted' && same(sub));
  if (sub && Notification.permission === 'granted' && !same(sub)) { send({ t: 'push_off', endpoint: sub.endpoint }); return turnOn(); } // the laptop has a new key
  if ($('push').checked) send({ t: 'push_on', again: true, subscription: sub.toJSON() }); // the laptop may have forgotten it
}
async function turnOn() {
  $('push-note').textContent = 'One moment…';
  try {
    if (await Notification.requestPermission() !== 'granted') throw Error('To allow it, open the iPhone’s Settings, then Notifications, then the name of this icon.');
    await navigator.serviceWorker.register('sw.js');
    const { pushManager } = await navigator.serviceWorker.ready, old = await pushManager.getSubscription();
    if (old && !same(old)) await old.unsubscribe();
    const sub = await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: pushKey });
    send({ t: 'push_on', subscription: sub.toJSON() });
  } catch (error) { pushState({ on: false, note: error.message }); }
}
async function turnOff() {
  const sub = await subscription(); $('push-note').textContent = '';
  if (sub) { send({ t: 'push_off', endpoint: sub.endpoint }); await sub.unsubscribe(); }
}
export function pushState(m) { $('push').checked = m.on; $('push-note').textContent = m.on ? 'It’s on. A first one is on its way to you now.' : m.note; }

// ---- history and fix list -----------------------------------------------------
function entry(e, ...buttons) {
  const more = [...e.did, e.answer && `“${e.answer}”`, e.meant && `You meant: ${e.meant}`].filter(Boolean);
  return make('li', { className: 'entry' }, make('small', { textContent: e.asked ? `${clock(e.ts)}, on the ${e.place === 'iPhone' ? 'phone' : e.place}` : clock(e.ts) }), make('b', { textContent: e.asked || 'Reminder' }),
    ...more.map((text) => make('p', { textContent: text })), make('div', { className: 'row' }, ...buttons));
}
function byDay(list, show) {
  let last; return list.flatMap((e) => { const d = day(e.ts), head = d === last ? [] : [make('li', { className: 'day', textContent: d })]; last = d; return [...head, show(e)]; });
}
export function history(m) {
  mistakes = m.wrong; const noted = new Set(m.wrong.map((w) => w.ts));
  $('history').replaceChildren(...byDay(m.entries, (e) => entry(e,
    ...(!e.asked ? [] : [noted.has(e.ts) ? make('small', { textContent: 'On the fix list' }) : button('That was wrong', () => send({ t: 'mark_wrong', id: e.id }), 'quiet')]),
    button('Delete', () => send({ t: 'forget_history', id: e.id }), 'quiet'))));
  if (!m.entries.length) $('history').append(make('li', { textContent: 'Nothing yet.' }));
  $('wrong').replaceChildren(...byDay(m.wrong, (e) => entry(e, button('Delete', () => send({ t: 'forget_wrong', id: e.id }), 'quiet'))));
  $('copy').hidden = !m.wrong.length;
  for (const b of document.querySelectorAll('#log .wipe')) b.hidden = !(b.dataset.wipe === 'forget_wrong' ? m.wrong : m.entries).length;
}
async function copy() {
  const text = mistakes.map((e) => [`${new Date(e.ts * 1000).toLocaleString()} (${e.place})`, `I said: ${e.asked}`, `It did: ${e.did.join('; ') || 'nothing'}`, ...(e.how || []).map((how) => `Step: ${how}`), e.answer && `It said: ${e.answer}`, e.meant && `I meant: ${e.meant}`].filter(Boolean).join('\n')).join('\n\n');
  try { await navigator.clipboard.writeText(`Jellivo's fix list\n\n${text}`); $('copy').textContent = 'Copied'; } catch { $('copy').textContent = 'It couldn’t be copied'; }
  setTimeout(() => { $('copy').textContent = 'Copy the list'; }, 3000);
}

// ---- modes and the town ---------------------------------------------------------
export function routines(list = []) {
  if ($('routines').contains(document.activeElement)) return; // you are writing there
  $('routines').replaceChildren(...list.map((r) => {
    const forget = button('Delete', () => send({ t: 'forget', id: r.id }), 'quiet'), name = make('b', { textContent: r.name });
    if (!r.mode) return make('div', { className: 'mode' }, make('div', {}, name, forget), make('small', { textContent: `A routine you taught me, with ${r.steps} steps` }));
    const opens = make('input', { value: r.mode.opens.join(', '), placeholder: 'Apps or websites, with commas between them', ariaLabel: `What ${r.name} opens` });
    const volume = make('input', { type: 'number', min: 0, max: 100, value: r.mode.volume ?? '', placeholder: 'as it is', ariaLabel: `Volume in ${r.name}` });
    const save = button('Save', () => { send({ t: 'mode', id: r.id, opens: opens.value.split(','), volume: volume.value }); save.textContent = 'Saved'; });
    opens.oninput = volume.oninput = () => { save.textContent = 'Save'; };
    return make('div', { className: 'mode' }, make('div', {}, name, forget), opens, make('label', {}, 'Volume', volume, save));
  }));
}
export function town(m) { if (document.activeElement !== $('town')) $('town').value = m.town; }
export function townNote(m) { $('town-note').textContent = m.text; }
