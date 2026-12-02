import type { ChatArtifact, QuoteLine } from "./types";

export type AutopilotStage = "catalog" | "lens" | "shortlist" | "account";

export interface MatchedChatDevice {
  key: string;
  label: string;
}

export interface AutopilotTurnInput {
  enabled: boolean;
  isAuthed: boolean;
  pathname: string;
  userText: string;
  artifacts: ChatArtifact[] | undefined;
  matchedChatDevice?: MatchedChatDevice | null;
}

export interface AutopilotNavigation {
  stage: AutopilotStage;
  /** Đường dẫn cần chuyển tới (`null` nếu đang đứng đúng trang hoặc khách vãng lai ở bước đơn hàng). */
  targetHref: string | null;
  navMode: "push" | "replace" | "none";
  /** Mở Khay góc bàn & Thanh giá sỉ (song song trên màn lớn, thanh 1 chạm trên màn nhỏ). */
  revealShortlist: boolean;
  /** Thông báo ngắn hiển thị dưới tiêu đề khung chat. */
  notice: string;
  /** Mã đơn của khách vãng lai (để hiện gợi ý đăng nhập không ép chuyển trang). */
  guestOrderCode?: string | null;
}

export interface AutopilotDecision {
  orderActivityCode: string | null;
  hasOrderActivity: boolean;
  quoteLines: QuoteLine[];
  coShop: { skus: string[]; relatedSkus: string[] } | null;
  navigation: AutopilotNavigation | null;
}

export type CanonicalDeviceKey = "macbook" | "ipad" | "windows-usbc" | "windows-usba";

const MULTI_OS_SUFFIX_RE =
  /\(\s*(?:mac(?:os)?|win(?:dows)?|ipad(?:os)?)\s*(?:\/|,|&|\+)\s*(?:mac(?:os)?|win(?:dows)?|ipad(?:os)?)\s*\)/gi;
const SKU_OR_CODE_RE = /\b[a-z]{2,4}-\d{3,4}\b/gi;

