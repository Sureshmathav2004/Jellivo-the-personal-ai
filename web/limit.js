// What is left of your Claude plan's limit: a small ring at the top, and the whole of it under Settings.
const $ = (id) => document.getElementById(id);
const make = (tag, props = {}, ...inside) => { const e = Object.assign(document.createElement(tag), props); e.append(...inside); return e; };

export function show(m) {
  const ring = $('limit'), known = m.left != null;
  ring.hidden = $('left').hidden = !known; if (!known) return;
  ring.style.setProperty('--left', m.left); ring.classList.toggle('low', m.low);
  ring.firstElementChild.textContent = `${m.left}%`;
  ring.title = ring.ariaLabel = `${m.left}% of your Claude limit is left`;
  $('left').querySelector('ul').replaceChildren(...m.rows.map((r) => make('li', {}, make('span', {}, make('b', { textContent: `${r.name}: ${r.left}% left` }), ...(r.until ? [make('small', { textContent: `Full again ${r.until}` })] : [])),
    make('progress', { max: 100, value: r.left, className: r.left <= 15 ? 'low' : '', ariaLabel: `${r.name}: ${r.left}% left` }))));
}

export function open(send) {
  send({ t: 'limit' }); // the newest numbers
  $('open-settings').click(); $('left').scrollIntoView({ block: 'start' });
}
