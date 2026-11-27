"use client";

import { useSyncExternalStore } from "react";

import { fetchCompatibility, formatFriendlyNetworkError } from "@/lib/sse";
import type { CompatItem } from "@/lib/types";

/**
 * Ống kính tương thích: khách chọn máy đang dùng, Backend (`compat_core`) trả nhãn cho từng SKU.
 * FE chỉ lưu lựa chọn và hiển thị — không tự suy luận tương thích.
 */
export const LENS_DEVICES = [
  { key: "macbook", short: "MacBook" },
  { key: "windows-usbc", short: "Windows USB-C" },
  { key: "windows-usba", short: "Windows chỉ USB-A" },
  { key: "ipad", short: "iPad" },
] as const;

const STORAGE_KEY = "techdesk.device-lens";
const OFF = "off";

export interface DeviceLensState {
  /** Máy đang soi; null = đang tắt. */
  deviceKey: string | null;
  deviceLabel: string;
  /** Máy được đoán từ hồ sơ khách đăng nhập (chưa tự chọn). */
  fromProfile: boolean;
  status: "idle" | "loading" | "ready" | "error";
  error: string | null;
  verdicts: Record<string, CompatItem>;
  hideIncompatible: boolean;
}

const SERVER_STATE: DeviceLensState = {
  deviceKey: null,
  deviceLabel: "",
  fromProfile: false,
  status: "idle",
  error: null,
  verdicts: {},
  hideIncompatible: false,
};

let state: DeviceLensState = SERVER_STATE;
let restored = false;
let requestId = 0;
const cache = new Map<string, { label: string; verdicts: Record<string, CompatItem> }>();
const listeners = new Set<() => void>();

function emit(next: DeviceLensState) {
  state = next;
  listeners.forEach((listener) => listener());
}

function readStored(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function store(value: string) {
  try {
    window.localStorage.setItem(STORAGE_KEY, value);
  } catch {
    // Chế độ riêng tư chặn localStorage: vẫn dùng được trong phiên hiện tại.
  }
}

async function load(params: { device?: string; deviceText?: string }, fromProfile: boolean) {
  const id = ++requestId;
  const cached = params.device ? cache.get(params.device) : undefined;
  if (cached && params.device) {
    emit({
      ...state,
      deviceKey: params.device,
      deviceLabel: cached.label,
      fromProfile,
      status: "ready",
      error: null,
      verdicts: cached.verdicts,
    });
    return;
  }
  emit({ ...state, deviceKey: params.device ?? state.deviceKey, fromProfile, status: "loading" });
  try {
    const data = await fetchCompatibility(params);
    if (id !== requestId) {
      return;
    }
    const verdicts = Object.fromEntries(data.items.map((item) => [item.sku, item]));
    cache.set(data.device.key, { label: data.device.label, verdicts });
    emit({
      ...state,
      deviceKey: data.device.key,
      deviceLabel: data.device.label,
      fromProfile,
      status: "ready",
      error: null,
      verdicts,
    });
  } catch (err) {
    if (id !== requestId) {
      return;
    }
    // Hồ sơ ghi máy lạ (Backend trả 422): im lặng tắt ống kính thay vì báo lỗi.
    if (fromProfile) {
      emit({ ...SERVER_STATE, hideIncompatible: state.hideIncompatible });
      return;
    }
    emit({ ...state, status: "error", error: formatFriendlyNetworkError(err) });
  }
}

export const deviceLens = {
  /** Khôi phục lựa chọn đã lưu (chỉ chạy 1 lần phía client). */
  restore() {
    if (restored || typeof window === "undefined") {
      return;
    }
    restored = true;
    const saved = readStored();
    if (saved && saved !== OFF && LENS_DEVICES.some((d) => d.key === saved)) {
      void load({ device: saved }, false);
    }
  },
  /** Khách đăng nhập có ghi máy trong hồ sơ và chưa từng tự chọn: soi theo máy đó. */
  applyProfileDevice(deviceText: string | null | undefined) {
    deviceLens.restore();
    const text = (deviceText ?? "").trim();
    if (!text || readStored() !== null || state.deviceKey || state.status === "loading") {
      return;
    }
    void load({ deviceText: text }, true);
  },
  select(key: string | null) {
    restored = true;
    if (!key) {
      requestId += 1;
      store(OFF);
      emit({ ...SERVER_STATE, hideIncompatible: state.hideIncompatible });
      return;
    }
    store(key);
    void load({ device: key }, false);
  },
  retry() {
    if (state.deviceKey) {
      void load({ device: state.deviceKey }, state.fromProfile);
    }
  },
  setHideIncompatible(hide: boolean) {
    emit({ ...state, hideIncompatible: hide });
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

export function useDeviceLens(): DeviceLensState {
  return useSyncExternalStore(
    deviceLens.subscribe,
    () => state,
    () => SERVER_STATE
  );
}
