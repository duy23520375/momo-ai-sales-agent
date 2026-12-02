"use client";

import { useSyncExternalStore } from "react";

import { onIdentityChange } from "@/lib/auth";
import { fetchCompatibility, formatFriendlyNetworkError } from "@/lib/sse";
import { resolveChatDeviceKey, type MatchedChatDevice } from "@/lib/store-autopilot-core";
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

export type DeviceLensSource = "manual" | "profile" | "chat" | null;

export interface DeviceLensState {
  /** Máy đang soi; null = đang tắt. */
  deviceKey: string | null;
  deviceLabel: string;
  /** Máy được đoán từ hồ sơ khách đăng nhập (chưa tự chọn). */
  fromProfile: boolean;
  /** Nguồn kích hoạt ống kính hiện tại. */
  source: DeviceLensSource;
  status: "idle" | "loading" | "ready" | "error";
  error: string | null;
  verdicts: Record<string, CompatItem>;
  hideIncompatible: boolean;
}

const SERVER_STATE: DeviceLensState = {
  deviceKey: null,
  deviceLabel: "",
  fromProfile: false,
  source: null,
  status: "idle",
  error: null,
  verdicts: {},
  hideIncompatible: false,
};

let state: DeviceLensState = SERVER_STATE;
let restored = false;
/** Chuỗi máy của hồ sơ đã đồng bộ gần nhất ("" = không có hồ sơ). */
let profileText = "";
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

async function load(
  params: { device?: string; deviceText?: string },
  source: Exclude<DeviceLensSource, null>
) {
  const fromProfile = source === "profile";
  const id = ++requestId;
  const cached = params.device ? cache.get(params.device) : undefined;
  if (cached && params.device) {
    emit({
      ...state,
      deviceKey: params.device,
      deviceLabel: cached.label,
      fromProfile,
      source,
      status: "ready",
      error: null,
      verdicts: cached.verdicts,
    });
    return;
  }
  emit({
    ...state,
    deviceKey: params.device ?? state.deviceKey,
    fromProfile,
    source,
    status: "loading",
  });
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
      source,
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
    // Đăng xuất hoặc đổi tài khoản ở bất kỳ trang nào: xóa ngay trạng thái soi theo hồ sơ / phiên chat người trước.
    onIdentityChange((previousId, nextId) => {
      if (previousId !== null && previousId !== nextId) {
        profileText = "";
        if (state.fromProfile || state.source === "chat") {
          requestId += 1;
          emit(SERVER_STATE);
        }
      }
    });
    const saved = readStored();
    if (saved && saved !== OFF && LENS_DEVICES.some((d) => d.key === saved)) {
      void load({ device: saved }, "manual");
    }
  },
  /**
   * Đồng bộ theo máy trong hồ sơ của người ĐANG đăng nhập (null khi khách vãng lai/đăng xuất).
   * - Khách đã tự chọn máy trên thiết bị này: giữ lựa chọn đó, bỏ qua hồ sơ.
   * - Hồ sơ đổi máy hoặc đổi tài khoản: soi lại theo máy mới.
   * - Đăng xuất / hồ sơ bỏ trống máy: xóa trạng thái đang soi theo hồ sơ người trước.
   */
  syncProfileDevice(deviceText: string | null | undefined) {
    deviceLens.restore();
    const text = (deviceText ?? "").trim();
    if (text === profileText) {
      return;
    }
    profileText = text;
    if (readStored() !== null || state.source === "chat") {
      return;
    }
    if (!text) {
      if (state.fromProfile) {
        requestId += 1;
        emit({ ...SERVER_STATE, hideIncompatible: state.hideIncompatible });
      }
      return;
    }
    void load({ deviceText: text }, "profile");
  },
  /**
   * Tự động nhận diện thiết bị khách vừa nhắc tới trong câu chat (Đột phá 2).
   * Chuẩn hóa sẵn về khóa `device` chuẩn và ưu tiên lấy từ cache để tránh 422 / dư thừa request.
   */
  async syncChatDevice(rawText: string): Promise<MatchedChatDevice | null> {
    deviceLens.restore();
    const key = resolveChatDeviceKey(rawText);
    if (!key) {
      return null;
    }
    const id = ++requestId;
    const cached = cache.get(key);
    if (cached) {
      emit({
        ...state,
        deviceKey: key,
        deviceLabel: cached.label,
        fromProfile: false,
        source: "chat",
        status: "ready",
        error: null,
        verdicts: cached.verdicts,
      });
      return { key, label: cached.label };
    }
    try {
      const data = await fetchCompatibility({ device: key });
      const verdicts = Object.fromEntries(data.items.map((item) => [item.sku, item]));
      cache.set(data.device.key, { label: data.device.label, verdicts });
      if (id === requestId) {
        emit({
          ...state,
          deviceKey: data.device.key,
          deviceLabel: data.device.label,
          fromProfile: false,
          source: "chat",
          status: "ready",
          error: null,
          verdicts,
        });
      }
      return { key: data.device.key, label: data.device.label };
    } catch {
      return null;
    }
  },
  /** Xóa ống kính tạm từ câu chat khi mở cuộc trò chuyện mới (trả lại máy hồ sơ nếu có). */
  clearChatDevice() {
    if (state.source !== "chat") {
      return;
    }
    requestId += 1;
    const saved = readStored();
    if (saved && saved !== OFF && LENS_DEVICES.some((d) => d.key === saved)) {
      void load({ device: saved }, "manual");
      return;
    }
    if (saved === null && profileText) {
      void load({ deviceText: profileText }, "profile");
      return;
    }
    emit({ ...SERVER_STATE, hideIncompatible: state.hideIncompatible });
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
    void load({ device: key }, "manual");
  },
  retry() {
    if (state.deviceKey) {
      void load({ device: state.deviceKey }, state.source ?? "manual");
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
