// RAG backend-ийн клиент: `/asuult <асуулт>` командыг оруулсан файлуудаас хариулуулна.
// RAG_API_URL тохируулаагүй бол команд идэвхгүй.
const RAG_API_URL = (process.env.RAG_API_URL ?? '').replace(/\/+$/, '');
const TIMEOUT_MS = Number(process.env.RAG_TIMEOUT_MS ?? 90_000);
const COMMAND = /^\/asuult(?=\s|$)/i;

export const ragEnabled = Boolean(RAG_API_URL);

/** Текст `/asuult`-аар эхэлсэн бол асуултыг (хоосон байж болно) буцаана, үгүй бол null. */
export function parseRagCommand(text) {
  if (!COMMAND.test(text)) return null;
  return text.replace(COMMAND, '').trim();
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
