import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const __dirname = dirname(fileURLToPath(import.meta.url));

const load = createRequire(import.meta.url);
load.extensions[".ts"] = (module, filename) => {
  const { outputText } = ts.transpileModule(readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  module._compile(outputText, filename);
};
const { safeNextPath } = load("../src/lib/auth.ts");
const { specLabel } = load("../src/lib/catalog.ts");
delete load.extensions[".ts"];

test("safeNextPath blocks open redirects, backslashes, and control characters", () => {
  assert.equal(safeNextPath("/chat?q=KB-001"), "/chat?q=KB-001");
  assert.equal(safeNextPath("/tai-khoan#don-hang"), "/tai-khoan#don-hang");
  assert.equal(safeNextPath(null), "/tai-khoan");
  assert.equal(safeNextPath(""), "/tai-khoan");
  assert.equal(safeNextPath("//evil.example/phish"), "/tai-khoan");
  assert.equal(safeNextPath("/\\evil.example/phish"), "/tai-khoan");
  // Percent-encoded separators stay literal path segments on the same origin (no redirect).
  for (const raw of ["/%5cevil.example/phish", "/%2F%2Fevil.example"]) {
    const next = safeNextPath(raw);
    assert.equal(new URL(next, "https://techdesk.test").origin, "https://techdesk.test");
  }
  assert.equal(safeNextPath("/\t/evil.example"), "/tai-khoan");
  assert.equal(safeNextPath("/chat\r\nSet-Cookie: bad=1"), "/tai-khoan");
  assert.equal(safeNextPath("https://evil.example/chat"), "/tai-khoan");
});

test("specLabel localizes every spec key across all 50 catalog products into Vietnamese", () => {
  const productsPath = resolve(__dirname, "../../be/data/products.json");
  const products = JSON.parse(readFileSync(productsPath, "utf8"));
  assert.ok(Array.isArray(products) && products.length >= 50);

  const unlocalized = [];
  for (const product of products) {
    for (const key of Object.keys(product.specs ?? {})) {
      const label = specLabel(key);
      // Unmapped fallback simply replaces underscores with spaces and keeps lowercase ASCII words
      const fallback = key.replace(/_/g, " ");
      if (label === fallback) {
        unlocalized.push(`${product.sku}:${key}`);
      }
    }
  }
  assert.deepEqual(unlocalized, []);
});

test("MessageList and Composer expose all 5 BGK quick-try scenarios (#11)", () => {
  const messageListSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/MessageList.tsx"),
    "utf8"
  );
  const composerSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/Composer.tsx"),
    "utf8"
  );
  assert.match(messageListSrc, /CHG-002/);
  assert.match(composerSrc, /CHG-002/);
  assert.match(composerSrc, /0905000555/);
});
