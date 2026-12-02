import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const source = readFileSync(
  new URL("../src/lib/store-autopilot-core.ts", import.meta.url),
  "utf8"
);
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const {
  extractCoShopSkus,
  hasExplicitChatDeviceHint,
  normalizeSkus,
  planAutopilotTurn,
  resolveChatDeviceKey,
} = await import(
  `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`
);

test("detects explicit device, OS, and port hints without false-matching shop or bare laptop", () => {
  assert.equal(resolveChatDeviceKey("Tìm bàn phím cơ cho MacBook Air M2"), "macbook");
  assert.equal(resolveChatDeviceKey("Mình dùng iPad Pro cần hub nào?"), "ipad");
  assert.equal(resolveChatDeviceKey("Máy ThinkPad không có cổng C thì cắm sao?"), "windows-usba");
  assert.equal(resolveChatDeviceKey("Laptop HP của mình cần chuột êm"), "windows-usbc");
  assert.equal(resolveChatDeviceKey("Máy HP, màn Dell cần hub nào?"), "windows-usbc");
  assert.equal(resolveChatDeviceKey("Laptop Asus Zenbook 14"), "windows-usbc");
  assert.equal(resolveChatDeviceKey("Máy chỉ có USB-A"), "windows-usba");
  assert.equal(resolveChatDeviceKey("Máy chỉ có cổng USB-C"), "windows-usbc");

  // Câu dài > 255 ký tự vẫn trích được device key chuẩn mà không cần gửi rawText dài lên BE.
  const longMacPrompt = `${"Mình cần setup góc làm việc tối giản gồm bàn phím cơ, chuột công thái học, đèn treo màn hình và hub chuyển đổi gọn gàng cho ".repeat(3)}MacBook Pro M3 dùng hằng ngày`;
  assert.ok(longMacPrompt.length > 255);
  assert.equal(resolveChatDeviceKey(longMacPrompt), "macbook");

  assert.equal(hasExplicitChatDeviceHint("Nhờ shop kiểm tra đơn DH-0001"), false);
  assert.equal(hasExplicitChatDeviceHint("Góc bàn laptop đặt thấp mỏi cổ"), false);
  assert.equal(hasExplicitChatDeviceHint("Mặc áo ấm ngồi làm việc"), false);
  // Mã SKU tai nghe HP-001..005 và tên sản phẩm có (Mac/Win) hay USB-C/Thunderbolt không phải máy của khách.
  assert.equal(resolveChatDeviceKey("Báo giá tai nghe HP-001"), null);
  assert.equal(resolveChatDeviceKey("Tư vấn mã HP-004 còn hàng không?"), null);
  assert.equal(
    resolveChatDeviceKey("Báo giá 1 Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win)"),
    null
  );
  assert.equal(
    resolveChatDeviceKey("Dock Thunderbolt 4 PortLink Studio 14-in-1 (HUB-004)"),
    null
  );
  assert.equal(resolveChatDeviceKey("Cáp USB4 dài 1m có sạc nhanh không?"), null);
  assert.equal(
    hasExplicitChatDeviceHint("Báo giá giúp mình 2 Hub USB-C PortLink Pro (HUB-001)"),
    false
  );
  assert.equal(hasExplicitChatDeviceHint("Cáp Type-C dài 2m còn hàng không?"), false);

  assert.deepEqual(normalizeSkus([" kb-001 ", "KB-001", "ms-001"]), ["KB-001", "MS-001"]);
  assert.deepEqual(
    extractCoShopSkus([
      {
        type: "products",
        items: [{ sku: "kb-001", name: "K2", price: 1000, stock: 1, related: [{ sku: "wr-001", name: "WR" }] }],
      },
    ]),
    { skus: ["KB-001"], relatedSkus: ["WR-001"] }
  );
});

test("routes product search from home page to /san-pham and merges DeviceLens notice", () => {
  const decision = planAutopilotTurn({
    enabled: true,
    isAuthed: false,
    pathname: "/",
    userText: "Tìm phím cơ cho MacBook Air M2",
    matchedChatDevice: { key: "macbook", label: "MacBook (USB-C / Thunderbolt)" },
    artifacts: [
      {
        type: "products",
        items: [
          {
            sku: "KB-001",
            name: "Keychron K2",
            price: 1890000,
            stock: 10,
            related: [{ sku: "HUB-001", name: "Hub USB-C" }],
          },
        ],
      },
    ],
  });

  assert.deepEqual(decision.coShop, { skus: ["KB-001"], relatedSkus: ["HUB-001"] });
  assert.equal(decision.navigation?.stage, "lens");
  assert.equal(decision.navigation?.targetHref, "/san-pham");
  assert.equal(decision.navigation?.navMode, "push");
  assert.equal(decision.navigation?.revealShortlist, false);
});

