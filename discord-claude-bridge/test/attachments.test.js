import assert from 'node:assert/strict';
import { test } from 'node:test';
import { downloadDiscordAttachment } from '../src/attachments.js';

const MB = 1024 * 1024;

test('Discord-ийн CDN биш хаягаас татахгүй', async () => {
  for (const url of ['https://evil.example/a.pdf', 'http://cdn.discordapp.com/a.pdf', 'https://cdn.discordapp.com.evil.example/a.pdf']) {
    await assert.rejects(downloadDiscordAttachment({ url, name: 'a.pdf', size: 10 }, MB), /Discord-ийн биш холбоос/);
  }
});

test('хязгаараас том файлыг татахгүй', async () => {
  const attachment = { url: 'https://cdn.discordapp.com/attachments/1/2/a.pdf', name: 'a.pdf', size: 2 * MB };
  await assert.rejects(downloadDiscordAttachment(attachment, MB), /"a\.pdf" хэт том \(2\.0 MB\)/);
});
