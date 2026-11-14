// Run with: node --test app/test_folder_selection_ui.cjs
// Exercise the actual page script with a local DOM/API double; no network or key.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, 'web/index.html'), 'utf8')
  .split('<script>')[1].split('// ?q=')[0];
const small = 'C:\\examples\\demo-pequena';
const large = 'C:\\examples\\demo-folder';

function page(respond) {
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) {
      const classes = new Set();
      if (id === '#viewIndex' || id === '#viewSearch') classes.add('hidden');
      const node = {
        textContent: '', innerHTML: '', value: '', disabled: false, title: '', style: {},
        classList: {
          add: value => classes.add(value),
          remove: value => classes.delete(value),
          contains: value => classes.has(value),
          toggle(value, on) {
            if (on === undefined) on = !classes.has(value);
            if (on) classes.add(value); else classes.delete(value);
          },
        },
        get offsetParent() { return classes.has('hidden') ? null : {}; },
        querySelector: sub => element(id + sub),
        querySelectorAll: () => [],
        removeAttribute(name) { delete this[name]; },
        focus() {},
      };
      elements.set(id, node);
    }
    return elements.get(id);
  }
  const chips = ['all', 'pdf'].map(type => {
    const chip = element(`.chip-${type}`);
    chip.dataset = {type};
    return chip;
  });
  const requests = [];
  const context = vm.createContext({
    document: {querySelector: element, querySelectorAll: selector => selector === '.chip' ? chips : []},
    URL: {createObjectURL: file => `blob:test-${file.name}`},
    addEventListener() {},
    prompt() { throw new Error('Unexpected manual fallback'); },
    fetch: async (url, opts) => {
      const body = typeof opts?.body === 'string' ? JSON.parse(opts.body) : opts?.body ?? null;
      requests.push({url, body});
      const reply = await respond(url, body);
      return {ok: true, json: async () => reply};
    },
  });
  vm.runInContext(source, context);
  return {element, requests, chips, run: code => vm.runInContext(code, context)};
}

function oldStatus(phase = 'Error') {
  return {model: 'ready', online: true, index: {folder: large, name: 'demo-folder'},
    progress: {active: false, phase, folder: large, error: 'previous error'}};
}

test('pick then Index submits exactly the displayed folder despite polling an old job', async () => {
  let finish;
  const view = page((url, body) => {
    if (url === '/pick-folder') return {folder: small};
    if (url === '/folder-info') {
      assert.equal(body.folder, small);
      return {folder: small, name: 'demo-pequena', files: 7, images: 4, pdfs: 3};
    }
    if (url === '/status') return oldStatus();
    if (url === '/index') return new Promise(resolve => {finish = resolve;});
    throw new Error(url);
  });
  await view.run('pick()');
  await view.run('poll()');
  assert.equal(view.element('#selectedFolder').textContent, small);
  assert.equal(view.element('#folderName').textContent, 'demo-pequena');
  assert.match(view.element('#phase').textContent, /^7 archivos/);
  const started = view.run('startIndexing()');
  await view.run('startIndexing()'); // A double click must not submit another request.
  await view.run('poll()');
  const posts = view.requests.filter(r => r.url === '/index');
  assert.equal(posts.length, 1);
  assert.equal(posts[0].body.folder, small);
  finish({ok: true, folder: small});
  await started;
});

test('cancel does not submit any folder for indexing', async () => {
  const view = page(url => {
    assert.equal(url, '/pick-folder');
    return {folder: null};
  });
  await view.run('pick()');
  await view.run('startIndexing()');
  assert.equal(view.requests.length, 1);
});

test('active progress identifies the current folder, not the previous index', async () => {
  const view = page(url => {
    assert.equal(url, '/status');
    return {...oldStatus(), progress: {
      active: true, folder: small, phase: 'Reading images', images: 4, pdfs: 3, done: 1, total: 9,
    }};
  });
  await view.run('poll()');
  assert.equal(view.element('#selectedFolder').textContent, small);
  assert.equal(view.element('#folderName').textContent, 'demo-pequena');
  assert.equal(view.element('#indexTitle').textContent, 'demo-pequena');
});

function ragStatus(folder = small, revision = 'rev-a') {
  return {...oldStatus(), index: {folder, name: 'demo', revision},
    progress: {active: false}, rag: {model: 'test-model', ready: true, max_sources: 6, reasoning_enabled: true}};
}

