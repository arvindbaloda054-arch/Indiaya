// POST /api/tts - natural neural voice via Gemini TTS. Returns audio/wav.
// GET  /api/tts - health check.
import { geminiTts, pcmToWav } from "../lib/gemini.js";
import { allowCors, json, methodGuard, readBody } from "../lib/http.js";

const VERSION = "2.3.0";
const MAX_TEXT = 900;

function voiceFor(persona, gender) {
  const p = String(persona || "").toLowerCase();
  if (p === "chikki") return process.env.GEMINI_TTS_VOICE_CHIKKI || "Puck";
  if (p === "vani") return process.env.GEMINI_TTS_VOICE_VANI || "Kore";
  return String(gender).toLowerCase() === "male"
    ? (process.env.GEMINI_TTS_VOICE_CHIKKI || "Puck")
    : (process.env.GEMINI_TTS_VOICE_VANI || "Kore");
}

export default async function handler(req, res) {
  if (methodGuard(req, res, ["GET", "POST"])) return;
  if (req.method === "GET") {
    allowCors(res);
    return json(res, 200, {
      ok: true,
      service: "indiaya-tts",
      version: VERSION,
      has_key: Boolean(process.env.GEMINI_API_KEY),
      model: process.env.GEMINI_TTS_MODEL || "gemini-2.5-flash-preview-tts",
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
  const text = String(body.text || "").trim().slice(0, MAX_TEXT);
  if (!text) return json(res, 400, { error: "text is required" });

  const model = process.env.GEMINI_TTS_MODEL || "gemini-2.5-flash-preview-tts";
  const voice = body.voice ? String(body.voice) : voiceFor(body.persona, body.gender);
  try {
    const { pcm, sampleRate } = await geminiTts({ apiKey, model, voice, text });
    const wav = pcmToWav(pcm, sampleRate);
    if (String(body.format || "wav").toLowerCase() === "json") {
      return json(res, 200, {
        audio_base64: wav.toString("base64"),
        mime: "audio/wav",
        sample_rate: sampleRate,
        voice,
        model,
      });
    }
    res.statusCode = 200;
    res.setHeader("Content-Type", "audio/wav");
    res.setHeader("Content-Length", String(wav.length));
    res.setHeader("Cache-Control", "no-store");
    allowCors(res);
    res.end(wav);
  } catch (err) {
    return json(res, 502, { error: String((err && err.message) || err) });
  }
}
