import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { after, before, test } from 'node:test';

// rag.js нь RAG_API_URL-ийг import хийх үед уншдаг тул эхлээд хуурамч backend асаана.
let server;
let rag;
const requests = [];
let nextResponse = { status: 200, body: {} };

before(async () => {
  server = createServer((req, res) => {
    let raw = '';
    req.on('data', (part) => { raw += part; });
    req.on('end', () => {
      requests.push({ method: req.method, url: req.url, type: req.headers['content-type'], body: JSON.parse(raw) });
      res.writeHead(nextResponse.status, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(nextResponse.body));
    });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  process.env.RAG_API_URL = `http://127.0.0.1:${server.address().port}/`;
  rag = await import('../src/rag.js');
});

after(() => server.close());

test('parseRagCommand: /asuult-аар эхэлсэн текстээс асуултыг салгана', () => {
  assert.equal(rag.parseRagCommand('/asuult Зориг гэж юу вэ?'), 'Зориг гэж юу вэ?');
  assert.equal(rag.parseRagCommand('/ASUULT   олон   зайтай '), 'олон   зайтай');
  assert.equal(rag.parseRagCommand('/asuult\nшинэ мөрөнд'), 'шинэ мөрөнд');
  assert.equal(rag.parseRagCommand('/asuult'), '');
});

test('parseRagCommand: өөр текстэд null буцаана', () => {
  assert.equal(rag.parseRagCommand('Зориг гэж юу вэ?'), null);
  assert.equal(rag.parseRagCommand('/asuultaa асууя'), null);
  assert.equal(rag.parseRagCommand('энэ /asuult дунд нь'), null);
  assert.equal(rag.parseRagCommand(''), null);
});

test('formatRagReply: эх сурвалжийн нэрийг давхардалгүй нэмнэ', () => {
  const sources = [{ title: 'Ном А' }, { title: 'Ном Б' }, { title: 'Ном А' }];
  assert.equal(rag.formatRagReply({ answer: 'Хариулт.', sources }), 'Хариулт.\n\n📄 Эх сурвалж: Ном А, Ном Б');
  assert.equal(rag.formatRagReply({ answer: 'Олдсонгүй.', sources: [] }), 'Олдсонгүй.');
});

test('askRag: асуултыг POST /ask руу илгээж хариуг буцаана', async () => {
  nextResponse = { status: 200, body: { answer: 'Хариулт.', found: true, sources: [{ title: 'Ном А' }] } };

  const result = await rag.askRag('Зориг гэж юу вэ?');

  assert.deepEqual(result, nextResponse.body);
  assert.deepEqual(requests.at(-1), {
    method: 'POST',
    url: '/ask',
    type: 'application/json',
    body: { question: 'Зориг гэж юу вэ?' },
  });
  assert.equal(rag.ragEnabled, true);
});

test('askRag: backend алдаа буцаавал exception шиднэ', async () => {
  nextResponse = { status: 502, body: { detail: 'OpenAI унасан' } };
  await assert.rejects(rag.askRag('Асуулт'), /RAG API HTTP 502.*OpenAI унасан/);
});
