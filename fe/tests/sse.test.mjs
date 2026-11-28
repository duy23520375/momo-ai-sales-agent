import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import ts from "typescript";

// Load the same TypeScript modules as the app without browser or test-runner dependencies.
const load = createRequire(import.meta.url);
load.extensions[".ts"] = (module, filename) => {
  const { outputText } = ts.transpileModule(readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  module._compile(outputText, filename);
};
const { streamChat } = load("../src/lib/sse.ts");
delete load.extensions[".ts"];

const message = 'event: message\r\ndata: {"text":"Đã chốt: bàn phím","artifacts":[]}\r\n\r\n';
const done = "event: done\r\ndata: {}\r\n\r\n";
const error = 'event: error\r\ndata: {"message":"Lỗi máy chủ"}\r\n\r\n';

for (const { name, body, expectedEvents, incomplete } of [
  {
    name: "reads complete events across UTF-8 and CRLF chunks",
    body: message + done,
    expectedEvents: ["message", "done"],
  },
  {
    name: "rejects EOF after an answer without done",
    body: message,
    expectedEvents: ["message"],
    incomplete: true,
  },
  {
    name: "rejects an incomplete done frame",
    body: message + done.trimEnd(),
    expectedEvents: ["message"],
    incomplete: true,
  },
  {
    name: "rejects done without an answer",
    body: done,
    expectedEvents: ["done"],
    incomplete: true,
  },
  { name: "forwards a server error at EOF", body: error, expectedEvents: ["error"] },
]) {
  test(name, async (t) => {
    const bytes = new TextEncoder().encode(body);
    t.mock.method(globalThis, "fetch", async () => new Response(new ReadableStream({
      start(controller) {
        for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
        controller.close();
      },
    })));

    const events = [];
    const request = streamChat({
      sessionId: "sse-test",
      message: "Kiểm thử",
      onEvent: (event) => events.push(event),
    });
    if (incomplete) {
      await assert.rejects(request, /gián đoạn/);
    } else {
      await request;
    }

    assert.deepEqual(events.map(({ event }) => event), expectedEvents);
    if (expectedEvents.includes("message")) {
      assert.equal(events[0].data.text, "Đã chốt: bàn phím");
    }
  });
}
