// Chạy client API thật của Frontend (fe/src/lib/auth.ts, admin.ts, sse.ts) trên backend Go.
// Dùng: OWNER_PASSWORD=... node be-go/testdata/fe_client_parity.mjs <thư-mục-fe> <base-url-go>
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const [feDir, goBase = "http://127.0.0.1:8002"] = process.argv.slice(2);
const ownerPassword = process.env.OWNER_PASSWORD ?? "";
if (!feDir) throw new Error("Thiếu đường dẫn thư mục fe/");
const load = createRequire(path.resolve(feDir, "package.json"));
const ts = load("typescript");
load.extensions[".ts"] = (module, filename) => {
  const { outputText } = ts.transpileModule(readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  module._compile(outputText, filename);
};
// localStorage tối thiểu cho các hàm lưu token.
const storage = new Map();
globalThis.window = {
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  addEventListener: () => {},
};
globalThis.localStorage = globalThis.window.localStorage;
process.env.NEXT_PUBLIC_API_BASE_URL = goBase;
const lib = path.resolve(feDir, "src/lib");
const { auth } = load(path.join(lib, "auth.ts"));
const { ownerAdmin } = load(path.join(lib, "admin.ts"));
const { streamChat, ApiRequestError } = load(path.join(lib, "sse.ts"));

const results = [];
async function check(name, fn) {
  try {
    await fn();
    results.push({ name, ok: true });
  } catch (err) {
    results.push({ name, ok: false, error: String(err?.stack ?? err) });
  }
}

const phone = "09" + String(Math.floor(Math.random() * 1e8)).padStart(8, "0");
const sessionId = `fe-go-${Date.now()}`;

await check("catalog: GET /api/products như trang sản phẩm", async () => {
  const res = await fetch(`${goBase}/api/products?q=KB-001&limit=10`);
  const data = await res.json();
  assert.equal(data.items[0].sku, "KB-001");
  assert.equal(typeof data.items[0].price, "number");
});
await check("auth.register → token + hồ sơ", async () => {
  const c = await auth.register({ name: "Khách FE", phone, password: "matkhau123", address: "1 Lê Lợi" });
  assert.equal(c.phone, phone);
  assert.equal(c.address, "1 Lê Lợi");
});
await check("auth.updateProfile", async () => {
  const c = await auth.updateProfile({ device: "MacBook Air M2", customer_type: "doanh nghiệp" });
  assert.equal(c.device, "MacBook Air M2");
  assert.equal(c.customer_type, "b2b");
});
await check("auth.login sai → ApiRequestError tiếng Việt", async () => {
  await assert.rejects(auth.login(phone, "sai-mat-khau"), (e) => e.status === 401 && /chưa đúng/.test(e.message));
});
await check("auth.changePassword + login lại", async () => {
  await auth.changePassword("matkhau123", "matkhaumoi1");
  const c = await auth.login(phone, "matkhaumoi1");
  assert.equal(c.phone, phone);
});
await check("auth.listOrders", async () => {
  const items = await auth.listOrders();
  assert.ok(Array.isArray(items));
});
await check("streamChat với token đăng nhập", async () => {
  const events = [];
  await streamChat({ sessionId, message: "hub usb-c", onEvent: (e) => events.push(e.type ?? e.event) });
  assert.deepEqual(events.slice(0, 1), ["session"]);
  assert.ok(events.includes("message") && events.at(-1) === "done");
});
await check("ownerAdmin: config/login/overview/approvals/orders/inventory/tickets/traces/assistant", async () => {
  const cfg = await ownerAdmin.fetchAuthConfig();
  assert.equal(typeof cfg.demo_login_enabled, "boolean");
  const owner = await ownerAdmin.login("0909000999", ownerPassword);
  assert.equal(owner.auth_mode, "password");
  const ov = await ownerAdmin.fetchOverview();
  assert.equal(typeof ov.paid_revenue_vnd, "number");
  const ap = await ownerAdmin.fetchApprovals({ limit: 5 });
  assert.ok(Array.isArray(ap.items));
  const od = await ownerAdmin.fetchOrders({ limit: 5 });
  assert.ok(od.total >= od.items.length);
  assert.ok(Array.isArray((await ownerAdmin.fetchInventory({ stockFilter: "alert" })).items));
  const tickets = await ownerAdmin.fetchWarrantyTickets();
  assert.ok(Array.isArray(tickets.items));
  if (tickets.items[0]) {
    const t = await ownerAdmin.updateWarrantyTicket(tickets.items[0].code, tickets.items[0].status, "Kiểm tra từ FE");
    assert.equal(t.code, tickets.items[0].code);
  }
  assert.ok(Array.isArray((await ownerAdmin.fetchTraces({ onlyFlagged: true, limit: 3 })).items));
  if (typeof ownerAdmin.askAssistant === "function") {
    const a = await ownerAdmin.askAssistant("Doanh thu tuần này");
    assert.equal(a.intent, "revenue");
  }
});
await check("ownerAdmin.decideApproval mã sai → lỗi 400 tiếng Việt", async () => {
  await assert.rejects(ownerAdmin.decideApproval("XX-1", "approved", {}), (e) => e instanceof ApiRequestError && e.status === 400);
});

for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.ok ? "" : `\n      ${r.error}`}`);
console.log(`${results.filter((r) => r.ok).length}/${results.length} PASS`);
process.exitCode = results.every((r) => r.ok) ? 0 : 1;
