"use client";

import { useSyncExternalStore } from "react";

import { ApiRequestError, apiFetch, formatFriendlyNetworkError, readErrorDetail } from "./sse";
import type {
  AdminApprovalItem,
  AdminAssistantResponse,
  AdminInventoryListResponse,
  AdminOrderItem,
  AdminOverview,
  AdminTraceSession,
  AdminWarrantyTicket,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  DiscountPreviewResponse,
  OwnerAuthConfig,
  OwnerAuthResponse,
  OwnerProfile,
} from "./types";

const OWNER_TOKEN_KEY = "techdesk_owner_token";
const OWNER_PROFILE_KEY = "techdesk_owner_profile";

export type OwnerAuthState =
  | { status: "loading"; owner: null }
  | { status: "guest"; owner: null }
  | { status: "authed"; owner: OwnerProfile };

const SERVER_STATE: OwnerAuthState = { status: "loading", owner: null };
const GUEST_STATE: OwnerAuthState = { status: "guest", owner: null };

let state: OwnerAuthState = SERVER_STATE;
let initialized = false;
const listeners = new Set<() => void>();

function readToken(): string {
  if (typeof window === "undefined") {
    return "";
  }
  try {
    return window.localStorage.getItem(OWNER_TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

function readCachedOwner(): OwnerProfile | null {
  try {
    const raw = window.localStorage.getItem(OWNER_PROFILE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as OwnerProfile).username === "string" &&
      typeof (parsed as OwnerProfile).name === "string"
    ) {
      return parsed as OwnerProfile;
    }
  } catch {
    // Bỏ qua cache lỗi
  }
  return null;
}

function persist(token: string, owner: OwnerProfile | null) {
  try {
    if (token) {
      window.localStorage.setItem(OWNER_TOKEN_KEY, token);
    } else {
      window.localStorage.removeItem(OWNER_TOKEN_KEY);
    }
    if (owner) {
      window.localStorage.setItem(OWNER_PROFILE_KEY, JSON.stringify(owner));
    } else {
      window.localStorage.removeItem(OWNER_PROFILE_KEY);
    }
  } catch {
    // Trình duyệt chặn localStorage
  }
}

function emit(next: OwnerAuthState) {
  state = next;
  listeners.forEach((listener) => listener());
}

function setSignedIn(token: string, owner: OwnerProfile) {
  persist(token, owner);
  emit({ status: "authed", owner });
}

function setSignedOut() {
  persist("", null);
  emit(GUEST_STATE);
}

async function adminRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) {
    headers.set("Content-Type", "application/json");
  }
  const token = readToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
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
        ? "Máy chủ đang bận, vui lòng thử lại sau giây lát."
        : "Không thể xử lý yêu cầu quản trị."
    );
    if (response.status === 401 && token && !path.startsWith("/api/admin/auth/")) {
      setSignedOut();
    }
    throw new ApiRequestError(detail, response.status);
  }
  return (await response.json()) as T;
}

async function refreshOwnerProfile() {
  if (!readToken()) {
    return;
  }
  try {
    const owner = await adminRequest<OwnerProfile>("/api/admin/me");
    setSignedIn(readToken(), owner);
  } catch {
    // 401 đã tự đăng xuất trong adminRequest
  }
}

function init() {
  if (initialized || typeof window === "undefined") {
    return;
  }
  initialized = true;
  const token = readToken();
  const cached = readCachedOwner();
  state = token && cached ? { status: "authed", owner: cached } : GUEST_STATE;
  if (token) {
    void refreshOwnerProfile();
  }
  window.addEventListener("storage", (event) => {
    if (event.key !== OWNER_TOKEN_KEY && event.key !== OWNER_PROFILE_KEY) {
      return;
    }
    const nextToken = readToken();
    const nextOwner = readCachedOwner();
    emit(nextToken && nextOwner ? { status: "authed", owner: nextOwner } : GUEST_STATE);
  });
}

function subscribe(listener: () => void) {
  init();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): OwnerAuthState {
  init();
  return state;
}

export function useOwnerAuth(): OwnerAuthState {
  return useSyncExternalStore(subscribe, getSnapshot, () => SERVER_STATE);
}

