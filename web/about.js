// What it knows about you: to see, put right and delete.
const $ = (id) => document.getElementById(id);
const make = (tag, props = {}, ...inside) => { const e = Object.assign(document.createElement(tag), props); e.append(...inside); return e; };
const button = (text, onclick, className = 'quiet') => make('button', { type: 'button', textContent: text, className, onclick });
const KINDS = { fact: 'You', person: 'People you know', preference: 'How you like things', meaning: 'What you mean by your words', 'how-to': 'How things are done here' };
let send;

export function start(sender) {
  send = sender;
  $('open-about').onclick = () => { $('note-note').textContent = ''; $('about').showModal(); };
  $('about').onclick = (e) => { if (e.target === $('about')) $('about').close(); };
  $('coders').onchange = ({ target }) => send({ t: 'coders', on: target.checked });
  $('copies').onchange = ({ target }) => send({ t: 'copies', on: target.checked });
  $('learn').onchange = ({ target }) => send({ t: 'learn', on: target.checked });
  $('note-form').onsubmit = (e) => {
    e.preventDefault(); const text = $('note').value.trim(); $('note-note').textContent = '';
    if (text) { send({ t: 'note', text }); $('note').value = ''; }
  };
}
export function coders(m) { $('coders').checked = m.on; }
export function copies(m) { $('copies').checked = m.on; }
export function learn(m) { $('learn').checked = m.on; }
export function note(m) { $('note-note').textContent = m.text; }

function entry(n) {
  const li = make('li', {}, make('span', { textContent: n.text }));
  const change = () => {
    const field = make('textarea', { value: n.text, rows: 3, ariaLabel: 'Change this note' });
    const back = () => li.replaceWith(entry(n));
    const save = () => { const text = field.value.trim(); field.remove(); back(); if (text && text !== n.text) send({ t: 'note', id: n.id, text }); };
    field.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } if (e.key === 'Escape') { e.preventDefault(); back(); } };
    li.className = 'changing';
    li.replaceChildren(field, make('div', { className: 'row' }, button('Save', save, 'strong'), button('Cancel', back)));
    field.focus();
  };
  li.append(make('div', { className: 'both' }, button('Change', change), button('Forget', () => send({ t: 'forget', id: n.id }))));
  return li;
}
export function notes({ notes: all, habits, ways = [] }) {
  all = all.filter((n) => n.kind !== 'routine');
  if (!$('known').querySelector('textarea')) { // else you are writing there
    $('known').replaceChildren(...Object.entries(KINDS).flatMap(([kind, name]) => {
      const mine = all.filter((n) => n.kind === kind);
      return mine.length ? [make('section', {}, make('h3', { textContent: name }), make('ul', { className: 'list' }, ...mine.map(entry)))] : [];
    }));
    if (!all.length) $('known').append(make('section', {}, make('p', { textContent: 'Nothing yet. I learn as you talk to me, or say “remember that…”.' })));
  }
  $('in-habits').hidden = !habits.length;
  $('habits').replaceChildren(...habits.map((h) => make('li', {}, make('span', { textContent: h.what }, make('small', { textContent: `${h.times} times` })), button('Forget', () => send({ t: 'habit', what: h.what })))));
  $('in-ways').hidden = !ways.length;
  $('ways').replaceChildren(...ways.map((w) => make('li', {}, make('span', { textContent: w.said }, make('small', { textContent: w.used ? `done ${w.used} time${w.used > 1 ? 's' : ''}` : 'learned' })), button('Forget', () => send({ t: 'way', id: w.id })))));
}

// ---- dictation, and watching you ------------------------------------------------
const NOW = {
  dictation: ['Writing what you say', 'Say “send it” to send, “scratch that” to take the last bit out, and “stop dictation” when you’re done.'],
  job: ['Tell me everything', 'Say it in your own words, with breaks if you like, then say “that’s all”. I tell you what I understood before I begin.'],
  lesson: ['Watching how you do it', 'Do the job as usual, then say “done”. I never record passwords.'],
};
export function doing(what) {
  $('doing').hidden = !what; if (!what) return;
  const [title, text] = NOW[what], done = { lesson: ['Done', 'done'], job: ['That’s all', 'that’s all'] }[what];
  $('doing').replaceChildren(make('h2', { textContent: title }), make('p', { textContent: text }),
    make('div', {}, ...(done ? [button('Cancel', () => send({ t: 'stop' }), ''), button(done[0], () => send({ t: 'say', text: done[1] }), 'allow')] : [button('Stop dictation', () => send({ t: 'stop' }), 'allow')])));
}
