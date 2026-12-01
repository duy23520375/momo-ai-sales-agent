// Chạy parser SSE thật của Frontend (fe/src/lib/sse.ts → streamChat) trên luồng của backend Go.
// Dùng: node be-go/testdata/fe_sse_parity.mjs <thư-mục-fe> <base-url-go>
// Route /api/chat/stream được chuyển sang /api/_spike/sse cho tới khi K5 port chat thật.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const [feDir, goBase = "http://127.0.0.1:8002"] = process.argv.slice(2);
if (!feDir) throw new Error("Thiếu đường dẫn thư mục fe/");
const load = createRequire(path.resolve(feDir, "package.json"));
const ts = load("typescript");
load.extensions[".ts"] = (module, filename) => {
  const { outputText } = ts.transpileModule(readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  module._compile(outputText, filename);
};
process.env.NEXT_PUBLIC_API_BASE_URL = goBase;
const realFetch = globalThis.fetch;
globalThis.fetch = (url, init) =>
  realFetch(String(url).replace("/api/chat/stream", "/api/_spike/sse"), init);
const { streamChat, ApiRequestError } = load(path.resolve(feDir, "src/lib/sse.ts"));

const results = [];
async function check(name, fn) {
  try {
    await fn();
    results.push({ name, ok: true });
  } catch (err) {
    results.push({ name, ok: false, error: String(err?.message ?? err) });
  }
}

await check("streamChat đọc đủ chuỗi frame của Go", async () => {
  const events = [];
  await streamChat({
    sessionId: "fe-parity-1",
    message: "tư vấn bàn phím cơ cho macbook",
    skipAuth: true,
    onEvent: (ev) => events.push(ev),
  });
  assert.deepEqual(
    events.map((e) => e.type ?? e.event),
    ["session", "tool_start", "tool_end", "guardrail", "message", "done"],
  );
  const msg = events.find((e) => (e.type ?? e.event) === "message");
  assert.match(JSON.stringify(msg), /KB-001/);
});

await check("Lỗi 413 trước stream → ApiRequestError với detail tiếng Việt", async () => {
  await assert.rejects(
    streamChat({ sessionId: "fe-parity-2", message: "a".repeat(70_000), skipAuth: true, onEvent: () => {} }),
    (err) => err instanceof ApiRequestError && err.status === 413 && /dung lượng/.test(err.message),
  );
});

await check("Lỗi 422 (detail dạng danh sách) → thông báo mặc định của FE", async () => {
  await assert.rejects(
    streamChat({ sessionId: "fe-parity-3", message: "a".repeat(4001), skipAuth: true, onEvent: () => {} }),
    (err) => err instanceof ApiRequestError && err.status === 422,
  );
});

for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.ok ? "" : `\n      ${r.error}`}`);
process.exitCode = results.every((r) => r.ok) ? 0 : 1;