test("routes quote artifact to /san-pham and reveals shortlist with integer qty count only", () => {
  const decision = planAutopilotTurn({
    enabled: true,
    isAuthed: true,
    pathname: "/tai-khoan",
    userText: "Báo giá sỉ 6 KB-001 và 4 MS-001",
    artifacts: [
      {
        type: "quote",
        lines: [
          { sku: "KB-001", name: "Keychron K2", qty: 6, unit_price: 1890000, line_total: 11340000 },
          { sku: "MS-001", name: "Logitech MX", qty: 4, unit_price: 2190000, line_total: 8760000 },
        ],
        subtotal: 20100000,
        discount: 1005000,
        total: 19095000,
        installment: null,
        warnings: [],
      },
      // Phiếu xin duyệt giảm thêm chưa gắn mã đơn không được kéo khách khỏi bước báo giá
      {
        type: "approval",
        code: "AP-0009",
        approval_kind: "b2b_discount",
        order_code: null,
        status: "pending",
        priority: "normal",
        summary: "Xin giảm giá thêm",
      },
    ],
  });

  assert.equal(decision.quoteLines.length, 2);
  assert.equal(decision.navigation?.stage, "shortlist");
  assert.equal(decision.navigation?.targetHref, "/san-pham");
  assert.equal(decision.navigation?.revealShortlist, true);
  assert.match(decision.navigation?.notice ?? "", /10 món/);
});

test("routes order/receipt/ticket turns to /tai-khoan for authed users, and stays in place for guests", () => {
  const orderArtifacts = [
    {
      type: "order",
      order_code: "dh-0005",
      order_status: "pending",
      payment_status: "pending",
      payment_method: "vietqr",
      total: 2280000,
    },
  ];

  const authedFromCatalog = planAutopilotTurn({
    enabled: true,
    isAuthed: true,
    pathname: "/san-pham",
    userText: "Chốt đơn chuyển khoản nhé",
    matchedChatDevice: { key: "macbook", label: "MacBook" },
    artifacts: orderArtifacts,
  });
  assert.equal(authedFromCatalog.orderActivityCode, "DH-0005");
  assert.equal(authedFromCatalog.navigation?.stage, "account");
  assert.equal(authedFromCatalog.navigation?.targetHref, "/tai-khoan?tab=orders&order=DH-0005");
  assert.equal(authedFromCatalog.navigation?.navMode, "push");

  const authedAlreadyOnAccount = planAutopilotTurn({
    enabled: true,
    isAuthed: true,
    pathname: "/tai-khoan",
    userText: "Kiểm tra bảo hành DH-0005",
    artifacts: [
      {
        type: "ticket",
        code: "BH-0012",
        order_code: "DH-0005",
        status: "open",
        priority: "high",
        summary: "Lỗi phím",
      },
    ],
  });
  assert.equal(authedAlreadyOnAccount.navigation?.navMode, "replace");

  const guestCheckout = planAutopilotTurn({
    enabled: true,
    isAuthed: false,
    pathname: "/san-pham",
    userText: "Đặt đơn này",
    artifacts: orderArtifacts,
  });
  assert.equal(guestCheckout.orderActivityCode, "DH-0005");
  assert.equal(guestCheckout.navigation?.targetHref, null);
  assert.equal(guestCheckout.navigation?.navMode, "none");
  assert.equal(guestCheckout.navigation?.guestOrderCode, "DH-0005");
});

test("extracts data but suppresses navigation when Autopilot toggle is off", () => {
  const decision = planAutopilotTurn({
    enabled: false,
    isAuthed: true,
    pathname: "/",
    userText: "Tìm hub cho iPad",
    matchedChatDevice: { key: "ipad", label: "iPad cổng USB-C" },
    artifacts: [
      {
        type: "products",
        items: [{ sku: "HUB-001", name: "Hub", price: 890000, stock: 5, related: [] }],
      },
    ],
  });

  assert.deepEqual(decision.coShop, { skus: ["HUB-001"], relatedSkus: [] });
  assert.equal(decision.navigation, null);
});
