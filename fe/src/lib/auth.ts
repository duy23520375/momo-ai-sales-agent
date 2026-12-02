"use client";

import { useSyncExternalStore } from "react";

import { AUTH_TOKEN_KEY, readAuthToken, writeAuthToken } from "./auth-token";
import { ApiRequestError, apiFetch, formatFriendlyNetworkError, readErrorDetail } from "./sse";
import type { AuthResponse, Customer, CustomerChatSession, CustomerOrder, ProfileUpdatePayload, RegisterPayload } from "./types";

/**
 * Trạng thái đăng nhập dùng chung (header, trang tài khoản, khung chat).
 * Token Bearer lưu localStorage; hồ sơ lưu kèm để header hiện tên ngay, rồi làm mới qua /me.
 */
export type AuthState =
  | { status: "loading"; customer: null }
  | { status: "guest"; customer: null }
  | { status: "authed"; customer: Customer };

const CUSTOMER_KEY = "techdesk_auth_customer";
const SERVER_STATE: AuthState = { status: "loading", customer: null };
const GUEST_STATE: AuthState = { status: "guest", customer: null };

let state: AuthState = SERVER_STATE;
let initialized = false;
const listeners = new Set<() => void>();
type IdentityListener = (previousId: number | null, nextId: number | null) => void;
const identityListeners = new Set<IdentityListener>();

function customerIdOf(value: AuthState): number | null {
  return value.status === "authed" ? value.customer.id : null;
}

/** Khóa localStorage của session_id chat (dùng chung với use-chat-session). */
export const CHAT_SESSION_KEY = "techdesk_session_id";

function emit(next: AuthState) {
  const previousId = customerIdOf(state);
  state = next;
  const nextId = customerIdOf(next);
  if (previousId !== null && previousId !== nextId) {
    // Đăng xuất/đổi tài khoản: cấp session_id chat mới NGAY TẠI ĐÂY, không phụ thuộc khung chat
    // có đang mount hay không — để người dùng sau không mở lại được hội thoại (SĐT, địa chỉ)
    // của người trước.
    try {
      window.localStorage.setItem(CHAT_SESSION_KEY, crypto.randomUUID());
    } catch {
      // Trình duyệt chặn localStorage: khung chat đang mount vẫn tự reset qua identityListeners.
    }
  }
  listeners.forEach((listener) => listener());
  if (previousId !== nextId) {
    identityListeners.forEach((listener) => listener(previousId, nextId));
  }
}

/** Báo khi người dùng đăng nhập/đăng xuất/đổi tài khoản (dùng để tách phiên chat). */
export function onIdentityChange(listener: IdentityListener): () => void {
  init();
  identityListeners.add(listener);
  return () => {
    identityListeners.delete(listener);
  };
}

function readCachedCustomer(): Customer | null {
  try {
    const raw = window.localStorage.getItem(CUSTOMER_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as Customer).id === "number" &&
      typeof (parsed as Customer).name === "string" &&
      typeof (parsed as Customer).phone === "string"
    ) {
      return parsed as Customer;
    }
  } catch {
    // Bỏ qua dữ liệu hỏng
  }
  return null;
}

function persist(token: string, customer: Customer | null) {
  writeAuthToken(token);
  try {
    if (customer) {
      window.localStorage.setItem(CUSTOMER_KEY, JSON.stringify(customer));
    } else {
      window.localStorage.removeItem(CUSTOMER_KEY);
    }
  } catch {
    // Trình duyệt chặn localStorage
  }
}

function setSignedIn(token: string, customer: Customer) {
  persist(token, customer);
  emit({ status: "authed", customer });
}

function setSignedOut() {
  persist("", null);
  emit(GUEST_STATE);
}