test('second box submits its own question and scope once; generated HTML is displayed as text', async () => {
  let finish;
  const view = page(url => {
    assert.equal(url, '/ask');
    return new Promise(resolve => { finish = resolve; });
  });
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
  view.element('#q').value = 'first box search';
  view.element('#ragQuestion').value = '¿Qué plan cuesta 99?';
  const pending = view.run('askDocuments()');
  await view.run('askDocuments()');
  assert.equal(view.requests.length, 1);
  assert.deepEqual(view.requests[0].body, {question: '¿Qué plan cuesta 99?', folder: small, revision: 'rev-a'});
  finish({answer: '<img src=x onerror=alert(1)> [S1]', sources: [{
    citation: 'S1', rel: '<script>.jpg', page: 0,
  }], sufficient: true, examined: 1, ms: 100, cost_usd: 0, folder: small, revision: 'rev-a'});
  await pending;
  assert.equal(view.element('#ragAnswer').textContent, '<img src=x onerror=alert(1)> [S1]');
  assert.equal(view.element('#ragAnswer').innerHTML, '');
  assert.ok(view.element('#ragSources').innerHTML.includes('&lt;script&gt;'));
  assert.equal(view.element('#q').value, 'first box search');
  assert.equal(view.element('#btnAsk').disabled, false);
  assert.match(view.element('#ragModel').textContent, /razonamiento activado/);
});

test('answer arriving after a folder switch is discarded', async () => {
  let finish;
  const view = page(() => new Promise(resolve => { finish = resolve; }));
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
  view.element('#ragQuestion').value = 'pregunta';
  const pending = view.run('askDocuments()');
  await view.run(`status = ${JSON.stringify(ragStatus(large, 'rev-b'))}; updateRagStatus();`);
  finish({answer: 'obsolete', sources: [], folder: small, revision: 'rev-a'});
  await pending;
  assert.equal(view.element('#ragAnswer').textContent, '');
  assert.ok(view.element('#ragScope').textContent.includes(large));
});

