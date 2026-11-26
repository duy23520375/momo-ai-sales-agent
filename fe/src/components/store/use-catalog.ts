"use client";

import { useEffect, useState } from "react";

import { fetchProducts, formatFriendlyNetworkError } from "@/lib/sse";
import type { CatalogProduct } from "@/lib/types";

type CatalogState =
  | { status: "loading"; items: CatalogProduct[]; error: null }
  | { status: "ready"; items: CatalogProduct[]; error: null }
  | { status: "error"; items: CatalogProduct[]; error: string };

// Bộ nhớ đệm trong phiên: chuyển trang giữa trang chủ ↔ danh mục ↔ chi tiết không tải lại.
let cache: CatalogProduct[] | null = null;
let inflight: Promise<CatalogProduct[]> | null = null;

function loadCatalog(): Promise<CatalogProduct[]> {
  if (cache) {
    return Promise.resolve(cache);
  }
  if (!inflight) {
    inflight = fetchProducts({ limit: 50 })
      .then((data) => {
        cache = data.items;
        return data.items;
      })
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

/** Toàn bộ catalog (≤ 50 SKU) lấy từ `GET /api/products`, kèm tồn kho thật. */
export function useCatalog(): CatalogState & { retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<CatalogState>(() =>
    cache
      ? { status: "ready", items: cache, error: null }
      : { status: "loading", items: [], error: null }
  );

  useEffect(() => {
    let alive = true;
    loadCatalog().then(
      (items) => {
        if (alive) {
          setState({ status: "ready", items, error: null });
        }
      },
      (err: unknown) => {
        if (alive) {
          setState({ status: "error", items: [], error: formatFriendlyNetworkError(err) });
        }
      }
    );
    return () => {
      alive = false;
    };
  }, [attempt]);

  return {
    ...state,
    retry: () => {
      setState({ status: "loading", items: [], error: null });
      setAttempt((n) => n + 1);
    },
  };
}
