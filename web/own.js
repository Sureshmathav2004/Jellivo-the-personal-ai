// Only your voice: teaching it, switching it on and off, deleting it.
const $ = (id) => document.getElementById(id);
let here = 'laptop', state = { on: false, places: [] }, mic, sure = 0;

// mic(on): opens and closes the microphone for the lesson.
export function start(send, microphone) {
  mic = microphone;
  $('teach-voice').onclick = async () => {
    $('own-note').textContent = '';
    try { await mic(true); } catch (error) { return show(error.name === 'NotAllowedError' ? 'I need the microphone. Allow it for this page and try again.' : `The microphone didn’t start: ${error.message}`); }
    send({ t: 'teach', on: true });
  };
  $('lesson').querySelector('button').onclick = () => { send({ t: 'teach', on: false }); stop(); };
  $('only-me').onchange = ({ target }) => send({ t: 'only_me', on: target.checked });
  $('forget-voice').onclick = ({ target }) => { // it asks once more
    clearTimeout(sure);
    if (target.dataset.sure) { delete target.dataset.sure; target.textContent = 'Delete my voice'; return send({ t: 'forget_voice' }); }
    target.dataset.sure = 'yes'; target.textContent = 'Sure? Tap again';
    sure = setTimeout(() => { delete target.dataset.sure; target.textContent = 'Delete my voice'; }, 5000);
  };
}
export function stop() { if ($('lesson').hidden) return; mic(false); show(); }
export function welcome(m) { here = m.role !== 'phone' ? 'laptop' : /Android/.test(navigator.userAgent) ? 'Android phone' : 'iPhone'; know(m.my_voice); }
export function know(m) { state = m; show(); }
export const only = () => state.on;

function show(note) {
  const known = state.places.length > 0, elsewhere = known && !state.places.includes(here);
  $('lesson').hidden = true; $('only').hidden = $('forget-voice').hidden = !known; $('teach-voice').hidden = false;
  $('only-me').checked = state.on;
  $('teach-voice').textContent = !known ? 'Teach Jellivo my voice' : elsewhere ? `Teach it on this ${here} too` : 'Teach it again';
  $('own-note').textContent = note ?? (!known ? 'Read six short sentences aloud, once. Then I listen only to you. I keep numbers that describe your voice on this laptop, never a recording. It isn’t a lock: a recording of you could get through.'
    : elsewhere ? `I learned your voice on the ${state.places[0]}. This ${here} hears you a little differently, so six sentences here make it surer.`
      : 'If I ever leave you out by mistake, press “That was me”. If somebody else gets through, say “that wasn’t me”. I learn from both. Anybody can say “stop”.');
}
export function lesson(m) {
  if (m.done) { mic(false); return show('Done. From now on I listen only to you.'); }
  const [step, text, bar, note] = $('lesson').children;
  $('lesson').hidden = false; $('only').hidden = $('teach-voice').hidden = $('forget-voice').hidden = true; $('own-note').textContent = '';
  step.textContent = `Read this aloud. ${m.step + 1} of ${m.of}`; text.textContent = m.text; bar.value = m.heard; note.textContent = m.note;
}
