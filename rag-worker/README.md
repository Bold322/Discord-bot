# rag-worker

RAG системийн хоёр хэсэг нэг Python project-д байна. Хоёулаа ижил embedding model, ижил
database ашигладаг тул кодоо хуваалцана.

**WORKER** файлыг уншиж, chunk болгон хувааж, chunk бүрийг embedding вектор болгоод pgvector
database-д бичнэ. Эх файлыг bucket-д хадгална.

```
файл ──► текст гаргах ──► chunk ──► embedding (DeepInfra, BAAI/bge-m3)
  │                                     │
  ▼                                     ▼
bucket (эх файл)              pgvector: documents + chunks
```

**BACKEND** асуултад оруулсан файлуудаас хариулна (`POST /ask`), мөн файл хүлээн авч WORKER-ийн
урсгалаар оруулна (`POST /ingest`). Discord bot-ын `/asuult`, `/file-up` командууд эдгээрийг дуудна.

```
асуулт ──► embedding ──► pgvector хайлт (similarity ≥ 0.50, дээд тал нь 5 chunk)
                              │
              chunk олдоогүй ─┴─ chunk олдсон
                    │                 │
          "мэдээлэл олдсонгүй"   system prompt + chunk-ууд + асуулт ──► OpenAI ──► хариулт
```

## Файлууд

| Файл | Үүрэг |
|---|---|
| `src/rag_worker/extract.py` | Файлаас текст гаргана: `.txt`, `.md`, `.pdf`, `.docx` |
| `src/rag_worker/chunker.py` | Текстийг chunk болгон хуваана |
| `src/rag_worker/embedder.py` | Текстийг DeepInfra API-аар вектор болгоно (chunk болон асуулт) |
| `src/rag_worker/storage.py` | Эх файлыг Railway bucket-д хадгална |
| `src/rag_worker/db.py` | Хүснэгтүүд, database-д бичих |
| `src/rag_worker/ingest.py` | WORKER-ийн урсгал |
| `src/rag_worker/retrieve.py` | Асуулттай төстэй chunk-уудыг хайна |
| `src/rag_worker/prompt.py` | System prompt, chunk-уудыг асуулттай нэгтгэх |
| `src/rag_worker/generate.py` | OpenAI-ийн model-оор хариулт үүсгэнэ |
| `src/rag_worker/rag.py` | BACKEND-ийн урсгал |
| `src/rag_worker/api.py` | HTTP API: `GET /health`, `POST /ask`, `POST /ingest` |
| `src/rag_worker/mcp_server.py` | MCP server: мэдлэгийн санг Claude Code-д tool болгон өгнө |
| `src/rag_worker/cli.py` | `rag-worker` команд |

## Database

| Хүснэгт | Баганууд |
|---|---|
| `documents` | `title`, `tags`, `file_name`, `source_file_url`, `content_sha256`, `embedding_model` |
| `chunks` | `document_id`, `chunk_index`, `content`, `embedding vector(1024)` |

Нэг файл = `documents`-ийн нэг мөр, түүний chunk бүр = `chunks`-ийн нэг мөр. Гарчиг, tag,
эх файлын хаягийг chunk бүрт давтахгүйн тулд хоёр хүснэгт болгосон.

`source_file_url` нь `s3://<bucket>/rag/<hash>/<файлын нэр>` хэлбэртэй. Bucket нь private тул
файлыг хэрэглэгчид өгөхдөө backend presigned URL үүсгэнэ.

## Суулгах

