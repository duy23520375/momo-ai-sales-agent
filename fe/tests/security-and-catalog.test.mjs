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
  assert.match(composerSrc, /sample:bill_duplicate_txref\.png/);
  assert.doesNotMatch(composerSrc, /sample:bill_valid_DH0005\.png/);
});

test("AI Inspector is removed from customer ChatPanel and gated to arena mode on /chat", () => {
  const chatPanelSrc = readFileSync(
    resolve(__dirname, "../src/components/store/ChatPanel.tsx"),
    "utf8"
  );
  const chatPageSrc = readFileSync(
    resolve(__dirname, "../src/app/chat/page.tsx"),
    "utf8"
  );
  assert.doesNotMatch(chatPanelSrc, /AiInspector/);
  assert.match(chatPageSrc, /chat\.isArenaMode\s*\?\s*\(/);
  assert.match(chatPageSrc, /chat\.isArenaMode\s*&&\s*inspecting/);
});

test("QuoteTable, TicketCard, and ApprovalCard preserve codes and checkout CTA", () => {
  const quoteSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/QuoteTable.tsx"),
    "utf8"
  );
  const ticketSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/TicketCard.tsx"),
    "utf8"
  );
  const approvalSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/ApprovalCard.tsx"),
    "utf8"
  );
  assert.match(quoteSrc, /Chốt đơn báo giá này/);
  assert.doesNotMatch(ticketSrc, /truncate[^>]*>\s*Phiếu bảo hành/);
  assert.doesNotMatch(approvalSrc, /truncate[^>]*>\s*Phê duyệt/);
});

test("Customer chat hides Guardrail/CRM/error chips and technical status jargon outside arena mode", () => {
  const toolChipsSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/ToolChips.tsx"),
    "utf8"
  );
  const messageListSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/MessageList.tsx"),
    "utf8"
  );
  const chatPageSrc = readFileSync(
    resolve(__dirname, "../src/app/chat/page.tsx"),
    "utf8"
  );
  assert.match(toolChipsSrc, /showGuardrail\s*=\s*Boolean\(technical\s*&&\s*guardrail\)/);
  assert.match(toolChipsSrc, /save_customer_profile/);
  assert.doesNotMatch(messageListSrc, /kiểm chứng phản hồi/);
  assert.match(chatPageSrc, /showTechnicalTrace=\{chat\.isArenaMode\}/);
});

test("Composer preserves right-edge chip scroll fade across viewports and keeps mobile placeholder single-line", () => {
  const composerSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/Composer.tsx"),
    "utf8"
  );
  assert.doesNotMatch(composerSrc, /sm:\[mask-image:none\]/);
  assert.match(composerSrc, /\[mask-image:linear-gradient\(to_right,black_calc\(100%-32px\),transparent\)\]/);
  assert.match(composerSrc, /Nhắn nhu cầu hoặc gửi ảnh\.\.\./);
});

test("UI omits MoMo, Tech Contest, Giám khảo, 20-60-20 ratios, and Python guardrails labels while wiring Split Arena receipt sample", () => {
  const uiFiles = [
    "../src/app/layout.tsx",
    "../src/components/store/SiteChrome.tsx",
    "../src/components/admin/OwnerGate.tsx",
    "../src/components/admin/CommandCenter.tsx",
    "../src/components/chat/AiInspector.tsx",
    "../src/components/admin/TracesXRay.tsx",
  ];
  for (const rel of uiFiles) {
    const src = readFileSync(resolve(__dirname, rel), "utf8");
    assert.doesNotMatch(src, /MoMo|Tech Contest|Phiên Giám khảo|Ban Giám Khảo|20 · 60 · 20|thuần Python/i, rel);
  }
  const inspectorSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/AiInspector.tsx"),
    "utf8"
  );
  assert.doesNotMatch(inspectorSrc, /\bshare:\s*"(?:20|60)%"/);
  const splitSrc = readFileSync(
    resolve(__dirname, "../src/components/admin/SplitArenaPane.tsx"),
    "utf8"
  );
  assert.match(splitSrc, /sample:bill_duplicate_txref\.png/);
});

test("MessageList confirmation CTA, Composer scroll arrows/wheel, and cancelled order badge helper behave cleanly", () => {
  const messageListSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/MessageList.tsx"),
    "utf8"
  );
  const composerSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/Composer.tsx"),
    "utf8"
  );
  const orderCardSrc = readFileSync(
    resolve(__dirname, "../src/components/chat/OrderCard.tsx"),
    "utf8"
  );
  const tracesSrc = readFileSync(
    resolve(__dirname, "../src/components/admin/TracesXRay.tsx"),
    "utf8"
  );
  assert.match(messageListSrc, /Đồng ý chốt đơn/);
  assert.match(messageListSrc, /Đổi thông tin nhận hàng/);
  assert.match(composerSrc, /ChevronRight/);
  assert.match(composerSrc, /onWheel=/);
  assert.match(orderCardSrc, /resolveOrderDisplayBadges/);
  assert.match(orderCardSrc, /Đã hủy đơn/);
  assert.match(tracesSrc, /consult:\s*"Tư vấn"/);
});