export const ownerAdmin = {
  async fetchAuthConfig(signal?: AbortSignal): Promise<OwnerAuthConfig> {
    return adminRequest<OwnerAuthConfig>("/api/admin/auth/config", { signal });
  },

  async login(username: string, password: string): Promise<OwnerProfile> {
    const data = await adminRequest<OwnerAuthResponse>("/api/admin/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    setSignedIn(data.token, data.owner);
    return data.owner;
  },

  async demoLogin(): Promise<OwnerProfile> {
    const data = await adminRequest<OwnerAuthResponse>("/api/admin/auth/demo", {
      method: "POST",
    });
    setSignedIn(data.token, data.owner);
    return data.owner;
  },

  logout() {
    setSignedOut();
  },

  fetchOverview(signal?: AbortSignal): Promise<AdminOverview> {
    return adminRequest<AdminOverview>("/api/admin/overview", { signal });
  },

  fetchApprovals(
    params: { status?: string; approvalKind?: string; limit?: number } = {},
    signal?: AbortSignal
  ): Promise<{ items: AdminApprovalItem[]; total: number }> {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.approvalKind) qs.set("approval_kind", params.approvalKind);
    if (params.limit) qs.set("limit", String(params.limit));
    const qStr = qs.toString();
    return adminRequest<{ items: AdminApprovalItem[]; total: number }>(
      `/api/admin/approvals${qStr ? `?${qStr}` : ""}`,
      { signal }
    );
  },

  previewDiscount(code: string, pct: number, signal?: AbortSignal): Promise<DiscountPreviewResponse> {
    return adminRequest<DiscountPreviewResponse>(
      `/api/admin/approvals/${encodeURIComponent(code)}/preview-discount?pct=${encodeURIComponent(String(pct))}`,
      { signal }
    );
  },

  decideApproval(
    code: string,
    decision: "approved" | "rejected",
    body: ApprovalDecisionRequest
  ): Promise<ApprovalDecisionResponse> {
    const action = decision === "approved" ? "approve" : "reject";
    return adminRequest<ApprovalDecisionResponse>(
      `/api/admin/approvals/${encodeURIComponent(code)}/${action}`,
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    );
  },

  fetchOrders(
    params: { paymentStatus?: string; q?: string; limit?: number } = {},
    signal?: AbortSignal
  ): Promise<{ items: AdminOrderItem[]; total: number }> {
    const qs = new URLSearchParams();
    if (params.paymentStatus) qs.set("payment_status", params.paymentStatus);
    if (params.q?.trim()) qs.set("q", params.q.trim());
    if (params.limit) qs.set("limit", String(params.limit));
    const qStr = qs.toString();
    return adminRequest<{ items: AdminOrderItem[]; total: number }>(
      `/api/admin/orders${qStr ? `?${qStr}` : ""}`,
      { signal }
    );
  },

  fetchInventory(
    params: { stockFilter?: "all" | "alert" | "out_of_stock" | "low_stock"; q?: string } = {},
    signal?: AbortSignal
  ): Promise<AdminInventoryListResponse> {
    const qs = new URLSearchParams();
    if (params.stockFilter) qs.set("stock_filter", params.stockFilter);
    if (params.q?.trim()) qs.set("q", params.q.trim());
    const qStr = qs.toString();
    return adminRequest<AdminInventoryListResponse>(
      `/api/admin/inventory${qStr ? `?${qStr}` : ""}`,
      { signal }
    );
  },

  fetchWarrantyTickets(
    status?: string,
    signal?: AbortSignal
  ): Promise<{ items: AdminWarrantyTicket[]; total: number }> {
    const qs = new URLSearchParams();
    if (status) qs.set("status", status);
    const qStr = qs.toString();
    return adminRequest<{ items: AdminWarrantyTicket[]; total: number }>(
      `/api/admin/tickets${qStr ? `?${qStr}` : ""}`,
      { signal }
    );
  },

  updateWarrantyTicket(
    code: string,
    status: "open" | "in_progress" | "resolved" | "closed",
    ownerNote?: string
  ): Promise<AdminWarrantyTicket> {
    return adminRequest<AdminWarrantyTicket>(
      `/api/admin/tickets/${encodeURIComponent(code)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ status, owner_note: ownerNote?.trim() || null }),
      }
    );
  },

  fetchTraces(
    params: { onlyFlagged?: boolean; limit?: number } = {},
    signal?: AbortSignal
  ): Promise<{ items: AdminTraceSession[]; total: number }> {
    const qs = new URLSearchParams();
    if (params.onlyFlagged) qs.set("only_flagged", "true");
    if (params.limit) qs.set("limit", String(params.limit));
    const qStr = qs.toString();
    return adminRequest<{ items: AdminTraceSession[]; total: number }>(
      `/api/admin/traces${qStr ? `?${qStr}` : ""}`,
      { signal }
    );
  },

  askAssistant(question: string, signal?: AbortSignal): Promise<AdminAssistantResponse> {
    return adminRequest<AdminAssistantResponse>("/api/admin/assistant", {
      method: "POST",
      body: JSON.stringify({ question }),
      signal,
    });
  },
};
