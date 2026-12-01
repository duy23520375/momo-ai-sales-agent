"use client";

import { useSyncExternalStore } from "react";

import type { CatalogProduct, QuoteLine } from "@/lib/types";
import { productImage } from "@/lib/catalog";

/**
 * Danh sách sản phẩm khách đang quan tâm (lưu localStorage).
 * Chỉ lưu SKU, tên, đơn giá hiển thị và số lượng — tổng tiền, chiết khấu sỉ và trả góp
 * luôn do Backend tính khi trợ lý AI báo giá (AGENTS.md luật 4).
 */
export interface ShortlistItem {
  sku: string;
  name: string;
  price: number;
  image: string;
  qty: number;
}

interface ShortlistState {
  items: ShortlistItem[];
  open: boolean;
}

const STORAGE_KEY = "techdesk_shortlist";
const MAX_QTY = 99;
const SERVER_STATE: ShortlistState = { items: [], open: false };

let state: ShortlistState = SERVER_STATE;
let loaded = false;
const listeners = new Set<() => void>();

function load() {
  if (loaded || typeof window === "undefined") {
    return;
  }
  loaded = true;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (Array.isArray(parsed)) {
      const items = parsed
        .filter(
          (it): it is Record<string, unknown> =>
            Boolean(it) &&
            typeof it === "object" &&
            typeof (it as Record<string, unknown>).sku === "string" &&
            typeof (it as Record<string, unknown>).name === "string" &&
            Number.isInteger((it as Record<string, unknown>).price) &&
            Number.isInteger((it as Record<string, unknown>).qty)
        )
        .map((it) => {
          const sku = it.sku as string;
          const rawImg = typeof it.image === "string" && it.image.trim() ? it.image : null;
          return {
            sku,
            name: it.name as string,
            price: it.price as number,
            image: rawImg ?? productImage({ sku, image_url: null }),
            qty: Math.max(1, Math.min(MAX_QTY, it.qty as number)),
          };
        });
      state = { ...state, items };
    }
  } catch {
    // Bỏ qua dữ liệu hỏng trong localStorage
  }
}

function emit(next: ShortlistState) {
  state = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next.items));
  } catch {
    // Trình duyệt chặn localStorage: vẫn giữ trong bộ nhớ
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  load();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot() {
  load();
  return state;
}

function getServerSnapshot() {
  return SERVER_STATE;
}

export function useShortlist(): ShortlistState {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}

export const shortlist = {
  add(product: Pick<CatalogProduct, "sku" | "name" | "price" | "image_url">) {
    load();
    const existing = state.items.find((it) => it.sku === product.sku);
    const items = existing
      ? state.items.map((it) =>
          it.sku === product.sku ? { ...it, qty: Math.min(MAX_QTY, it.qty + 1) } : it
        )
      : [
          ...state.items,
          {
            sku: product.sku,
            name: product.name,
            price: product.price,
            image: productImage(product),
            qty: 1,
          },
        ];
    emit({ ...state, items });
  },
  /** Thêm cả bộ: món chưa có được thêm, món đã có được nâng lên ít nhất số lượng của bộ. */
  addMany(
    products: Array<
      Pick<CatalogProduct, "sku" | "name" | "price" | "image_url"> & { qty?: number }
    >
  ) {
    load();
    if (!products.length) {
      return;
    }
    const nextMap = new Map(state.items.map((it) => [it.sku, { ...it }]));
    for (const product of products) {
      const addQty = Math.max(1, Math.min(MAX_QTY, Math.round(product.qty ?? 1)));
      const found = nextMap.get(product.sku);
      if (found) {
        // Gom cả bộ là "đảm bảo đủ số lượng của bộ": bấm lại không nhân đôi số món.
        found.qty = Math.max(found.qty, addQty);
      } else {
        nextMap.set(product.sku, {
          sku: product.sku,
          name: product.name,
          price: product.price,
          image: productImage(product),
          qty: addQty,
        });
      }
    }
    emit({ ...state, items: Array.from(nextMap.values()) });
  },
  /**
   * Đồng bộ trực tiếp danh sách báo giá từ `QuoteArtifact` của Backend (Đột phá 3).
   * Chỉ chép `sku`, `name`, `unit_price` và `qty` nguyên dương từ Backend — tuyệt đối không tính tổng (`BR-01`).
   */
  syncFromQuote(lines: QuoteLine[], imageBySku?: ReadonlyMap<string, string | null>) {
    load();
    if (!lines.length) {
      return;
    }
    const existingImages = new Map(state.items.map((it) => [it.sku.toUpperCase(), it.image]));
    const seen = new Set<string>();
    const nextItems: ShortlistItem[] = [];

    for (const line of lines) {
      const sku = line.sku.trim().toUpperCase();
      if (!sku || seen.has(sku) || !Number.isInteger(line.unit_price) || !Number.isInteger(line.qty)) {
        continue;
      }
      seen.add(sku);
      const qty = Math.max(1, Math.min(MAX_QTY, line.qty));
      const knownImg = imageBySku?.get(sku) ?? existingImages.get(sku) ?? null;
      nextItems.push({
        sku,
        name: line.name,
        price: line.unit_price,
        image: knownImg || productImage({ sku, image_url: null }),
        qty,
      });
    }

    if (nextItems.length > 0) {
      emit({ ...state, items: nextItems });
    }
  },
  setQty(sku: string, qty: number) {
    const clamped = Math.max(1, Math.min(MAX_QTY, Math.round(qty)));
    emit({
      ...state,
      items: state.items.map((it) => (it.sku === sku ? { ...it, qty: clamped } : it)),
    });
  },
  remove(sku: string) {
    emit({ ...state, items: state.items.filter((it) => it.sku !== sku) });
  },
  clear() {
    emit({ ...state, items: [] });
  },
  setOpen(open: boolean) {
    if (state.open !== open) {
      emit({ ...state, open });
    }
  },
};

/** Câu nhờ trợ lý AI báo giá cho cả danh sách — Backend sẽ tính tổng & ưu đãi. */
export function shortlistPrompt(items: ShortlistItem[]): string {
  const lines = items.map((it) => `${it.qty} x ${it.sku} (${it.name})`).join(", ");
  return `Báo giá giúp mình các sản phẩm sau và cho mình phương án trả góp nếu có: ${lines}.`;
}