async function authRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  const token = readAuthToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try {
    response = await apiFetch(path, { ...init, headers });
  } catch (err) {
    throw new Error(formatFriendlyNetworkError(err));
  }
  if (!response.ok) {
    const detail = await readErrorDetail(
      response,
      response.status >= 500
        ? "Máy chủ đang bận, anh/chị thử lại sau giây lát nhé."
        : "Yêu cầu chưa hợp lệ, anh/chị kiểm tra lại thông tin giúp em."
    );
    if (response.status === 401 && token && path.startsWith("/api/auth/me")) {
      // Token hết hạn/không còn hợp lệ: đăng xuất để giao diện không giữ hồ sơ cũ.
      setSignedOut();
    }
    throw new ApiRequestError(detail, response.status);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function refreshProfile() {
  if (!readAuthToken()) {
    return;
  }
  try {
    const customer = await authRequest<Customer>("/api/auth/me");
    setSignedIn(readAuthToken(), customer);
  } catch {
    // Lỗi mạng: giữ hồ sơ đã lưu; 401 đã được xử lý trong authRequest.
  }
}

function init() {
  if (initialized || typeof window === "undefined") {
    return;
  }
  initialized = true;
  const token = readAuthToken();
  const cached = readCachedCustomer();
  state = token && cached ? { status: "authed", customer: cached } : GUEST_STATE;
  if (token) {
    void refreshProfile();
  }
  // Đồng bộ đăng nhập/đăng xuất giữa các tab.
  window.addEventListener("storage", (event) => {
    if (event.key !== AUTH_TOKEN_KEY && event.key !== CUSTOMER_KEY) {
      return;
    }
    const nextToken = readAuthToken();
    const nextCustomer = readCachedCustomer();
    emit(nextToken && nextCustomer ? { status: "authed", customer: nextCustomer } : GUEST_STATE);
  });
}

function subscribe(listener: () => void) {
  init();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): AuthState {
  init();
  return state;
}

export function useAuth(): AuthState {
  return useSyncExternalStore(subscribe, getSnapshot, () => SERVER_STATE);
}

export const auth = {
  async login(phone: string, password: string): Promise<Customer> {
    const data = await authRequest<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ phone, password }),
    });
    setSignedIn(data.token, data.customer);
    return data.customer;
  },

  async register(payload: RegisterPayload): Promise<Customer> {
    const data = await authRequest<AuthResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    setSignedIn(data.token, data.customer);
    return data.customer;
  },

  logout() {
    setSignedOut();
  },

  async updateProfile(payload: ProfileUpdatePayload): Promise<Customer> {
    const customer = await authRequest<Customer>("/api/auth/me", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    setSignedIn(readAuthToken(), customer);
    return customer;
  },

  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    // Đổi mật khẩu thu hồi mọi token cũ; Backend trả token mới cho phiên hiện tại.
    const data = await authRequest<AuthResponse>("/api/auth/me/password", {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    setSignedIn(data.token, data.customer);
  },

  async listOrders(signal?: AbortSignal): Promise<CustomerOrder[]> {
    const data = await authRequest<{ items: CustomerOrder[] }>("/api/auth/me/orders", { signal });
    return data.items;
  },

  async listChatSessions(signal?: AbortSignal): Promise<CustomerChatSession[]> {
    const data = await authRequest<{ items: CustomerChatSession[] }>("/api/auth/me/sessions", { signal });
    return data.items;
  },
};

/** Chữ cái đầu của tên (2 ký tự) cho avatar. */
export function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) {
    return "?";
  }
  const first = parts.length > 1 ? parts[parts.length - 2][0] : "";
  return `${first}${parts[parts.length - 1][0]}`.toUpperCase();
}

/** Chỉ cho phép quay về đường dẫn nội bộ sau khi đăng nhập (chống open redirect). */
export function safeNextPath(raw: string | null | undefined): string {
  if (!raw || typeof raw !== "string") {
    return "/tai-khoan";
  }
  const trimmed = raw.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    /[\u0000-\u001f\u007f\\]/.test(trimmed)
  ) {
    return "/tai-khoan";
  }
  try {
    const parsed = new URL(trimmed, "https://techdesk.internal");
    if (parsed.origin !== "https://techdesk.internal" || parsed.pathname.startsWith("//")) {
      return "/tai-khoan";
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return "/tai-khoan";
  }
}
