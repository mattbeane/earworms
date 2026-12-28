// The full songs made of a song: a card for each option, its form as a strip of parts to play from, and what was thought of it.
// Every part has a name to say (A2), so that one song can be made of several's best.
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...inside) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...inside);
  return node;
};
export const clock = (s) => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');

export function when(option) {
  const minutes = Math.max(1, Math.round((option.left ?? 0) / 60));
  const left = option.left == null ? '' : ', about ' + minutes + (minutes === 1 ? ' minute' : ' minutes') + ' to go';
  if (option.status === 'waiting') return 'Waiting its turn' + left;
  if (option.status === 'making')
    return (option.progress ? 'Playing it in, ' + Math.round(option.progress * 100) + '%' : 'Setting up the band') + left;
  if (option.status === 'failed') return 'It didn’t work: ' + option.error;
  if (option.status === 'stopped') return 'Stopped.';
  // No better than chance: the ears should know before they look for it.
  if (option.kept != null && option.kept < option.chance + 8) return 'Your tune got lost in this one.';
  return '';
}

const RATINGS = [
  ['share', 'I’d play it for someone'],
  ['fine', 'Fine'],
  ['no', 'Nope'],
];

export function fullPanel({ request, song, title, askPi, goTo, pause, error }) {
  const at = 'songs/' + song + '/full';
  // Its sound outlives a card that is drawn again.
  const players = new Map(),
    cards = new Map();
  let shown = '',
    timer,
    asking = false;

  function player(id) {
    if (!players.has(id)) {
      const audio = new Audio();
      audio.preload = 'none';
      for (const event of ['timeupdate', 'play', 'pause', 'ended', 'seeked']) audio.addEventListener(event, () => follow(id));
      audio.addEventListener('error', () => audio.src && error(Error('Option ' + id + ' could not be played.')));
      players.set(id, audio);
    }
    return players.get(id);
  }
  const hush = (but) => players.forEach((audio, id) => id !== but && audio.pause());
  function play(option, from) {
    const audio = player(option.id);
    pause();
    hush(option.id);
    const url = '/api/' + at + '/' + option.id + '/' + encodeURIComponent(saved(option)) + '.mp3?made=' + option.took;
    if (!audio.src.endsWith(url)) audio.src = url;
    if (from != null) {
      if (audio.readyState) audio.currentTime = from;
      else audio.addEventListener('loadedmetadata', () => (audio.currentTime = from), { once: true });
    }
    audio.play().catch((e) => e.name !== 'AbortError' && error(Error('Option ' + option.id + ' could not be played.')));
  }
  const saved = (option) => (title() + ' ' + option.id + ' ' + option.name).replaceAll(/[^\p{L}\p{N} '-]/gu, '').trim() || option.id;

  // Shows where the sound is, on the strip and beside it.
  function follow(id) {
    const card = cards.get(id),
      audio = players.get(id);
    if (!card || !audio) return;
    const { node, option } = card,
      t = audio.currentTime,
      on = !audio.paused;
    const button = node.querySelector('.full-play');
    button?.setAttribute('aria-label', (on ? 'Stop ' : 'Play ') + id);
    button?.setAttribute('aria-pressed', String(on));
    node.querySelectorAll('.form button').forEach((b, i) => {
      const { at: from } = option.parts[i],
        to = option.parts[i + 1]?.at ?? option.seconds;
      const done = Math.min(1, Math.max(0, (t - from) / (to - from)));
      b.style.setProperty('--done', done * 100 + '%');
      b.classList.toggle('now', on && t >= from && t < to);
    });
    const time = node.querySelector('.full-time');
    if (time) time.textContent = (t ? clock(t) + ' / ' : '') + clock(option.seconds);
  }

  async function act(path, method, body) {
    try {
      draw(await request(at + path, method, body && JSON.stringify(body)));
    } catch (e) {
      error(e);
    }
  }
  function made(option) {
    const { id } = option,
      ready = option.status === 'ready',
      busy = option.status === 'waiting' || option.status === 'making';
    const head = el(
      'div',
      { className: 'full-head' },
      ...(ready
        ? [el('button', { className: 'full-play', onclick: () => (player(id).paused ? play(option) : player(id).pause()) })]
        : []),
      el('h3', {}, el('b', { textContent: id }), ' ' + option.name),
      el('span', { className: 'full-time', textContent: clock(option.seconds) }),
    );
    const form = el('div', { className: 'form' });
    form.setAttribute('role', 'group');
    form.setAttribute('aria-label', 'Parts of ' + id);
    for (const p of option.parts) {
      const from = p.source === 'song' ? 'your own bars' : p.source ? 'from ' + p.source : 'new';
      const part = el(
        'button',
        { title: p.name + ', ' + p.bars + ' bars, ' + from + (p.words ? '\n\n' + p.words : ''), disabled: !ready },
        el('b', { textContent: p.part }),
        el('span', { textContent: p.name }),
      );
      part.style.flexGrow = p.bars;
      part.classList.toggle('mine', p.own);
      part.onclick = () => play(option, p.at);
      form.append(part);
    }
    const words = el('details', {}, el('summary', { textContent: 'Style and words' }), el('p', { textContent: option.style }));
    for (const p of option.parts)
      words.append(
        el('h4', { textContent: p.part + ' ' + p.name }),
        ...(p.words ? [el('p', { className: 'words', textContent: p.words })] : []),
        el('p', { className: 'chords', textContent: p.chords }),
      );
    const card = el('article', { className: 'option' }, head, form);
    card.dataset.option = id;
    const said = when(option);
    if (said) card.append(el('p', { className: 'full-status', textContent: said }));
    if (option.status === 'making') card.append(el('progress', { max: 1, value: option.progress || 0 }));
    if (ready) {
      const says = el('div', { className: 'says' });
      let chosen = option.rating;
      for (const [rating, textContent] of RATINGS) {
        const b = el('button', { textContent });
        b.setAttribute('aria-pressed', String(chosen === rating));
        b.onclick = () => {
          chosen = chosen === rating ? null : rating;
          [...says.children].forEach((each, i) => each.setAttribute('aria-pressed', String(RATINGS[i][0] === chosen)));
          act('/' + id, 'PUT', { rating: chosen });
        };
        says.append(b);
      }
      const note = el('input', { value: option.note, maxLength: 2000, placeholder: 'What do you dig? “The bridge, that riff in ' + id + '2…”' });
      note.setAttribute('aria-label', 'Note on ' + id);
      note.onchange = () => act('/' + id, 'PUT', { note: note.value });
      card.append(says, note);
    }
    const acts = el('div', { className: 'full-acts' });
    const add = (textContent, onclick, hint = '') =>
      acts.append(el('button', { className: 'flat', textContent, onclick, title: hint }));
    if (busy) add('Stop', () => act('/' + id + '/stop', 'POST', {}));
    else add(ready ? 'Another take' : 'Try again', () => act('/' + id + '/again', 'POST', {}), ready ? 'The same score played anew, as another option' : '');
    add(
      'Put on the staff',
      async () => {
        try {
          goTo((await request('songs/' + song + '/full-staff/' + id, 'POST', '{}')).song);
        } catch (e) {
          error(e);
        }
      },
      'Its notes, words and chords as a version of this song',
    );
    if (ready) {
      const url = '/api/' + at + '/' + id + '/' + encodeURIComponent(saved(option)) + '.mp3';
      acts.append(el('a', { className: 'flat', textContent: 'Save MP3', href: url, download: saved(option) + '.mp3' }));
    }
    let sure = false;
    add('Delete', (e) => {
      if (sure) {
        players.get(id)?.pause();
        return act('/' + id, 'DELETE');
      }
      sure = true;
      e.target.textContent = 'Delete ' + id + ' for good?';
      setTimeout(() => ((sure = false), (e.target.textContent = 'Delete')), 4000);
    });
    card.append(words, acts);
    return card;
  }

  function draw(state) {
    const now = JSON.stringify(state);
    clearTimeout(timer);
    const working = state.options.some((o) => o.status === 'waiting' || o.status === 'making');
    timer = setTimeout(look, working ? 2500 : 5000);
    if (now === shown) return;
    shown = now;
    $('fullMissing').hidden = state.maker === 'ready';
    $('fullHint').hidden = !state.options.some((o) => o.status === 'ready');
    const seen = new Set();
    for (const option of state.options) {
      seen.add(option.id);
      const old = cards.get(option.id),
        key = JSON.stringify(option);
      let node = old?.node;
      // A card someone is writing on is left alone: what they wrote is saved when they leave it.
      if (old?.key !== key && !(node && node.contains(document.activeElement) && document.activeElement.tagName === 'INPUT')) {
        node = made(option);
        if (old) {
          node.querySelector('details').open = old.node.querySelector('details').open;
          old.node.replaceWith(node);
        }
        cards.set(option.id, { node, option, key });
        if (option.status !== 'ready') players.get(option.id)?.pause();
        follow(option.id);
        if (!players.has(option.id)) node.querySelector('.full-play')?.setAttribute('aria-label', 'Play ' + option.id);
      }
      // The newest on top.
      if (!node.isConnected) $('options').prepend(node);
    }
    for (const [id, { node }] of cards)
      if (!seen.has(id)) {
        node.remove();
        cards.delete(id);
      }
  }
  async function look() {
    clearTimeout(timer);
    if (asking) return;
    if (document.hidden) return void (timer = setTimeout(look, 5000));
    asking = true;
    try {
      draw(await request(at));
    } catch {
      timer = setTimeout(look, 5000);
    } finally {
      asking = false;
    }
  }

  $('yolo').hidden = !askPi;
  $('yoloElsewhere').hidden = !!askPi;
  $('yolo').onsubmit = (e) => {
    e.preventDefault();
    askPi('yolo', song, $('steer').value.trim().slice(0, 500));
    $('steer').value = '';
    $('yoloSaid').textContent = 'Pi has it. Three options show up here once they’re written.';
    setTimeout(() => ($('yoloSaid').textContent = ''), 60000);
  };
  look();
  return { hush: () => hush() };
}
