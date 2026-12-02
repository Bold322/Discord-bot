// Discord-ийн хавсралтыг татах: bucket-д хадгалах (storage.js), RAG руу оруулах (bot.js) хоёуланд хэрэглэнэ.
const DISCORD_HOSTS = new Set(['cdn.discordapp.com', 'media.discordapp.net']);

/** Хавсралтыг татаж Buffer буцаана. Зөвхөн Discord-ийн CDN-ээс, maxBytes-аас ихгүй файлыг татна. */
export async function downloadDiscordAttachment({ url, name, size }, maxBytes) {
  const parsed = new URL(url);
  if (parsed.protocol !== 'https:' || !DISCORD_HOSTS.has(parsed.hostname)) throw new Error(`Discord-ийн биш холбоос: ${parsed.hostname}`);
  if (size > maxBytes) throw new Error(`"${name}" хэт том (${(size / 1048576).toFixed(1)} MB)`);
  const res = await fetch(parsed, { signal: AbortSignal.timeout(60_000) });
  if (!res.ok) throw new Error(`"${name}" татаж чадсангүй (HTTP ${res.status})`);
  return Buffer.from(await res.arrayBuffer());
}
