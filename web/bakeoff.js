// Songs to hear and rate without being told which model made them.
const make = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const status = document.getElementById('status');
const { songs, said } = await (await fetch('/api/bakeoff')).json();
const count = () => {
  const left = songs.filter((s) => !said[s.id]?.rating).length;
  status.textContent = !songs.length ? 'Nothing to hear yet.' : left ? `${left} of ${songs.length} to rate.` : 'All rated. Tell Pi you’re done.';
};
async function keep(id, change) {
  said[id] = { rating: null, note: '', ...said[id], ...change };
  const kept = await fetch('/api/bakeoff', {
    method: 'PUT',
    headers: { 'X-Earworms': 'local', 'Content-Type': 'application/json' },
    body: JSON.stringify({ song: id, ...said[id] }),
  }).catch(() => null);
  if (kept?.ok) count();
  else status.textContent = 'That could not be saved. Is Earworms running?';
}
function entry(song, letter) {
  const name = `${song.title}, ${song.take}, ${letter}`;
  const audio = make('audio', { controls: true, preload: 'none', src: '/api/bakeoff/' + song.id });
  audio.setAttribute('aria-label', name);
  audio.onplay = () => document.querySelectorAll('audio').forEach((other) => other !== audio && other.pause());
  const says = make('div', { className: 'says' });
  for (const [value, label] of [
    ['share', 'I’d play it for someone'],
    ['fine', 'Fine'],
    ['no', 'Nope'],
  ]) {
    const button = make('button', { textContent: label });
    button.setAttribute('aria-pressed', String(said[song.id]?.rating === value));
    button.onclick = () => {
      for (const each of says.children) each.setAttribute('aria-pressed', String(each === button));
      keep(song.id, { rating: value });
    };
    says.append(button);
  }
  const note = make('input', { placeholder: 'Anything to say?', value: said[song.id]?.note ?? '', maxLength: 2000 });
  note.setAttribute('aria-label', 'Note on ' + name);
  note.onchange = () => keep(song.id, { note: note.value });
  return make('div', { className: 'entry' }, make('strong', { textContent: letter }), audio, says, note);
}
for (const title of new Set(songs.map((s) => s.title))) {
  document.getElementById('songs').append(make('h2', { textContent: title }));
  for (const take of new Set(songs.map((s) => s.take))) {
    const pair = songs.filter((s) => s.title === title && s.take === take);
    if (!pair.length) continue;
    document
      .getElementById('songs')
      .append(make('h3', { textContent: `${take}: ${pair[0].style}` }), make('div', { className: 'pair' }, ...pair.map((s, i) => entry(s, 'AB'[i]))));
  }
}
count();
