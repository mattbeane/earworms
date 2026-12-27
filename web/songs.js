// The panel of every song: what waits to come in, a way to sing, drop or type a new one, and the shelf. Inside Pi each song
// also opens beside a conversation, or goes to Pi to be taken three ways.
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...inside) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...inside);
  return node;
};
const SOUND = /\.(midi?|musicxml|mxl|xml|m4a|qta|mp4|mp3|wav|aiff?|caf|flac|webm|ogg|aac)$/i;
const count = (n, one, many) => n + ' ' + (n === 1 ? one : many);

// Songs on the shelf apart, each version right after the song it is a version of.
export function sorted(songs) {
  const shown = songs.filter((s) => !s.shelved);
  const ids = new Set(shown.map((s) => s.song));
  const top = shown.filter((s) => !ids.has(s.version_of));
  return {
    shown: top.flatMap((s) => [s, ...shown.filter((v) => v.version_of === s.song)]),
    shelved: songs.filter((s) => s.shelved),
  };
}

export function songsPanel({ request, goTo, askPi, song, pause }) {
  const dialog = $('songs');
  let shelf = false,
    working = false,
    singing = null,
    asked = 0;
  const say = (text = '') => ($('songsSay').textContent = text);

  async function show() {
    const mine = ++asked;
    const [songs, inbox] = await Promise.all([request('songs'), request('waiting')]);
    // Asked again meanwhile: that answer is the newer one.
    if (mine !== asked) return;
    const { shown, shelved } = sorted(songs);
    const { waiting, places, inbox: folder } = inbox;
    const bring = el('button', { className: 'flat', textContent: 'Bring them in' });
    bring.onclick = () =>
      takeIn(waiting, ({ name }) => name, ({ id }) => request('waiting/' + id + '/import', 'POST', '{}'));
    $('waiting').hidden = !waiting.length;
    $('waiting').replaceChildren(
      el('span', { textContent: count(waiting.length, 'recording is', 'recordings are') + ' waiting' }),
      bring,
    );
    if (!working && !waiting.length && places.voice_memos !== 'ready')
      say('Voice memos: drag them from Voice Memos onto this page, or into ' + folder + '.');
    $('songList').replaceChildren(...[...shown, ...(shelf ? shelved : [])].map(row));
    $('showShelf').hidden = !shelved.length;
    $('showShelf').textContent = shelf ? 'Hide the shelf' : 'Show the shelf (' + shelved.length + ')';
  }
  function row(s) {
    const words = s.words || s.heard || (s.note === s.title ? '' : s.note);
    const facts = [
      count(s.bars, 'bar', 'bars'),
      '♩ ' + Math.round(s.bpm),
      count(s.voices.length, 'voice', 'voices'),
      new Date((s.recorded || s.made || s.changed) * 1000).toLocaleDateString([], { dateStyle: 'medium' }),
    ].join(' · ');
    const about = el(
      'button',
      { className: 'about', onclick: () => (s.song === song ? dialog.close() : goTo(s.song)) },
      el('b', { textContent: s.title }),
      ...(words ? [el('small', { textContent: words })] : []),
      el('small', { textContent: facts }),
    );
    const acts = el('div', { className: 'song-acts' });
    const add = (textContent, onclick, title = '') =>
      acts.append(el('button', { className: 'flat', textContent, title, onclick }));
    if (askPi) {
      add('Work on it with Pi', () => askPi('work', s.song), 'Opens it beside a conversation');
      add('Take it three ways', () => askPi('extrapolate', s.song), 'Pi makes three versions of it');
    }
    add(s.shelved ? 'Take down' : 'Shelve', async () => {
      await request('songs/' + s.song + '/shelf', 'POST', JSON.stringify({ shelved: !s.shelved }));
      await show();
    });
    const item = el('li', {}, about, acts);
    item.dataset.song = s.song;
    item.classList.toggle('version', !!s.version_of);
    item.classList.toggle('now', s.song === song);
    return item;
  }
  // One after another, saying which; one that fails is named, and the rest still come in.
  async function takeIn(items, nameOf, take) {
    if (working || !items.length) return;
    working = true;
    const failed = [],
      made = [];
    for (const [i, item] of items.entries()) {
      say('Listening to ' + nameOf(item) + (items.length > 1 ? ' (' + (i + 1) + ' of ' + items.length + ')…' : '…'));
      try {
        made.push(await take(item));
      } catch (e) {
        failed.push(nameOf(item) + ': ' + e.message);
      }
    }
    working = false;
    if (made.length === 1 && !failed.length) return goTo(made[0].song);
    say(failed.join('  '));
    await show();
  }
  const addFiles = (files) => {
    const sounds = [...files].filter((f) => /^(audio|video)\//.test(f.type) || SOUND.test(f.name));
    return takeIn(
      sounds,
      (f) => f.name,
      (f) =>
        request(
          'import?name=' + encodeURIComponent(f.name) + '&recorded=' + (f.lastModified || Date.now()) / 1000,
          'POST',
          f,
        ),
    );
  };
  async function sing() {
    if (singing) return singing.stop();
    pause();
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
    } catch {
      return say('The microphone isn’t available. Allow it for this page, or add a recording.');
    }
    const parts = [];
    singing = new MediaRecorder(stream);
    singing.ondataavailable = (e) => parts.push(e.data);
    singing.onstop = () => {
      const kind = singing.mimeType.includes('mp4') ? 'm4a' : 'webm';
      stream.getTracks().forEach((t) => t.stop());
      singing = null;
      $('singNew').textContent = 'Sing a new one';
      if (!dialog.open) return say();
      const when = new Date().toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
      addFiles([new File(parts, 'Sung ' + when.replaceAll(/[/:]/g, '.') + '.' + kind, { type: 'audio/' + kind })]);
    };
    singing.start();
    $('singNew').textContent = 'Done singing';
    say('Listening. Sing it, then press Done.');
  }

  const open = () => {
    if (!dialog.open) dialog.showModal();
    return show().catch((e) => say(e.message));
  };
  $('openSongs').onclick = () => {
    say();
    open();
  };
  $('closeSongs').onclick = () => dialog.close();
  dialog.onclose = () => singing?.stop();
  dialog.onclick = (e) => {
    if (e.target === dialog) dialog.close();
  };
  $('singNew').onclick = sing;
  $('addFiles').onchange = (e) => {
    addFiles(e.target.files);
    e.target.value = '';
  };
  $('scrap').onsubmit = async (e) => {
    e.preventDefault();
    const note = $('scrapLine').value.trim();
    if (!note) return;
    const title = note.split('\n')[0].slice(0, 96);
    try {
      await request('songs', 'POST', JSON.stringify({ title, note }));
      $('scrapLine').value = '';
      await show();
    } catch (error) {
      say(error.message);
    }
  };
  $('showShelf').onclick = () => {
    shelf = !shelf;
    show().catch((e) => say(e.message));
  };
  // A recording dropped anywhere on the page becomes a song.
  const carries = (e) => e.dataTransfer?.types.includes('Files');
  addEventListener('dragover', (e) => {
    if (!carries(e)) return;
    e.preventDefault();
    document.body.classList.add('dropping');
  });
  addEventListener('dragleave', (e) => {
    if (!e.relatedTarget) document.body.classList.remove('dropping');
  });
  addEventListener('drop', async (e) => {
    if (!carries(e)) return;
    e.preventDefault();
    document.body.classList.remove('dropping');
    const files = [...e.dataTransfer.files];
    await open();
    addFiles(files);
  });
}
