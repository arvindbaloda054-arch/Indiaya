// Offline smoke tests for the Indiaya backend functions (no API key needed).
// Run: node tests/smoke.mjs   (or: npm test)
import assert from "node:assert/strict";
import agentHandler from "../api/agent.js";
import ttsHandler from "../api/tts.js";
import { parseAgentJson, pcmToWav } from "../lib/gemini.js";

function fakeRes() {
  return {
    statusCode: 200,
    headers: {},
    body: null,
    setHeader(k, v) { this.headers[String(k).toLowerCase()] = v; },
    end(b) { this.body = b === undefined ? null : b; },
  };
}

function fakeReq(method, body) {
  return { method, body };
}

function geminiTextResponse(text) {
  return {
    ok: true,
    status: 200,
    async text() {
      return JSON.stringify({ candidates: [{ content: { parts: [{ text }] } }] });
    },
  };
}

function geminiAudioResponse(pcm, mime = "audio/L16;rate=24000") {
  return {
    ok: true,
    status: 200,
    async text() {
      return JSON.stringify({
        candidates: [{ content: { parts: [{ inlineData: { mimeType: mime, data: pcm.toString("base64") } }] } }],
      });
    },
  };
}

let passed = 0;
async function check(name, fn) {
  await fn();
  passed += 1;
  console.log(`ok - ${name}`);
}

await check("agent health endpoint", async () => {
  delete process.env.GEMINI_API_KEY;
  const res = fakeRes();
  await agentHandler(fakeReq("GET"), res);
  assert.equal(res.statusCode, 200);
  const data = JSON.parse(res.body);
  assert.equal(data.ok, true);
  assert.equal(data.service, "indiaya-agent");
});

await check("agent without API key returns 503", async () => {
  delete process.env.GEMINI_API_KEY;
  const res = fakeRes();
  await agentHandler(fakeReq("POST", { messages: [{ role: "user", content: "hi" }] }), res);
  assert.equal(res.statusCode, 503);
  assert.match(JSON.parse(res.body).error, /GEMINI_API_KEY/);
});

await check("agent rejects empty messages", async () => {
  process.env.GEMINI_API_KEY = "test-key";
  const res = fakeRes();
  await agentHandler(fakeReq("POST", {}), res);
  assert.equal(res.statusCode, 400);
});

await check("agent returns reply + emotion from mocked Gemini", async () => {
  process.env.GEMINI_API_KEY = "test-key";
  process.env.GEMINI_MODEL = "gemini-2.0-flash";
  const original = globalThis.fetch;
  let seenUrl = "";
  let seenBody = null;
  globalThis.fetch = async (url, opts) => {
    seenUrl = String(url);
    seenBody = JSON.parse(opts.body);
    return geminiTextResponse('{"reply":"Arre Boss, kya haal hai?","emotion":"warm"}');
  };
  try {
    const res = fakeRes();
    await agentHandler(fakeReq("POST", { persona: "vani", messages: [{ role: "user", content: "hello" }] }), res);
    assert.equal(res.statusCode, 200);
    const data = JSON.parse(res.body);
    assert.equal(data.reply, "Arre Boss, kya haal hai?");
    assert.equal(data.emotion, "warm");
    assert.equal(data.persona, "vani");
    assert.match(seenUrl, /gemini-2\.0-flash:generateContent$/);
    assert.match(seenBody.systemInstruction.parts[0].text, /Vani/);
  } finally {
    globalThis.fetch = original;
  }
});

await check("agent maps Gemini failure to 502", async () => {
  process.env.GEMINI_API_KEY = "test-key";
  const original = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: false, status: 429, async text() { return '{"error":{"message":"quota"}}'; } });
  try {
    const res = fakeRes();
    await agentHandler(fakeReq("POST", { messages: [{ role: "user", content: "hi" }] }), res);
    assert.equal(res.statusCode, 502);
    assert.match(JSON.parse(res.body).error, /429/);
  } finally {
    globalThis.fetch = original;
  }
});

await check("tts without API key returns 503", async () => {
  delete process.env.GEMINI_API_KEY;
  const res = fakeRes();
  await ttsHandler(fakeReq("POST", { text: "Namaste Boss" }), res);
  assert.equal(res.statusCode, 503);
});

await check("tts requires text", async () => {
  process.env.GEMINI_API_KEY = "test-key";
  const res = fakeRes();
  await ttsHandler(fakeReq("POST", {}), res);
  assert.equal(res.statusCode, 400);
});

await check("tts returns a valid WAV from mocked Gemini audio", async () => {
  process.env.GEMINI_API_KEY = "test-key";
  process.env.GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts";
  const pcm = Buffer.from(Int16Array.from([0, 1200, -1200, 4000, -4000]).buffer);
  const original = globalThis.fetch;
  globalThis.fetch = async () => geminiAudioResponse(pcm);
  try {
    const res = fakeRes();
    await ttsHandler(fakeReq("POST", { text: "Namaste Boss", persona: "vani" }), res);
    assert.equal(res.statusCode, 200);
    assert.equal(res.headers["content-type"], "audio/wav");
    assert.equal(res.body.subarray(0, 4).toString(), "RIFF");
    assert.equal(res.body.subarray(8, 12).toString(), "WAVE");
    assert.equal(res.body.readUInt32LE(24), 24000);
    assert.equal(res.body.length, 44 + pcm.length);
  } finally {
    globalThis.fetch = original;
  }
});

await check("parseAgentJson handles fenced JSON and plain text", () => {
  const a = parseAgentJson('```json\n{"reply":"Haan Boss","emotion":"happy"}\n```');
  assert.equal(a.reply, "Haan Boss");
  assert.equal(a.emotion, "happy");
  const b = parseAgentJson("Arre yaar, gussa mat karo!");
  assert.equal(b.reply, "Arre yaar, gussa mat karo!");
  assert.ok(["angry", "neutral"].includes(b.emotion));
});

await check("pcmToWav header is correct", () => {
  const wav = pcmToWav(Buffer.alloc(100), 16000);
  assert.equal(wav.length, 144);
  assert.equal(wav.readUInt32LE(24), 16000);
  assert.equal(wav.readUInt32LE(40), 100);
});

console.log(`\n${passed} backend smoke tests passed`);