const IPAD_HINT_RE =
  /(?:^|[\s,.;:!?()'"/])(?:ipad|ipados)(?:$|[\s,.;:!?()'"/])/i;
const MAC_HINT_RE =
  /(?:^|[\s,.;:!?()'"/])(?:macbook|imac|macos|mac)(?:$|[\s,.;:!?()'"/])/i;
const WINDOWS_USBA_HINT_RE =
  /(?:không\s+có\s+(?:cổng\s+)?(?:usb[\s-]*c|type[\s-]*c|thunderbolt|c(?=$|[\s,.;:!?()'"/]))|chỉ\s+có\s+(?:cổng\s+)?usb[\s-]*a(?:$|[\s,.;:!?()'"/]))/i;
const WINDOWS_BRAND_HINT_RE =
  /(?:^|[\s,.;:!?()'"/])(?:windows|thinkpad|ideapad|legion|dell|xps|hp|asus|zenbook|vivobook|rog|lenovo|acer|msi|surface|pc)(?:$|[\s,.;:!?()'"/])/i;
const WINDOWS_USBC_PORT_HINT_RE =
  /(?:chỉ\s+có\s+(?:cổng\s+)?(?:usb[\s-]*c|type[\s-]*c)|(?:máy|laptop)\s+(?:có\s+|dùng\s+|hỗ\s+trợ\s+)?(?:cổng\s+)?(?:thunderbolt|usb4))(?:$|[\s,.;:!?()'"/])/i;

/**
 * Chuẩn hóa thiết bị khách nhắc tới trong câu chat thành 1 trong 4 khóa chuẩn của Backend.
 * Loại bỏ mã SKU/đơn (`HP-001`, `HUB-004`...) và nhãn đa hệ điều hành `(Mac/Win)` trước khi soi,
 * nhờ đó vừa tránh gọi `/compatibility?device_text=...` bị `422` khi > 255 ký tự, vừa tận dụng cache theo `device`.
 */
export function resolveChatDeviceKey(raw: string): CanonicalDeviceKey | null {
  const sanitized = raw
    .trim()
    .replace(MULTI_OS_SUFFIX_RE, " ")
    .replace(SKU_OR_CODE_RE, " ");
  if (!sanitized) {
    return null;
  }
  if (IPAD_HINT_RE.test(sanitized)) {
    return "ipad";
  }
  if (MAC_HINT_RE.test(sanitized)) {
    return "macbook";
  }
  if (WINDOWS_USBA_HINT_RE.test(sanitized)) {
    return "windows-usba";
  }
  if (WINDOWS_BRAND_HINT_RE.test(sanitized) || WINDOWS_USBC_PORT_HINT_RE.test(sanitized)) {
    return "windows-usbc";
  }
  return null;
}

/**
 * Phát hiện nhanh câu chat có nhắc cụ thể tới thiết bị / hệ điều hành / chuẩn cổng hay không.
 * Cố ý KHÔNG bắt từ "laptop" đứng trơ trọi (vd "laptop đặt thấp mỏi cổ") để tránh gán nhầm sang Windows.
 */
export function hasExplicitChatDeviceHint(raw: string): boolean {
  return resolveChatDeviceKey(raw) !== null;
}

export function normalizeSkus(raw: Iterable<string>): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of raw) {
    const clean = item.trim().toUpperCase();
    if (clean && !seen.has(clean)) {
      seen.add(clean);
      out.push(clean);
    }
  }
  return out;
}

export function extractCoShopSkus(
  artifacts: ChatArtifact[] | undefined
): { skus: string[]; relatedSkus: string[] } | null {
  if (!artifacts?.length) {
    return null;
  }
  const primary: string[] = [];
  const related: string[] = [];
  for (const art of artifacts) {
    if (art.type === "products" && Array.isArray(art.items)) {
      for (const item of art.items) {
        if (item?.sku) {
          primary.push(item.sku);
        }
        for (const rel of item?.related ?? []) {
          if (rel?.sku) {
            related.push(rel.sku);
          }
        }
      }
    } else if (art.type === "quote" && Array.isArray(art.lines)) {
      for (const line of art.lines) {
        if (line?.sku) {
          primary.push(line.sku);
        }
      }
    }
  }
  const skus = normalizeSkus(primary);
  if (skus.length === 0) {
    return null;
  }
  const primarySet = new Set(skus);
  return {
    skus,
    relatedSkus: normalizeSkus(related).filter((sku) => !primarySet.has(sku)),
  };
}

function extractLatestQuoteLines(artifacts: ChatArtifact[] | undefined): QuoteLine[] {
  if (!artifacts?.length) {
    return [];
  }
  for (let i = artifacts.length - 1; i >= 0; i -= 1) {
    const art = artifacts[i];
    if (art?.type === "quote" && Array.isArray(art.lines) && art.lines.length > 0) {
      return art.lines.filter(
        (line): line is QuoteLine =>
          Boolean(line?.sku) &&
          typeof line.name === "string" &&
          Number.isInteger(line.unit_price) &&
          Number.isInteger(line.qty) &&
          line.qty > 0
      );
    }
  }
  return [];
}

function extractOrderActivity(artifacts: ChatArtifact[] | undefined): {
  orderCode: string | null;
  hasOrderActivity: boolean;
  isCareStage: boolean;
} {
  if (!artifacts?.length) {
    return { orderCode: null, hasOrderActivity: false, isCareStage: false };
  }
  let orderCode: string | null = null;
  let hasOrderActivity = false;
  let hasDirectCareArtifact = false;

  for (const art of artifacts) {
    if (art.type === "order") {
      hasOrderActivity = true;
      hasDirectCareArtifact = true;
      if (art.order_code?.trim()) {
        orderCode = art.order_code.trim().toUpperCase();
      }
    } else if (art.type === "qr" || art.type === "vietqr") {
      hasOrderActivity = true;
      hasDirectCareArtifact = true;
      if (!orderCode && art.order_code?.trim()) {
        orderCode = art.order_code.trim().toUpperCase();
      }
    } else if (art.type === "ticket") {
      hasOrderActivity = true;
      hasDirectCareArtifact = true;
      if (!orderCode && art.order_code?.trim()) {
        orderCode = art.order_code.trim().toUpperCase();
      }
    } else if (art.type === "approval") {
      hasOrderActivity = true;
      if (!orderCode && art.order_code?.trim()) {
        orderCode = art.order_code.trim().toUpperCase();
      }
    }
  }

  return {
    orderCode,
    hasOrderActivity,
    isCareStage: Boolean(orderCode) || hasDirectCareArtifact,
  };
}

/**
 * Quyết định điều hướng mặt bằng cửa hàng sau một lượt trả lời của AI (20% Lead – 60% Sale – 20% Care).
 * Tuyệt đối chỉ đếm số lượng `qty`, không nhân/cộng tiền tệ ở Frontend (`BR-01`).
 */
export function planAutopilotTurn(input: AutopilotTurnInput): AutopilotDecision {
  const { enabled, isAuthed, pathname, artifacts, matchedChatDevice } = input;
  const { orderCode, hasOrderActivity, isCareStage } = extractOrderActivity(artifacts);
  const quoteLines = extractLatestQuoteLines(artifacts);
  const coShop = extractCoShopSkus(artifacts);

  if (!enabled) {
    return {
      orderActivityCode: orderCode,
      hasOrderActivity,
      quoteLines,
      coShop,
      navigation: null,
    };
  }

  // Ưu tiên 1 — Chặng Care / Đơn hàng (Đột phá 4): tạo đơn, VietQR, đối soát biên lai, bảo hành BH-xxxx.
  if (isCareStage) {
    if (isAuthed) {
      const targetHref = orderCode
        ? `/tai-khoan?tab=orders&order=${encodeURIComponent(orderCode)}`
        : "/tai-khoan?tab=orders";
      return {
        orderActivityCode: orderCode,
        hasOrderActivity: true,
        quoteLines,
        coShop,
        navigation: {
          stage: "account",
          targetHref,
          navMode: pathname === "/tai-khoan" ? "replace" : "push",
          revealShortlist: false,
          notice: orderCode
            ? `Đã chuyển tới Trạm đơn hàng · ${orderCode}`
            : "Đã chuyển tới Trạm đơn hàng của bạn",
        },
      };
    }
    return {
      orderActivityCode: orderCode,
      hasOrderActivity: true,
      quoteLines,
      coShop,
      navigation: {
        stage: "account",
        targetHref: null,
        navMode: "none",
        revealShortlist: false,
        guestOrderCode: orderCode ?? "",
        notice: orderCode
          ? `Đơn ${orderCode} đã sẵn sàng · Đăng nhập để quản lý 1 chạm`
          : "Đăng nhập để theo dõi đơn & hậu mãi 1 chạm",
      },
    };
  }

  // Ưu tiên 2 — Chặng Sale / Báo giá & Giá sỉ B2B (Đột phá 3): đồng bộ shortlist + mở Sơ đồ góc bàn.
  if (quoteLines.length > 0) {
    const totalQty = quoteLines.reduce((sum, line) => sum + line.qty, 0);
    const onCatalog = pathname === "/san-pham";
    return {
      orderActivityCode: orderCode,
      hasOrderActivity,
      quoteLines,
      coShop,
      navigation: {
        stage: "shortlist",
        targetHref: onCatalog ? null : "/san-pham",
        navMode: onCatalog ? "none" : "push",
        revealShortlist: true,
        notice: `Đã gom ${totalQty} món vào Khay góc bàn & tiến độ giá sỉ`,
      },
    };
  }

  // Ưu tiên 3 — Chặng Lead / Tư vấn & Quét góc bàn (Đột phá 1 + 2): chiếu sản phẩm lên /san-pham.
  if (coShop) {
    const onCatalog = pathname === "/san-pham";
    return {
      orderActivityCode: orderCode,
      hasOrderActivity,
      quoteLines,
      coShop,
      navigation: {
        stage: matchedChatDevice ? "lens" : "catalog",
        targetHref: onCatalog ? null : "/san-pham",
        navMode: onCatalog ? "none" : "push",
        revealShortlist: false,
        notice: matchedChatDevice
          ? `Đã chiếu ${coShop.skus.length} món lên kệ · Soi theo ${matchedChatDevice.label}`
          : `Đã chiếu ${coShop.skus.length} thiết bị phù hợp lên kệ hàng`,
      },
    };
  }

  // Ưu tiên 4 — Khách hỏi tương thích theo máy (Đột phá 2) dù lượt này chưa gọi search_products.
  if (matchedChatDevice) {
    const onCatalog = pathname === "/san-pham";
    return {
      orderActivityCode: orderCode,
      hasOrderActivity,
      quoteLines,
      coShop: null,
      navigation: {
        stage: "lens",
        targetHref: onCatalog ? null : "/san-pham",
        navMode: onCatalog ? "none" : "push",
        revealShortlist: false,
        notice: `Đã bật Ống kính tương thích: ${matchedChatDevice.label}`,
      },
    };
  }

  return {
    orderActivityCode: orderCode,
    hasOrderActivity,
    quoteLines,
    coShop: null,
    navigation: null,
  };
}
