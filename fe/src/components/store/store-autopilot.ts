"use client";

import { useSyncExternalStore } from "react";

import { onIdentityChange } from "@/lib/auth";
import type { AutopilotNavigation, AutopilotStage } from "@/lib/store-autopilot-core";

export const SIDE_BY_SIDE_MEDIA_QUERY = "(min-width: 1280px)";
const STORAGE_KEY = "techdesk.autopilot";

export interface AutopilotNotice {
  stage: AutopilotStage;
  text: string;
  targetHref: string | null;
  guestOrderCode?: string | null;
  revealShortlist: boolean;
  nonce: number;
}

export interface StoreAutopilotState {
  /** Bật/tắt chế độ AI tự động chuyển mặt bằng cửa hàng (mặc định: true). */
  enabled: boolean;
  /** Mã đơn `DH-xxxx` cần tự cuộn và làm sáng trên trang `/tai-khoan`. */
  focusedOrderCode: string | null;
  /** Tăng mỗi khi AI tạo đơn / đối soát biên lai / mở phiếu bảo hành để `/tai-khoan` tự tải lại đơn. */
  orderEventNonce: number;
  /** Tăng mỗi khi AI đồng bộ báo giá vào `shortlist` (hiện nút mở nhanh trên màn hẹp). */
  quoteSyncedNonce: number;
  /** Dải thông báo điều hướng gần nhất hiển thị gọn trong `ChatPanel`. */
  lastNotice: AutopilotNotice | null;
}

const SERVER_STATE: StoreAutopilotState = {
  enabled: true,
  focusedOrderCode: null,
  orderEventNonce: 0,
  quoteSyncedNonce: 0,
  lastNotice: null,
};

let state: StoreAutopilotState = SERVER_STATE;
let restored = false;
const listeners = new Set<() => void>();

function emit(next: StoreAutopilotState) {
  state = next;
  listeners.forEach((listener) => listener());
}

function readStoredEnabled(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) !== "0";
  } catch {
    return true;
  }
}

function writeStoredEnabled(enabled: boolean) {
  try {
    window.localStorage.setItem(STORAGE_KEY, enabled ? "1" : "0");
  } catch {
    // Trình duyệt chặn localStorage: vẫn giữ trong bộ nhớ phiên hiện tại.
  }
}

export function isWideDesktopViewport(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia(SIDE_BY_SIDE_MEDIA_QUERY).matches;
}

function subscribeWideViewport(onChange: () => void) {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {};
  }
  const mql = window.matchMedia(SIDE_BY_SIDE_MEDIA_QUERY);
  mql.addEventListener("change", onChange);
  return () => mql.removeEventListener("change", onChange);
}

/** `true` khi màn hình đủ rộng (`>= 1280px`) để mở song song `ChatPanel` và `ShortlistDrawer`. */
export function useWideDesktopViewport(): boolean {
  return useSyncExternalStore(
    subscribeWideViewport,
    isWideDesktopViewport,
    () => false
  );
}

export const storeAutopilot = {
  restore() {
    if (restored || typeof window === "undefined") {
      return;
    }
    restored = true;
    onIdentityChange((previousId, nextId) => {
      if (previousId !== null && previousId !== nextId) {
        emit({
          ...state,
          focusedOrderCode: null,
          lastNotice: null,
        });
      }
    });
    const saved = readStoredEnabled();
    if (saved !== state.enabled) {
      emit({ ...state, enabled: saved });
    }
  },

  isEnabled(): boolean {
    storeAutopilot.restore();
    return state.enabled;
  },

  setEnabled(enabled: boolean) {
    restored = true;
    writeStoredEnabled(enabled);
    emit({
      ...state,
      enabled,
      lastNotice: enabled ? state.lastNotice : null,
    });
  },

  toggle() {
    storeAutopilot.setEnabled(!storeAutopilot.isEnabled());
  },

  /** Báo cho `/tai-khoan` biết có thay đổi trên đơn hàng để tự làm mới & cuộn sáng. */
  notifyOrderActivity(orderCode?: string | null) {
    const cleanCode = orderCode?.trim().toUpperCase() || state.focusedOrderCode;
    emit({
      ...state,
      focusedOrderCode: cleanCode ?? null,
      orderEventNonce: state.orderEventNonce + 1,
    });
  },

  recordNavigation(nav: AutopilotNavigation, orderCode?: string | null) {
    const nextNonce = (state.lastNotice?.nonce ?? 0) + 1;
    const cleanOrder = orderCode?.trim().toUpperCase() || null;
    emit({
      ...state,
      focusedOrderCode: nav.stage === "account" ? (cleanOrder ?? state.focusedOrderCode) : state.focusedOrderCode,
      orderEventNonce: nav.stage === "account" ? state.orderEventNonce + 1 : state.orderEventNonce,
      quoteSyncedNonce: nav.revealShortlist ? state.quoteSyncedNonce + 1 : state.quoteSyncedNonce,
      lastNotice: {
        stage: nav.stage,
        text: nav.notice,
        targetHref: nav.targetHref,
        guestOrderCode: nav.guestOrderCode ?? null,
        revealShortlist: nav.revealShortlist,
        nonce: nextNonce,
      },
    });
  },

  dismissNotice() {
    if (!state.lastNotice) {
      return;
    }
    emit({ ...state, lastNotice: null });
  },

  clearFocusedOrder() {
    if (!state.focusedOrderCode) {
      return;
    }
    emit({ ...state, focusedOrderCode: null });
  },

  clearSession() {
    if (!state.lastNotice && !state.focusedOrderCode) {
      return;
    }
    emit({ ...state, focusedOrderCode: null, lastNotice: null });
  },

  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

export function useStoreAutopilot(): StoreAutopilotState {
  return useSyncExternalStore(
    storeAutopilot.subscribe,
    () => state,
    () => SERVER_STATE
  );
}