test('a new revision clears previous answer and disables questions during indexing', async () => {
  const view = page(() => { throw new Error('No request expected'); });
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
  view.element('#ragAnswer').textContent = 'old answer';
  await view.run(`status = ${JSON.stringify(ragStatus(small, 'rev-b'))}; updateRagStatus();`);
  assert.equal(view.element('#ragAnswer').textContent, '');
  await view.run('status.progress.active = true; updateRagStatus();');
  assert.equal(view.element('#btnAsk').disabled, true);
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
}

function searchReply(name = 'ticket.jpg') {
  return {results: [{id: 0, name, rel: name, type: 'photo', similarity: 0.8}], ms: 10};
}

function ragReply(answer = 'Respuesta actual [S1]') {
  return {answer, sufficient: true, sources: [{
    id: 0, name: 'ticket.jpg', rel: 'ticket.jpg', type: 'photo', citation: 'S1', rag: true,
    folder: small, revision: 'rev-a',
  }], examined: 1, ms: 100, folder: small, revision: 'rev-a'};
}

test('asking clears search cards, image query and viewer while preserving both inputs', async () => {
  const response = deferred();
  const view = page(() => response.promise);
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();
    results = ${JSON.stringify(searchReply().results)}; last = {mode:'similar', id:0, name:'ticket.jpg'};
    paint(results); openViewer(results[0]);`);
  view.element('#q').value = 'texto que quiero conservar';
  view.element('#ragQuestion').value = '¿Cuánto cuesta un kilo?';
  view.element('#info').textContent = '1 result';
  view.element('#queryImageSrc').src = '/thumb/0';
  view.element('#queryImageText').textContent = 'Similar to ticket.jpg';
  const pending = view.run('askDocuments()');
  assert.equal(view.element('#grid').innerHTML, '');
  assert.equal(view.element('#info').textContent, '');
  assert.equal(view.run('results.length'), 0);
  assert.equal(view.run('last'), null);
  assert.equal(view.element('#queryImage').classList.contains('hidden'), true);
  assert.equal(view.element('#queryImageSrc').src, undefined);
  assert.equal(view.element('#queryImageText').textContent, '');
  assert.equal(view.element('#veil').classList.contains('hidden'), true);
  view.chips[1].onclick(); // Filtering must not restart the cleared search.
  assert.equal(view.requests.length, 1);
  response.resolve(ragReply());
  await pending;
  assert.equal(view.element('#q').value, 'texto que quiero conservar');
  assert.equal(view.element('#ragQuestion').value, '¿Cuánto cuesta un kilo?');
  assert.match(view.element('#ragAnswer').textContent, /Respuesta actual/);
});

for (const [mode, command, endpoint] of [
  ['text', 'search()', '/search?'],
  ['image', "searchWithImage({name:'query.jpg'})", '/search-image?'],
  ['similar', "similar(0, 'ticket.jpg')", '/similar?'],
]) {
  test(`${mode} search clears answer, sources and viewer and preserves entered text`, async () => {
    const response = deferred();
    const view = page(url => {
      if (url === '/ask') return ragReply();
      assert.ok(url.startsWith(endpoint));
      return response.promise;
    });
    await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
    view.element('#q').value = 'mi búsqueda';
    view.element('#ragQuestion').value = 'mi pregunta';
    await view.run('askDocuments();');
    await view.run('openViewer(ragSources[0]);');
    assert.ok(view.element('#ragSources').innerHTML);
    const pending = view.run(command);
    assert.equal(view.element('#ragAnswer').textContent, '');
    assert.equal(view.element('#ragSources').innerHTML, '');
    assert.equal(view.run('ragSources.length'), 0);
    assert.equal(view.element('#veil').classList.contains('hidden'), true);
    assert.equal(view.element('#btnAsk').disabled, false);
    assert.doesNotMatch(view.element('#ragStatus').textContent, /fuentes examinadas/);
    response.resolve(searchReply());
    await pending;
    assert.match(view.element('#grid').innerHTML, /ticket.jpg/);
    assert.equal(view.element('#q').value, 'mi búsqueda');
    assert.equal(view.element('#ragQuestion').value, 'mi pregunta');
    // Filters share the same submit path and also clear obsolete RAG content.
    view.element('#ragAnswer').textContent = 'obsolete answer';
    view.chips[1].onclick();
    assert.equal(view.element('#ragAnswer').textContent, '');
    assert.ok(view.requests.at(-1).url.includes('type=pdf'));
  });
}

for (const outcome of ['success', 'error']) {
  test(`late search ${outcome} cannot reappear after asking`, async () => {
    const old = deferred();
    const view = page(url => url === '/ask' ? ragReply() : old.promise);
    await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
    view.element('#q').value = 'búsqueda antigua';
    view.element('#ragQuestion').value = 'pregunta actual';
    const pending = view.run('search()');
    await view.run('askDocuments()');
    if (outcome === 'success') old.resolve(searchReply('obsolete.jpg'));
    else old.reject(new Error('obsolete search error'));
    await pending;
    assert.equal(view.element('#grid').innerHTML, '');
    assert.equal(view.element('#info').textContent, '');
    assert.equal(view.run('results.length'), 0);
    assert.match(view.element('#ragAnswer').textContent, /Respuesta actual/);
  });

  test(`late RAG ${outcome} cannot reappear after searching`, async () => {
    const old = deferred();
    const view = page(url => url === '/ask' ? old.promise : searchReply('current.jpg'));
    await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
    view.element('#q').value = 'búsqueda actual';
    view.element('#ragQuestion').value = 'pregunta antigua';
    const pending = view.run('askDocuments()');
    await view.run('search()');
    if (outcome === 'success') old.resolve(ragReply('obsolete answer [S1]'));
    else old.reject(new Error('obsolete RAG error'));
    await pending;
    assert.equal(view.element('#ragAnswer').textContent, '');
    assert.equal(view.element('#ragSources').innerHTML, '');
    assert.doesNotMatch(view.element('#ragStatus').textContent, /obsolete/);
    assert.equal(view.element('#btnAsk').disabled, false);
    assert.match(view.element('#grid').innerHTML, /current.jpg/);
  });
}

test('only the latest search may paint when replies arrive out of order', async () => {
  const old = deferred();
  const view = page(url => url.includes('q=old') ? old.promise : searchReply('latest.jpg'));
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
  view.element('#q').value = 'old';
  const pending = view.run('search()');
  view.element('#q').value = 'latest';
  await view.run('search()');
  old.resolve(searchReply('obsolete.jpg'));
  await pending;
  assert.match(view.element('#grid').innerHTML, /latest.jpg/);
  assert.doesNotMatch(view.element('#grid').innerHTML, /obsolete.jpg/);
});

test('an obsolete RAG finalizer cannot unlock or erase a newer question', async () => {
  const old = deferred(), current = deferred();
  let asks = 0;
  const view = page(url => url === '/ask'
    ? (++asks === 1 ? old.promise : current.promise) : searchReply());
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
  view.element('#ragQuestion').value = 'old';
  const pending = view.run('askDocuments()');
  view.element('#q').value = 'search';
  await view.run('search()');
  view.element('#ragQuestion').value = 'current';
  const newest = view.run('askDocuments()');
  old.resolve(ragReply('obsolete [S1]'));
  await pending;
  assert.equal(view.element('#ragAnswer').textContent, '');
  assert.equal(view.element('#btnAsk').disabled, true);
  assert.equal(view.element('#btnAsk').textContent, 'Consultando…');
  current.resolve(ragReply());
  await newest;
  assert.match(view.element('#ragAnswer').textContent, /Respuesta actual/);
  assert.equal(view.element('#btnAsk').disabled, false);
});

test('empty submissions do not clear displayed results', async () => {
  const view = page(() => { throw new Error('No request expected'); });
  await view.run(`status = ${JSON.stringify(ragStatus())}; updateRagStatus();`);
  view.element('#grid').innerHTML = 'previous search';
  view.element('#ragAnswer').textContent = 'previous answer';
  await view.run('search(); askDocuments();');
  assert.equal(view.element('#grid').innerHTML, 'previous search');
  assert.equal(view.element('#ragAnswer').textContent, 'previous answer');
  assert.equal(view.requests.length, 0);
});
