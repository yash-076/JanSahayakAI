You are helping me build the MVP of "JanSahayak AI", an AI grievance intelligence and resolution platform for Uttar Pradesh, for a 24-hour hackathon. I am the only developer, so keep everything simple, readable and testable. Core backend first, UI last.

LANGUAGES: Hindi (Devanagari and Hinglish) and English only.

STACK (use only this, do not add other libraries without asking):
Backend
- Python 3.11, FastAPI, Pydantic v2, Uvicorn, python-dotenv, python-multipart
- Supabase Postgres with PostGIS + pgvector, accessed with psycopg (v3) and PLAIN SQL (no ORM)
- LangChain used thinly: langchain-core, langchain-google-genai, langchain-openai, langchain-huggingface. Only chat models, ChatPromptTemplate and .with_structured_output(PydanticModel). No chains, agents or memory.
- Embeddings: GeminiEmbeddings "gemini-embedding-001" (384 dims, local, free)
- PII masking: Microsoft Presidio + custom regex recognizers
- Images: Pillow only (EXIF GPS and timestamp)
- Speech to text: Whisper through the Groq SDK (pre-build) or OpenAI SDK (hackathon); text to speech: the browser's Web Speech API (speechSynthesis), no server TT
- Tests: pytest with a mock LLM provider and mock STT
Frontend
- React 18 + Vite (plain JavaScript, no TypeScript), react-router-dom, react-leaflet + leaflet for maps, plain CSS (no UI framework), the browser fetch API (no axios). Browser APIs: MediaRecorder (mic recording), Web Speech API speechSynthesis (speak questions), Geolocation.

ARCHITECTURE RULES:
1. Monolith FastAPI, modules per capability under app/: core, intake, routing, clusters, verification, rootcause. Shared code in app/core. The React app lives in web/ and talks to the backend only over HTTP (REST/JSON). Enable CORS in FastAPI for the origins in CORS_ORIGINS (.env, comma separated, default http://localhost:5173). No business logic in the frontend.
2. Every LLM call goes through app/core/llm.py. LLM_PROVIDER in .env switches between mock | gemini | openai. Nothing else imports a provider package. get_structured(Schema) returns a runnable that gives a validated Pydantic object. Mock responses are registered with register_mock(Schema, fn) so tests need no API key.
3. Routing is deterministic: the AI picks a CATEGORY from a fixed enum, and the category_map table maps category to department. The AI never invents department names.
4. Only PII-MASKED text is ever sent to an external LLM. Raw text stays in the database only. This also applies to every follow-up turn.
5. Every AI decision and every human action is written to audit_log (use the audit() helper in app/core/db.py).
6. Low confidence (below REVIEW_THRESHOLD, default 0.6) or missing information goes to a human review queue. Never auto-approve when unsure.
7. Duplicates are LINKED into clusters, never deleted. Each citizen keeps their own ID and status.
8. Wording rule: the system "flags inconsistencies", it never declares fraud. AI outputs are labelled as AI-generated suggestions; officers confirm.
9. SQL SAFETY: never build SQL with f-strings, .format() or string concatenation. All values go through psycopg %s placeholders. If a table or column name must be dynamic, choose it from a hardcoded allow-list. Treat LLM output and uploaded files as untrusted input (validate with Pydantic, check file type and size, rename saved files).
10. SECRETS: keys and DATABASE_URL live only in the backend .env. The React app never sees them; it only knows VITE_API_BASE_URL.
11. Write a pytest test for each backend phase. Keep functions small. Add short docstrings, no long essays.
12. Do not build anything outside the phase I ask for.

DATABASE (defined in db/schema.sql): departments, category_map, wards, grievances (public_id like JS-2041, raw_text, masked_text, location geography, ward_id, needs_review), tasks (child per issue, suffix A/B/C, category, department_code, urgency, confidence, cluster_id, embedding vector(384)), clusters, evidence, verifications, repairs, root_cause_alerts, audit_log, intake_sessions (id uuid, status, turn_count, turns jsonb, accumulated_masked text, accumulated_raw text, lat, lng, language, created_at, updated_at).

CATEGORIES (fixed enum): pothole, road_damage, drain_blockage, garbage, sewage, streetlight, power_fault, water_supply, water_leak, other.
URGENCY: low, normal, high, critical.