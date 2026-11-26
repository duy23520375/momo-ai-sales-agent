"use client";

import { useSyncExternalStore } from "react";

import { fetchProducts, formatFriendlyNetworkError } from "@/lib/sse";
import type { CatalogProduct } from "@/lib/types";

type CatalogState =
  | { status: "loading"; items: CatalogProduct[]; error: null }
  | { status: "ready"; items: CatalogProduct[]; error: null }
  | { status: "error"; items: CatalogProduct[]; error: string };

const LOADING: CatalogState = { status: "loading", items: [], error: null };

// Kho dùng chung trong phiên: chuyển trang giữa trang chủ ↔ danh mục ↔ chi tiết không tải lại.
let snapshot: CatalogState = LOADING;
let inflight = false;
const listeners = new Set<() => void>();

function publish(next: CatalogState) {
  snapshot = next;
  listeners.forEach((listener) => listener());
}

function loadCatalog() {
  if (inflight || snapshot.status === "ready") {
    return;
  }
  inflight = true;
  if (snapshot.status === "error") {
    publish(LOADING);
  }
  fetchProducts({ limit: 50 })
    .then(
      (data) => publish({ status: "ready", items: data.items, error: null }),
      (err: unknown) =>
        publish({ status: "error", items: [], error: formatFriendlyNetworkError(err) })
    )
    .finally(() => {
      inflight = false;
    });
}

// Gọi API ngay khi bundle phía client được nạp, không đợi React hydrate xong: khách thấy sản phẩm
// sớm hơn. useSyncExternalStore dùng snapshot "đang tải" lúc hydrate nên HTML server và client
// vẫn khớp, rồi mới cập nhật sang dữ liệu thật.
if (typeof window !== "undefined") {
  loadCatalog();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  // Lần tải đầu lỗi (mất mạng...): component mới mount sẽ thử lại một lần.
  if (snapshot.status === "error") {
    loadCatalog();
  }
  return () => {
    listeners.delete(listener);
  };
}

/** Toàn bộ catalog (≤ 50 SKU) lấy từ `GET /api/products`, kèm tồn kho thật. */
export function useCatalog(): CatalogState & { retry: () => void } {
  const state = useSyncExternalStore(
    subscribe,
    () => snapshot,
    () => LOADING
  );
  return { ...state, retry: loadCatalog };
}
