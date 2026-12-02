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
      const type = req.headers['content-type'];
      requests.push({ method: req.method, url: req.url, type, body: type === 'application/json' ? JSON.parse(raw) : raw });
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

test('parseUploadCommand: /file-up-ын ард бичсэн гарчгийг салгана', () => {
  assert.equal(rag.parseUploadCommand('/file-up'), '');
  assert.equal(rag.parseUploadCommand('/file-up  Хичээл 1 '), 'Хичээл 1');
  assert.equal(rag.parseUploadCommand('/FILE-UP'), '');
  assert.equal(rag.parseUploadCommand('/file-upload'), null);
  assert.equal(rag.parseUploadCommand('/asuult асуулт'), null);
  assert.equal(rag.parseRagCommand('/file-up'), null);
});

test('canUpload: RAG_UPLOAD_USER_IDS хоосон бол хүн бүр оруулж болно', () => {
  assert.equal(rag.canUpload('123'), true);
});

test('uploadToRag: файл, гарчгийг multipart-аар POST /ingest руу илгээнэ', async () => {
  nextResponse = { status: 200, body: { file_name: 'хичээл.md', title: 'Хичээл 1', document_id: 7, chunk_count: 3, skipped: false } };

  const result = await rag.uploadToRag({ data: Buffer.from('# Агуулга'), name: 'хичээл.md', title: 'Хичээл 1' });

  assert.deepEqual(result, nextResponse.body);
  const request = requests.at(-1);
  assert.equal(`${request.method} ${request.url}`, 'POST /ingest');
  assert.match(request.type, /^multipart\/form-data; boundary=/);
  assert.ok(request.body.includes('name="file"; filename="хичээл.md"'), 'кирилл файлын нэр хэвээрээ илгээгдэнэ');
  assert.ok(request.body.includes('# Агуулга'), 'файлын агуулга илгээгдэнэ');
  assert.match(request.body, /name="title"\r\n\r\nХичээл 1/);
});

test('uploadToRag: гарчиггүй бол title талбар илгээхгүй', async () => {
  nextResponse = { status: 200, body: { file_name: 'a.md', title: 'a', document_id: 8, chunk_count: 1, skipped: false } };
  await rag.uploadToRag({ data: Buffer.from('x'), name: 'a.md', title: '' });
  assert.ok(!requests.at(-1).body.includes('name="title"'));
});

test('uploadToRag: файлын асуудлыг (400, 413) userMessage болгон дамжуулна', async () => {
  nextResponse = { status: 400, body: { detail: "'.xlsx' төрлийг дэмжихгүй" } };
  await assert.rejects(rag.uploadToRag({ data: Buffer.from('x'), name: 'a.xlsx' }), (err) => {
    assert.equal(err.userMessage, "'.xlsx' төрлийг дэмжихгүй");
    return true;
  });
});

test('uploadToRag: backend-ийн дотоод алдаанд userMessage байхгүй', async () => {
  nextResponse = { status: 502, body: { detail: 'EmbeddingError: DeepInfra унасан' } };
  await assert.rejects(rag.uploadToRag({ data: Buffer.from('x'), name: 'a.md' }), (err) => {
    assert.equal(err.userMessage, undefined);
    assert.match(err.message, /RAG API HTTP 502/);
    return true;
  });
});

test('formatUploadResult: шинэ болон өмнө нь орсон файлын мессеж', () => {
  assert.equal(
    rag.formatUploadResult({ file_name: 'a.pdf', title: 'Ном А', chunk_count: 8, skipped: false }),
    '✅ `a.pdf`: 8 chunk болгож embedding хийлээ («Ном А»).',
  );
  assert.equal(
    rag.formatUploadResult({ file_name: 'a.pdf', title: 'Ном А', chunk_count: 0, skipped: true }),
    '➖ `a.pdf`: өмнө нь орсон файл («Ном А»), дахин оруулсангүй.',
  );
});
