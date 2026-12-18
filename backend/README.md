# Indiaya Backend (Vercel)

Serverless AI backend for the Indiaya Windows app. **All API keys live here** (Vercel
Environment Variables) - the desktop app never stores or asks for any AI key.

## Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/agent` | POST | Gemini chat. Body: `{messages: [...], persona: "vani" \| "chikki"}`. Returns `{reply, emotion, provider, model}`. |
| `/api/agent` | GET | Health check: `{ok, service, version, has_key, model}`. |
| `/api/chat` | POST | Alias of `/api/agent`. |
| `/api/tts` | POST | Neural voice (Gemini TTS). Body: `{text, persona, gender}`. Returns `audio/wav` (or JSON with `format: "json"`). |
| `/api/tts` | GET | Health check. |

## Two ways to deploy

**Option A - recommended:** Vercel project -> Settings -> **Root Directory = `backend`**.
Then this folder's `vercel.json` and `package.json` are used directly.

**Option B - deploy from the repository root:** already prepared. The root
`vercel.json` builds ONLY `backend/api/*.js` with `@vercel/node`, and the root
`.vercelignore` excludes `main.py` and all desktop Python files, so Vercel no longer
tries to build the Windows app as a Python function.

## Deploy (5 minutes)

1. Install the CLI and log in:
   ```
   npm i -g vercel
   vercel login
   ```
2. From this `backend/` folder:
   ```
   cd backend
   vercel            # first deploy (preview)
   vercel --prod     # production deploy
   ```
3. Set the environment variables in **Vercel -> Project -> Settings -> Environment Variables**
   (or via CLI):
   ```
   vercel env add GEMINI_API_KEY production
   ```
   Required: `GEMINI_API_KEY` (from https://aistudio.google.com/apikey).
   Optional: `GEMINI_MODEL`, `GEMINI_TTS_MODEL`, `GEMINI_TTS_VOICE_VANI`, `GEMINI_TTS_VOICE_CHIKKI`.
4. Redeploy after adding env vars: `vercel --prod`.
5. Copy your production URL (e.g. `https://indiaya.vercel.app`) and paste it in the
   desktop app: **F2 -> Settings -> Backend URL**. `BRAIN LINK` will show `ONLINE // VERCEL`.

## Local test (no API key needed)

The handlers are tested with a mocked Gemini API:

```
cd backend
npm test
```

## Security notes

- Keys are read from `process.env` only; they are never returned by any endpoint.
- CORS is open intentionally (the desktop app calls it from any machine); the backend
  holds no user data. If you want to lock it down, add an auth header check in `lib/http.js`
  and set the same token in the desktop config.
- No request bodies or keys are logged.
