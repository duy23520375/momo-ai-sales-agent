"use client";

import { useSyncExternalStore } from "react";

import { extractCoShopSkus, normalizeSkus } from "@/lib/store-autopilot-core";

/**
 * Cầu nối AI Co-Shopping giữa Trợ lý AI (`ChatWidget` / `/chat`) và mặt bằng cửa hàng (`/san-pham`).
 * Chỉ truyền danh sách mã SKU + nhãn ngữ cảnh để lọc, cuộn và làm sáng thẻ sản phẩm trực tiếp
 * trên kệ hàng — tuyệt đối KHÔNG tính toán tiền tệ ở Frontend (`BR-01`, `AGENTS.md` Luật #4).
 */
export interface CoShoppingState {
  /** Các mã SKU chính mà AI vừa đề xuất hoặc lập bảng báo giá. */
  skus: string[];
  /** Các mã SKU phụ kiện tương thích / thay thế 1-hop (`kb_edges`) đi kèm. */
  relatedSkus: string[];
  /** Câu hỏi hoặc tóm tắt nhu cầu gần nhất của khách để hiển thị trên thanh Spotlight. */
  label: string;
  /** Bật chế độ lọc kệ hàng chỉ chiếu vào nhóm sản phẩm AI vừa chọn. */
  filterActive: boolean;
  /** Có hiển thị thêm các món tương thích 1-hop (`relatedSkus`) khi đang lọc hay không. */
  includeRelated: boolean;
  /** Tăng mỗi lần AI cập nhật kệ hàng để kích hoạt cuộn mượt & hiệu ứng phát sáng. */
  revision: number;
}

const SERVER_STATE: CoShoppingState = {
  skus: [],
  relatedSkus: [],
  label: "",
  filterActive: false,
  includeRelated: false,
  revision: 0,
};

let state: CoShoppingState = SERVER_STATE;
const listeners = new Set<() => void>();

function emit(next: CoShoppingState) {
  state = next;
  listeners.forEach((l) => l());
}

export const coShopping = {
  publish(params: {
    skus: Iterable<string>;
    relatedSkus?: Iterable<string>;
    label?: string;
    activateFilter?: boolean;
  }) {
    const skus = normalizeSkus(params.skus);
    if (skus.length === 0) {
      return;
    }
    const primarySet = new Set(skus);
    const relatedSkus = normalizeSkus(params.relatedSkus ?? []).filter(
      (sku) => !primarySet.has(sku)
    );
    const nextLabel = (params.label ?? "").trim().slice(0, 140) || state.label;
    const nextFilter = params.activateFilter ?? state.filterActive;

    emit({
      skus,
      relatedSkus,
      label: nextLabel,
      filterActive: nextFilter,
      includeRelated: state.includeRelated && relatedSkus.length > 0,
      revision: state.revision + 1,
    });
  },

  /** Trích xuất danh sách SKU từ danh sách artifact của một lượt trả lời AI. */
  extractFromArtifacts: extractCoShopSkus,

  setFilterActive(active: boolean) {
    if (state.skus.length === 0) {
      return;
    }
    emit({
      ...state,
      filterActive: active,
      revision: active ? state.revision + 1 : state.revision,
    });
  },

  toggleIncludeRelated() {
    if (state.relatedSkus.length === 0) {
      return;
    }
    emit({ ...state, includeRelated: !state.includeRelated });
  },

  clear() {
    if (state.skus.length === 0 && !state.filterActive) {
      return;
    }
    emit({ ...SERVER_STATE, revision: state.revision });
  },

  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

export function useCoShopping(): CoShoppingState {
  return useSyncExternalStore(
    coShopping.subscribe,
    () => state,
    () => SERVER_STATE
  );
}
