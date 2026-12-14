# Discord-bot

Way project-ийн monorepo: Discord bot, түүний dashboard-тай frontend, backend болон судалгааны тэмдэглэл.

| Хавтас | Юу вэ |
|---|---|
| `discord-claude-bridge/` | Discord bot (Railway) + Claude Code bridge (Mac). Чат хадгалах, mention болон дуут зурваст Claude-аар хариулах, дуут зурвас ⇄ текст (ElevenLabs). Дэлгэрэнгүйг дотор нь байгаа README-ээс үзнэ. |
| `Way-project-front/` | Nx monorepo: `client` (нийтэд нээлттэй `/bot` dashboard-тай) ба `super-admin` апп. |
| `Way-project-back/` | Go API сервер (нэвтрэлт, tenant, урилга). |
| `rag-worker/` | RAG (Python): файлыг chunk, embedding болгож pgvector-т хадгалах worker ба асуултад тэдгээрээс хариулах backend API. Bot-ын `/asuult` команд үүнийг ашиглана. `rag-worker mcp` нь мэдлэгийн санг Claude Code-д MCP server болгон өгнө (багийнханд Railway `rag-mcp`). |
| `notes/`, `reports/`, `research_notes/` | Төлөвлөгөө, судалгааны тэмдэглэл. |

Нууц түлхүүрүүд repo-д ордоггүй: хавтас бүрийн `.env.example`-ийг `.env` болгон хуулж бөглөнө.
