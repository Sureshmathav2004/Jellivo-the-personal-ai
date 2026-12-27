// The card of a big job: what Jellivo has understood, your yes, and how far it is.
const $ = (id) => document.getElementById(id);
const make = (tag, props = {}, ...inside) => { const e = Object.assign(document.createElement(tag), props); e.append(...inside); return e; };
const NAMES = { asks: 'Shall I start?', aside: 'Kept for later', runs: 'Working on it', stopped: 'Not finished yet', over: 'All done' };
const SIGNS = { open: '○', done: '✓', failed: '✕', skipped: '–', waits: '!' };
const SAID = { open: 'open', done: 'done', failed: 'didn’t work', skipped: 'not needed', waits: 'needs you' };
const BUTTONS = {
  asks: [['Don’t', 'drop'], ['Later', 'later'], ['Start', 'start']], aside: [['Forget it', 'drop'], ['Start', 'start']],
  runs: [], stopped: [['Forget it', 'drop'], ['Go on', 'go on']], over: [['Close', 'close']],
};

export function show(m, send) {
  const card = $('job'); card.hidden = !m.state; if (!m.state) return;
  const now = m.state === 'runs' ? m.steps.findIndex((s) => s.state === 'open') : -1;
  const title = m.question || NAMES[m.state];
  const steps = m.steps.map((s, n) => make('li', { className: n === now ? 'now' : s.state },
    make('i', { textContent: SIGNS[s.state], ariaHidden: 'true' }), make('span', {}, s.what[0].toUpperCase() + s.what.slice(1), ...(s.note ? [make('small', { textContent: s.note })] : []), make('em', { textContent: `, ${n === now ? 'working on it' : SAID[s.state]}` }))));
  const buttons = BUTTONS[m.state].filter(([, what]) => !(m.question && what === 'start'))
    .map(([text, what], n, all) => make('button', { type: 'button', textContent: text, className: n === all.length - 1 && what !== 'drop' && what !== 'later' ? 'allow' : '', onclick: () => { if (what === 'close' || what === 'drop') card.hidden = true; send({ t: 'job', do: what }); } }));
  card.className = `ask ${m.state}`;
  card.replaceChildren(make('h2', { textContent: title }), make('p', { textContent: m.goal[0].toUpperCase() + m.goal.slice(1) }), make('ol', {}, ...steps),
    ...(m.state === 'asks' && m.guesses.length ? [make('p', { className: 'guess', textContent: m.guesses.join(' ') })] : []), ...(m.limit ? [make('p', { className: 'limit', textContent: m.limit })] : []), ...(buttons.length ? [make('div', {}, ...buttons)] : []));
}