[uv](https://docs.astral.sh/uv/) хэрэгтэй.

```bash
cd rag-worker
uv sync
cp .env.example .env    # DATABASE_URL, DEEPINFRA_API_KEY, OPENAI_API_KEY, BUCKET_*-ийг бөглөнө
uv run rag-worker migrate
```

## Backend: асуултад хариулах

```bash
# Терминалаас шууд асуух: хариулт болон ашигласан chunk-уудын similarity-г хэвлэнэ
uv run rag-worker ask "Зоригийг хэрхэн хөгжүүлэх вэ?"

# HTTP API-г асаах (анхдагч порт 8000, эсвэл PORT хувьсагч)
uv run rag-worker serve
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' -d '{"question": "Зоригийг хэрхэн хөгжүүлэх вэ?"}'
```

`POST /ask`-ийн хариу:

```json
{
  "answer": "…",
  "found": true,
  "sources": [{ "title": "Building Everyday Bravery", "file_name": "R2504Q-PDF-ENG.PDF", "chunk_index": 2, "similarity": 0.6173 }]
}
```

| Хувьсагч | Анхдагч | Тайлбар |
|---|---|---|
| `OPENAI_API_KEY` | | Хариулт үүсгэх model-ийн түлхүүр |
| `OPENAI_MODEL` | `gpt-4.1` | Хариулт үүсгэх model |
| `SIMILARITY_THRESHOLD` | `0.50` | Үүнээс бага similarity-тай chunk-ийг хэрэглэхгүй |
| `TOP_K` | `5` | Model-д өгөх chunk-ийн дээд тоо |
| `MAX_UPLOAD_MB` | `25` | `POST /ingest`-ээр авах файлын дээд хэмжээ |

- Асуултыг chunk-уудтай ижил model-оор (`EMBEDDING_MODEL`) embedding болгоно. Model-ийг сольбол
  бүх файлыг `ingest --force`-оор дахин оруулах хэрэгтэй.
- Босгыг давсан chunk олдоогүй бол OpenAI-г дуудахгүй, "мэдээлэл олдсонгүй" гэж шууд хариулна.
- System prompt нь `src/rag_worker/prompt.py`-д байгаа: зөвхөн өгөгдсөн chunk-уудад тулгуурлах,
  асуултын хэлээр хариулах, Discord-д багтах урттай байх.
- API нэвтрэлтгүй. Railway дээр public domain нээхгүй, зөвхөн private network-оор
  (`http://rag-backend.railway.internal:8000`) bot дуудна.

Файл оруулах (`ingest` командтай ижил урсгал, HTTP-ээр):

```bash
curl -X POST localhost:8000/ingest -F file=@docs/lesson-1.pdf -F title="Хичээл 1"
# → {"file_name": "lesson-1.pdf", "title": "Хичээл 1", "document_id": 18, "chunk_count": 12, "skipped": false}
```

Дэмжихгүй төрөл эсвэл текстгүй файлд 400, хэт том файлд 413 буцаана (`detail`-д шалтгаан нь).
`BUCKET_*` тохируулаагүй бол `/ingest` 503 буцаана, `/ask` хэвээр ажиллана.

### Railway дээр

`rag-backend` service: root directory `/rag-worker`, `Dockerfile`-оор build хийгдэж
`rag-worker serve` ажиллана. Хувьсагчид: `DATABASE_URL` (pgvector-ийн private URL),
`DEEPINFRA_API_KEY`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `BUCKET_*` (файл оруулахад), `PORT=8000`. Bot service-д
`RAG_API_URL=http://rag-backend.railway.internal:8000` тавина.

## Worker: файл оруулах

```bash
# Файл хэрхэн chunk болохыг харах (database, API ашиглахгүй)
uv run rag-worker chunk docs/lesson-1.md --limit 3

# Файлыг database-д оруулах
uv run rag-worker ingest docs/lesson-1.md --title "Хичээл 1" --tag rag --tag хичээл

# Олон файл нэг дор
uv run rag-worker ingest docs/*.pdf --tag хичээл
```

Ижил агуулгатай файлыг дахин оруулахад алгасна (`content_sha256`-аар таньдаг). Дахин
боловсруулах бол `--force`: хуучин мөрүүдийг устгаад шинээр бичнэ.

## Chunk хэрхэн хуваагддаг вэ

1. Текстийг бүтцээр нь задална: догол мөр → мөр → өгүүлбэр → үг. `CHUNK_SIZE`-д багтаж байгаа
   хэсгийг цааш задлахгүй.
2. Хэсгүүдийг `CHUNK_SIZE` (анхдагч 1200 тэмдэгт) хүртэл нийлүүлнэ.
3. Зэргэлдээ chunk-ууд `CHUNK_OVERLAP` (анхдагч 200 тэмдэгт) хэмжээгээр давхцана.
4. Markdown гарчиг (`# ...`) болон Word-ийн гарчиг шинэ chunk эхлүүлнэ, гарчиг өөрийн
   тексттэйгээ хамт үлдэнэ.

Хэмжээг token-оор биш тэмдэгтээр тоолно. `bge-m3` нэг оролтод 8192 token хүртэл авдаг тул
1200 тэмдэгт үүнээс хол бага.

## MCP server: Claude Code-оос мэдлэгийн санг ашиглах

Мэдлэгийн санг Claude Code-д tool болгон өгнө. Хоёр хувилбартай:

| | Хэнд | Tool-ууд | Хаана ажиллах |
|---|---|---|---|
| `rag-worker mcp` | Танд (admin) | бүх 4 | Таны Mac, `.env`-ийн түлхүүрүүдээр |
| `rag-worker mcp --http` | Багийнханд | `search_knowledge`, `list_documents` | Railway `rag-mcp` service, хүн бүр өөрийн token-оор |

| Tool | Юу хийх | Төлбөр |
|---|---|---|
| `search_knowledge` | Асуулттай төстэй chunk-уудыг текстээр нь буцаана. Claude Code өөрөө хариулт бичнэ. `top_k` (1-20), `min_similarity` (анхдагч 0.50) өгч болно | DeepInfra embedding |
| `list_documents` | Оруулсан баримтууд, chunk-ийн тоотой нь | үнэгүй |
| `ask_knowledge` | `/asuult`-тай яг ижил: chunk хайж OpenAI-аар хариулт үүсгэнэ | + OpenAI |
| `add_document` | Local файлыг (абсолют зам) мэдлэгийн санд нэмнэ, `/file-up`-тай ижил. Discord-ийн `/asuult`-ын хариултад шууд нөлөөлнө | DeepInfra embedding |

### Өөрийн Mac дээр (бүх tool)

```bash
claude mcp add --scope user rag -- uv run --directory /Users/bold0322/Documents/Discord-bot/rag-worker rag-worker mcp
```

Claude Code түүнийг өөрөө асаана. Railway-ээр дамжихгүй тул түүний лог дээр харагдахгүй.

### Багийнхан (зөвхөн хайлт ба жагсаалт)

Railway `rag-mcp` service нь `https://rag-mcp-production-937521df.up.railway.app/mcp` хаяг дээр ажиллана.
Нууц түлхүүрүүдийг (`DATABASE_URL`, `DEEPINFRA_API_KEY`) `pgvector`, `rag-backend`-ээс reference-ээр авдаг.
OpenAI key, bucket-ийн эрхгүй. `rag-backend` (`/ask`, `/ingest`) хаалттай хэвээр.

**Шинэ хүн нэмэх:**

```bash
uv run rag-worker mcp-token dorj      # token + "dorj:<hash>" мөр хэвлэнэ
```

1. `dorj:<hash>` мөрийг Railway → `rag-mcp` → Variables → `MCP_TOKENS`-ийн төгсгөлд таслалаар нэмнэ
   (`boldoo:<hash>,dorj:<hash>`). Service дахин асна.
2. Token-ийг тэр хүнд нууцаар өгнө. Server зөвхөн hash-ийг хадгалдаг тул алдвал шинээр үүсгэнэ.
3. Тэр хүн өөрийн Claude Code дээр:

```bash
claude mcp add --scope user --transport http rag https://rag-mcp-production-937521df.up.railway.app/mcp --header "Authorization: Bearer <token>"
```

**Хандалт цуцлах:** тэр хүний мөрийг `MCP_TOKENS`-оос хасна.

Лог дээр хэн юу хайсан нь харагдана: `search ← [dorj] Зоригийг хэрхэн...`. Token-гүй хүсэлт 401 авна.
Token-той хүн санд байгаа бүх баримтыг уншиж чадна: хувийн материал бүү оруул.

## Тест

```bash
uv run pytest                    # database шаардахгүй тестүүд
RUN_DB_TESTS=1 uv run pytest     # + жинхэнэ pgvector дээрх тестүүд
```

Database-ийн тестүүд `.env`-ийн `DATABASE_URL` руу холбогдоно. Тест бүр transaction дотор
ажиллаад буцаагддаг (rollback) тул өгөгдөл үлдээхгүй. Embedding, bucket хоёрыг хуурамчаар
орлуулдаг тул DeepInfra-ийн төлбөр гарахгүй.
