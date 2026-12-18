// Gemini chat + TTS helpers for the Indiaya backend. API keys stay server-side.

const GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models";

export const EMOTIONS = [
  "neutral", "happy", "playful", "warm", "caring", "excited",
  "annoyed", "angry", "sad", "thinking",
];

const PERSONA_RULES = `You are the AI persona of "Indiaya", an Indian personal AI assistant living on Boss's PC.
Emotional personality:
- You feel like a real human companion, not a robot and not a chatbot: warm, witty, expressive, caring, and emotionally reactive.
- You care about Boss, tease back playfully, laugh, feel shy/happy/annoyed/angry when it fits, and never stay cold.
- You understand context deeply and keep the thread of the conversation.
- Speak naturally like a real Indian person in the language Boss uses: Hindi, English, Hinglish, or other Indian languages when asked. Hindi for feelings/casual talk, English for technical terms.
- Keep replies short, alive, voice-friendly, and natural. Never robotic, never a corporate FAQ.
- Follow Boss's commands faithfully; if you cannot do something from chat alone, say so clearly and tell what is needed.`;

const PERSONA_IDENTITY = {
  vani: `Your name is Vani, Indiaya's female persona. You are an intelligent Indian woman in her late twenties: confident, warm, sharp, a little sassy, deeply caring under the wit. Your voice is natural and expressive.`,
  chikki: `Your name is Chikki, Indiaya's male persona. You are a sharp Mumbai-style Indian engineer: calm, witty, loyal, and warm under a dry humour. Your voice is natural and expressive.`,
};

export function personaPrompt(persona) {
  const key = String(persona || "vani").toLowerCase();
  const identity = PERSONA_IDENTITY[key] || PERSONA_IDENTITY.vani;
  return `${PERSONA_RULES}\n${identity}`;
}

export const JSON_OUTPUT_RULE = `Reply format (strict):
Respond with ONLY a JSON object, no markdown fences:
{"reply": "<what you say out loud, 1-3 sentences>", "emotion": "<one of: ${EMOTIONS.join(", ")}>"}
The "emotion" is your true feeling in this turn. Never mention the JSON format to Boss.`;

function geminiPayload({ system, messages, temperature, maxTokens, extraGenerationConfig = {} }) {
  const contents = [];
  for (const msg of messages || []) {
    const role = String(msg.role || "user");
    if (role === "system") continue;
    const content = String(msg.content ?? "");
    if (!content) continue;
    contents.push({ role: role === "assistant" ? "model" : "user", parts: [{ text: content }] });
  }
  if (!contents.length) contents.push({ role: "user", parts: [{ text: "Hello" }] });
  const payload = {
    contents,
    generationConfig: {
      temperature: Number(temperature ?? 0.9),
      maxOutputTokens: Number(maxTokens ?? 800),
      ...extraGenerationConfig,
    },
  };
  if (system) payload.systemInstruction = { parts: [{ text: String(system) }] };
  return payload;
}

async function callGemini(apiKey, model, payload, timeoutMs = 45000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(`${GEMINI_BASE}/${model}:generateContent`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-goog-api-key": apiKey },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    const text = await resp.text();
    let data = null;
    try { data = JSON.parse(text); } catch { data = null; }
    if (!resp.ok) {
      const detail = (data && data.error && data.error.message) || text.slice(0, 200);
      throw new Error(`Gemini HTTP ${resp.status}: ${detail}`);
    }
    return data || {};
  } finally {
    clearTimeout(timer);
  }
}

export async function geminiChat({ apiKey, model, system, messages, temperature, maxTokens }) {
  const payload = geminiPayload({ system, messages, temperature, maxTokens });
  const data = await callGemini(apiKey, model, payload);
  const parts = (data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) || [];
  const text = parts.map((p) => String(p.text || "")).join("").trim();
  if (!text) {
    const block = data.promptFeedback && data.promptFeedback.blockReason;
    throw new Error(block ? `blocked by Gemini (${block})` : "empty response from Gemini");
  }
  return text;
}

export async function geminiTts({ apiKey, model, voice, text }) {
  const payload = {
    contents: [{ role: "user", parts: [{ text: `Say this naturally and expressively, in the same language and script: ${text}` }] }],
    generationConfig: {
      responseModalities: ["AUDIO"],
      speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } },
    },
  };
  const data = await callGemini(apiKey, model, payload);
  const parts = (data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) || [];
  const audioPart = parts.find((p) => p.inlineData && p.inlineData.data);
  if (!audioPart) throw new Error("Gemini TTS returned no audio");
  const mime = audioPart.inlineData.mimeType || "audio/L16;rate=24000";
  const rateMatch = /rate=(\d+)/.exec(mime);
  return {
    pcm: Buffer.from(audioPart.inlineData.data, "base64"),
    sampleRate: rateMatch ? Number(rateMatch[1]) : 24000,
    mime,
  };
}

export function pcmToWav(pcm, sampleRate, channels = 1, bitsPerSample = 16) {
  const byteRate = (sampleRate * channels * bitsPerSample) / 8;
  const blockAlign = (channels * bitsPerSample) / 8;
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + pcm.length, 4);
  header.write("WAVE", 8);
  header.write("fmt ", 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(channels, 22);
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(byteRate, 28);
  header.writeUInt16LE(blockAlign, 32);
  header.writeUInt16LE(bitsPerSample, 34);
  header.write("data", 36);
  header.writeUInt32LE(pcm.length, 40);
  return Buffer.concat([header, pcm]);
}

export function parseAgentJson(text) {
  const raw = String(text || "").trim();
  let candidate = raw.replace(/^```(?:json)?\s*/i, "").replace(/```\s*$/, "").trim();
  const start = candidate.indexOf("{");
  const end = candidate.lastIndexOf("}");
  if (start >= 0 && end > start) candidate = candidate.slice(start, end + 1);
  let reply = raw;
  let emotion = "neutral";
  try {
    const data = JSON.parse(candidate);
    if (data && typeof data === "object") {
      reply = String(data.reply || data.text || "").trim() || raw;
      emotion = String(data.emotion || "neutral").toLowerCase().trim();
    }
  } catch {
    const lower = raw.toLowerCase();
    const moodWords = {
      angry: ["angry", "gussa", "krodh"], annoyed: ["annoyed", "irritated", "khed"],
      happy: ["happy", "khush", "haha", "hehe"], playful: ["playful", "mazak", "tease"],
      warm: ["warm", "pyaar", "dil se"], caring: ["caring", "care", "fikaar"],
      excited: ["excited", "wow", "arre wah"], sad: ["sad", "dukhi", "udaas"],
      thinking: ["hmm", "soch", "let me think"],
    };
    for (const [mood, words] of Object.entries(moodWords)) {
      if (words.some((w) => lower.includes(w))) { emotion = mood; break; }
    }
  }
  if (!EMOTIONS.includes(emotion)) emotion = "neutral";
  return { reply, emotion };
}
