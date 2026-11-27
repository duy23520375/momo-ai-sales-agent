"use client";

import { useSyncExternalStore } from "react";

import { shortlist } from "./shortlist";

interface ChatWidgetState {
  open: boolean;
  /** Đã từng mở: giữ khung chat sống để không mất luồng đang trả lời khi thu nhỏ. */
  mounted: boolean;
  /** Tăng mỗi lần có câu hỏi mới gửi vào khung chat. */
  nonce: number;
}

let state: ChatWidgetState = { open: false, mounted: false, nonce: 0 };
let pending: string | null = null;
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
    }
    // Khung chat và ngăn kéo báo giá cùng nằm bên phải: chỉ để một lớp mở.
    shortlist.setOpen(false);
    emit({ open: true, mounted: true, nonce: text ? state.nonce + 1 : state.nonce });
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
