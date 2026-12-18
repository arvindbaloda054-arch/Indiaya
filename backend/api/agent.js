// POST /api/agent - Gemini chat with emotional persona output.
// GET  /api/agent - health check.
import { JSON_OUTPUT_RULE, geminiChat, parseAgentJson, personaPrompt } from "../lib/gemini.js";
import { allowCors, json, methodGuard, readBody } from "../lib/http.js";

const VERSION = "2.2.0";

export default async function handler(req, res) {
  if (methodGuard(req, res, ["GET", "POST"])) return;
  if (req.method === "GET") {
    allowCors(res);
    return json(res, 200, {
      ok: true,
      service: "indiaya-agent",
      version: VERSION,
      has_key: Boolean(process.env.GEMINI_API_KEY),
      model: process.env.GEMINI_MODEL || "gemini-2.0-flash",
    });
  }

  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) {
    return json(res, 503, {
      error: "GEMINI_API_KEY is not configured on the Vercel project. Add it in Vercel -> Settings -> Environment Variables.",
    });
  }

  let body;
  try {
    body = await readBody(req);
  } catch {
    return json(res, 400, { error: "invalid JSON body" });
  }

  const persona = String(body.persona || "vani").toLowerCase();
  let messages = Array.isArray(body.messages) ? body.messages.slice(-24) : [];
  if (!messages.length && body.text) messages = [{ role: "user", content: String(body.text) }];
  if (!messages.length) return json(res, 400, { error: "messages[] or text is required" });

  const model = process.env.GEMINI_MODEL || "gemini-2.0-flash";
  try {
    const raw = await geminiChat({
      apiKey,
      model,
      system: `${personaPrompt(persona)}\n\n${JSON_OUTPUT_RULE}`,
      messages,
      temperature: 0.9,
      maxTokens: 800,
    });
    const parsed = parseAgentJson(raw);
    return json(res, 200, {
      reply: parsed.reply,
      emotion: parsed.emotion,
      persona,
      provider: "gemini",
      model,
    });
  } catch (err) {
    return json(res, 502, { error: String((err && err.message) || err) });
  }
}
