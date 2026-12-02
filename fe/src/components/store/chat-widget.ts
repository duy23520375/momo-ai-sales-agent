"use client";

import { useSyncExternalStore } from "react";

import { shortlist } from "./shortlist";
import { isWideDesktopViewport } from "./store-autopilot";

export interface PendingWidgetSample {
  sampleRef: string;
  label: string;
  prompt: string;
}

export interface PendingWidgetFile {
  file: File;
  prompt: string;
  /** Gửi ngay sau khi tải ảnh xong (không chờ khách bấm gửi). */
  autoSend: boolean;
}

interface ChatWidgetState {
  open: boolean;
  /** Đã từng mở: giữ khung chat sống để không mất luồng đang trả lời khi thu nhỏ. */
  mounted: boolean;
  /** Tăng mỗi lần có câu hỏi hoặc ảnh mẫu mới gửi vào khung chat. */
  nonce: number;
}

let state: ChatWidgetState = { open: false, mounted: false, nonce: 0 };
let pending: string | null = null;
let pendingSample: PendingWidgetSample | null = null;
let pendingFile: PendingWidgetFile | null = null;
const listeners = new Set<() => void>();
const SERVER_STATE: ChatWidgetState = { open: false, mounted: false, nonce: 0 };

function emit(next: ChatWidgetState) {
  state = next;
  listeners.forEach((l) => l());
}

export const chatWidget = {
  open(prompt?: string) {
    const text = prompt?.trim().slice(0, 1000);
    if (text) {
      pending = text;
      pendingSample = null;
      pendingFile = null;
    }
    // Trên màn hẹp (< 1280px), đóng ngăn kéo báo giá để không chồng lên khung chat; màn lớn mở song song.
    if (!isWideDesktopViewport()) {
      shortlist.setOpen(false);
    }
    emit({ open: true, mounted: true, nonce: text ? state.nonce + 1 : state.nonce });
  },
  /** Mở khung chat nổi và gửi thẳng ảnh mẫu Vision + câu hỏi chỉ với 1 chạm. */
  openSample(sample: PendingWidgetSample) {
    pendingSample = {
      sampleRef: sample.sampleRef.trim(),
      label: sample.label.trim(),
      prompt: sample.prompt.trim().slice(0, 1000),
    };
    pending = null;
    pendingFile = null;
    if (!isWideDesktopViewport()) {
      shortlist.setOpen(false);
    }
    emit({ open: true, mounted: true, nonce: state.nonce + 1 });
  },
  /** Mở khung chat nổi kèm file ảnh thật khách vừa chọn từ máy. */
  openWithFile(file: File, prompt = "", options: { autoSend?: boolean } = {}) {
    pendingFile = { file, prompt: prompt.trim().slice(0, 1000), autoSend: Boolean(options.autoSend) };
    pending = null;
    pendingSample = null;
    if (!isWideDesktopViewport()) {
      shortlist.setOpen(false);
    }
    emit({ open: true, mounted: true, nonce: state.nonce + 1 });
  },
  close() {
    if (state.open) {
      emit({ ...state, open: false });
    }
  },
  /** Lấy (và xoá) câu hỏi đang chờ gửi. */
  takePending(): string | null {
    const text = pending;
    pending = null;
    return text;
  },
  /** Lấy (và xoá) ảnh mẫu Vision đang chờ gửi tự động. */
  takePendingSample(): PendingWidgetSample | null {
    const item = pendingSample;
    pendingSample = null;
    return item;
  },
  /** Lấy (và xoá) file ảnh thật khách vừa chọn từ ngoài trang chủ/kệ hàng. */
  takePendingFile(): PendingWidgetFile | null {
    const item = pendingFile;
    pendingFile = null;
    return item;
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

export function useChatWidget(): ChatWidgetState {
  return useSyncExternalStore(
    chatWidget.subscribe,
    () => state,
    () => SERVER_STATE
  );
}
