import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/lib/chat-approval-updates.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { mergeApprovalUpdates } = await import(
  `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`
);

const pending = {
  type: "approval",
  approval_kind: "b2b_discount",
  code: "AP-0017",
  order_code: "DH-0042",
  status: "pending",
  priority: "normal",
  summary: "Yêu cầu giá sỉ",
};
const approved = {
  ...pending,
  status: "approved",
  customer_message: "Chủ shop đã duyệt đơn.",
  approved_discount_pct: 17,
};
const qr = {
  type: "qr",
  approval_code: "AP-0017",
  order_code: "DH-0042",
  amount: 738700,
  url: "https://img.vietqr.io/image/example.png?amount=738700",
};
const message = (id, artifacts) => ({ id, role: "assistant", text: `Message ${id}`, artifacts });

test("moves an older QR next to the approved request without replacing the active turn", () => {
  const old = { ...qr, type: "vietqr", approval_code: undefined, amount: 890000 };
  const unrelatedQr = { ...old, order_code: "DH-1100" };
  const activeTurn = { ...message("in-flight", []), tools: [{ name: "search", status: "running" }] };
  const local = [message("before", [old, unrelatedQr]), message("approval", [pending]), activeTurn];
  const history = [message("msg-2", [approved, qr])];
  const merged = mergeApprovalUpdates(local, history);
  assert.deepEqual(merged[0].artifacts, [unrelatedQr]);
  assert.deepEqual(merged[1], message("approval", [approved, qr]));
  assert.equal(merged[2], activeTurn);
  assert.equal(mergeApprovalUpdates(merged, history), merged);
});

test("attaches a QR only to its approved request for the same order", () => {
  const rejected = { ...pending, status: "rejected", customer_message: "Chủ shop đã từ chối." };
  const local = [message("local", [pending])];
  assert.deepEqual(
    mergeApprovalUpdates(local, [message("msg-2", [rejected, qr])])[0].artifacts,
    [{ ...rejected, approved_discount_pct: undefined }]
  );
  for (const unrelated of [
    { ...qr, approval_code: "AP-9999" },
    { ...qr, order_code: "DH-9999" },
  ]) {
    assert.deepEqual(
      mergeApprovalUpdates(local, [message("msg-2", [approved, unrelated])])[0].artifacts,
      [approved]
    );
  }
});

test("attaches an authorized QR returned after the approval is already shown", () => {
  const local = [message("approval", [approved])];
  const history = [message("msg-2", [approved, qr]), message("msg-3", [approved])];
  assert.deepEqual(mergeApprovalUpdates(local, history)[0].artifacts, [approved, qr]);
});
