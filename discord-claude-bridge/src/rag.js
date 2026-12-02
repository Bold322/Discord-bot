// RAG backend-ийн (rag-worker) клиент.
//   `/asuult <асуулт>`            оруулсан файлуудаас хариулна
//   `/file-up [гарчиг]` + файл    файлыг chunk, embedding болгож мэдлэгийн санд нэмнэ
// RAG_API_URL тохируулаагүй бол хоёр команд хоёулаа идэвхгүй.
const RAG_API_URL = (process.env.RAG_API_URL ?? '').replace(/\/+$/, '');
const TIMEOUT_MS = Number(process.env.RAG_TIMEOUT_MS ?? 90_000);
// Том файлыг chunk, embedding болгоход асуултад хариулахаас удаан.
const UPLOAD_TIMEOUT_MS = Number(process.env.RAG_UPLOAD_TIMEOUT_MS ?? 300_000);
const UPLOAD_USER_IDS = (process.env.RAG_UPLOAD_USER_IDS ?? '').split(',').map((s) => s.trim()).filter(Boolean);
const ASK_COMMAND = /^\/asuult(?=\s|$)/i;
const UPLOAD_COMMAND = /^\/file-up(?=\s|$)/i;

export const ragEnabled = Boolean(RAG_API_URL);
export const UPLOAD_MAX_BYTES = Number(process.env.RAG_UPLOAD_MAX_MB ?? 25) * 1024 * 1024;

function commandArgument(text, command) {
  return command.test(text) ? text.replace(command, '').trim() : null;
}

/** Текст `/asuult`-аар эхэлсэн бол асуултыг (хоосон байж болно) буцаана, үгүй бол null. */
export function parseRagCommand(text) {
  return commandArgument(text, ASK_COMMAND);
}

/** Текст `/file-up`-аар эхэлсэн бол ард нь бичсэн гарчгийг (хоосон байж болно) буцаана, үгүй бол null. */
export function parseUploadCommand(text) {
  return commandArgument(text, UPLOAD_COMMAND);
}

/** Файл оруулах эрхтэй эсэх. RAG_UPLOAD_USER_IDS хоосон бол хүн бүр оруулж болно. */
export function canUpload(userId) {
  return UPLOAD_USER_IDS.length === 0 || UPLOAD_USER_IDS.includes(userId);
}

/** Backend-ээс асууна: { answer, found, sources: [{ title, file_name, chunk_index, similarity }] } */
export async function askRag(question) {
  const res = await fetch(`${RAG_API_URL}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!res.ok) throw new Error(`RAG API HTTP ${res.status}: ${(await res.text()).slice(0, 300)}`);
  return res.json();
}

/** Хариултын доор эх сурвалж болсон баримтуудын нэрийг (давхардалгүй) нэмнэ. */
export function formatRagReply({ answer, sources = [] }) {
  const titles = [...new Set(sources.map((s) => s.title))];
  return titles.length ? `${answer}\n\n📄 Эх сурвалж: ${titles.join(', ')}` : answer;
}

/**
 * Файлыг backend руу илгээж chunk, embedding хийлгэнэ: { file_name, title, document_id, chunk_count, skipped }
 * Файлын өөрийнх нь асуудлыг (дэмжихгүй төрөл, текстгүй, хэт том) backend тайлбарлаж буцаадаг:
 * тэр тайлбар алдааны `userMessage`-д орно, хэрэглэгчид шууд харуулж болно.
 */
export async function uploadToRag({ data, name, title }) {
  const form = new FormData();
  form.append('file', new Blob([data]), name);
  if (title) form.append('title', title);
  const res = await fetch(`${RAG_API_URL}/ingest`, { method: 'POST', body: form, signal: AbortSignal.timeout(UPLOAD_TIMEOUT_MS) });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const err = new Error(`RAG API HTTP ${res.status}: ${JSON.stringify(body).slice(0, 300)}`);
    if ((res.status === 400 || res.status === 413) && typeof body.detail === 'string') err.userMessage = body.detail;
    throw err;
  }
  return res.json();
}

export function formatUploadResult({ file_name, title, chunk_count, skipped }) {
  return skipped
    ? `➖ \`${file_name}\`: өмнө нь орсон файл («${title}»), дахин оруулсангүй.`
    : `✅ \`${file_name}\`: ${chunk_count} chunk болгож embedding хийлээ («${title}»).`;
}
