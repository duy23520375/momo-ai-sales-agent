import type {
  ApiErrorResponse,
  ChatSessionHistoryResponse,
  CompatibilityResponse,
  ProductCompatibilityResponse,
  ProductsListResponse,
  OrderPaymentStatusResponse,
  SimulatePaymentResponse,
  SseEvent,
  UploadImageResponse,
} from "./types";
import { readAuthToken } from "./auth-token";

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const ALLOWED_IMAGE_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

const DEFAULT_STREAM_IDLE_TIMEOUT_MS = 40_000;
const DEFAULT_STREAM_EVENT_TIMEOUT_MS = 120_000;
const DEFAULT_FETCH_TIMEOUT_MS = 15_000;

function getApiBaseUrl(): string {
  return (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:4000").replace(/\/$/, "");
}

// ngrok free tunnels answer browser requests with an HTML warning page unless this header is
// present. Only send it to ngrok hosts: on localhost/production the extra custom header would
// force a CORS preflight on every polling GET.
export function apiFetch(path: string, init: RequestInit): Promise<Response> {
  const base = getApiBaseUrl();
  if (!/^https:\/\/[^/]*\.ngrok(?:-free)?\.(?:app|dev|io)(?:[:/]|$)/.test(base)) {
    return fetch(`${base}${path}`, init);
  }
  const headers = new Headers(init.headers);
  headers.set("ngrok-skip-browser-warning", "1");
  return fetch(`${base}${path}`, { ...init, headers });
}

const DEFAULT_UPLOAD_TIMEOUT_MS = 30_000;

export function resolveApiAssetUrl(urlOrPath: string): string {
  const trimmed = urlOrPath.trim();
  if (!trimmed) {
    return "";
  }
  if (trimmed.startsWith("blob:")) {
    return trimmed;
  }
  const base = getApiBaseUrl();
  if (trimmed.startsWith("/api/uploads/")) {
    return `${base}${trimmed}`;
  }
  if (trimmed.startsWith(`${base}/api/uploads/`)) {
    return trimmed;
  }
  return "";
}

export async function readErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data = (await response.json()) as ApiErrorResponse;
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    // Ignore non-JSON error bodies
  }
  return fallback;
}

export class ApiRequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

function createLinkedAbortController(
  externalSignal?: AbortSignal,
  timeoutMs?: number
): {
  controller: AbortController;
  didTimeout: () => boolean;
  resetTimeout: () => void;
  cleanup: () => void;
} {
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  let timerId: ReturnType<typeof setTimeout> | null = null;
  const resetTimeout = () => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
    if (typeof timeoutMs === "number" && timeoutMs > 0 && !controller.signal.aborted) {
      timerId = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
    }
  };
  resetTimeout();

  return {
    controller,
    didTimeout: () => timedOut,
    resetTimeout,
    cleanup: () => {
      if (timerId !== null) {
        clearTimeout(timerId);
        timerId = null;
      }
      if (externalSignal) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
    },
  };
}

export function formatFriendlyNetworkError(err: unknown): string {
  if (err instanceof Error) {
    const msg = err.message.trim();
    if (
      err.name === "TypeError" ||
      /failed to fetch|networkerror|load failed|fetch failed/i.test(msg)
    ) {
      return "Không thể kết nối tới máy chủ TechDesk. Vui lòng kiểm tra kết nối mạng và thử lại.";
    }
    if (msg) {
      return msg;
    }
  }
  return "Đã có lỗi kết nối xảy ra. Vui lòng bấm Thử lại sau giây lát.";
}

export async function uploadChatImage(
  file: File,
  signal?: AbortSignal,
  {
    sessionId,
    demoAccessCode,
    timeoutMs = DEFAULT_UPLOAD_TIMEOUT_MS,
  }: { sessionId?: string; demoAccessCode?: string; timeoutMs?: number } = {}
): Promise<UploadImageResponse> {
  if (!ALLOWED_IMAGE_MIME_TYPES.has(file.type)) {
    throw new Error("Chỉ hỗ trợ ảnh định dạng PNG, JPEG hoặc WebP.");
  }
  if (file.size === 0) {
    throw new Error("File ảnh trống, vui lòng chọn ảnh hợp lệ.");
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    throw new Error("Ảnh vượt quá giới hạn 5MB. Vui lòng chọn ảnh nhỏ hơn.");
  }

  const formData = new FormData();
  formData.append("file", file);
  const headers = new Headers();
  if (sessionId) headers.set("X-Chat-Session-Id", sessionId);
  if (demoAccessCode) headers.set("X-Demo-Access-Code", demoAccessCode);

  const { controller, didTimeout, cleanup } = createLinkedAbortController(signal, timeoutMs);
  try {
    const response = await apiFetch(`/api/uploads`, {
      method: "POST",
      headers,
      body: formData,
      signal: controller.signal,
    });
    if (!response.ok) {
      const message = await readErrorDetail(
        response,
        `HTTP ${response.status}: Không tải được ảnh lên máy chủ.`
      );
      throw new ApiRequestError(message, response.status);
    }
    return (await response.json()) as UploadImageResponse;
  } catch (err) {
    if (err instanceof ApiRequestError) {
      throw err;
    }
    if (didTimeout()) {
      throw new Error("Tải ảnh lên quá thời gian chờ. Vui lòng thử lại.");
    }
    if (err instanceof Error && err.name === "AbortError") {
      throw err;
    }
    throw new Error(formatFriendlyNetworkError(err));
  } finally {
    cleanup();
  }
}

export async function fetchProducts(
  params: { q?: string; limit?: number } = {},
  signal?: AbortSignal,
  timeoutMs = DEFAULT_FETCH_TIMEOUT_MS
): Promise<ProductsListResponse> {
  const { controller, didTimeout, cleanup } = createLinkedAbortController(signal, timeoutMs);
  const query = new URLSearchParams({ limit: String(params.limit ?? 50) });
  if (params.q?.trim()) {
    query.set("q", params.q.trim());
  }
  try {
    const response = await apiFetch(`/api/products?${query.toString()}`, {
      method: "GET",
      signal: controller.signal,
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: Không tải được danh sách sản phẩm.`);
    }
    return (await response.json()) as ProductsListResponse;
  } catch (err) {
    if (didTimeout()) {
      throw new Error("Máy chủ phản hồi chậm, chưa tải được sản phẩm. Vui lòng thử lại.");
    }
    throw err;
  } finally {
    cleanup();
  }
}

export async function fetchCompatibility(
  params: { device?: string; deviceText?: string },
  signal?: AbortSignal,
  timeoutMs = DEFAULT_FETCH_TIMEOUT_MS
): Promise<CompatibilityResponse> {
  const { controller, didTimeout, cleanup } = createLinkedAbortController(signal, timeoutMs);
  const query = new URLSearchParams();
  if (params.device?.trim()) {
    query.set("device", params.device.trim());
  }
  if (params.deviceText?.trim()) {
    query.set("device_text", params.deviceText.trim().slice(0, 255));
  }
  try {
    const response = await apiFetch(`/api/products/compatibility?${query.toString()}`, {
      method: "GET",
      signal: controller.signal,
    });
    if (!response.ok) {
      throw new ApiRequestError(
        await readErrorDetail(response, "Chưa kiểm tra được độ tương thích."),
        response.status
      );
    }
    return (await response.json()) as CompatibilityResponse;
  } catch (err) {
    if (didTimeout()) {
      throw new Error("Máy chủ phản hồi chậm, chưa kiểm tra được độ tương thích.");
    }
    throw err;
  } finally {
    cleanup();
  }
}

/** Nhãn tương thích của một SKU với từng loại máy + phụ kiện đi kèm (trang chi tiết sản phẩm, `GET /api/products/compatibility/{sku}`). */
export async function fetchProductCompatibility(
  sku: string,
  signal?: AbortSignal,
  timeoutMs = DEFAULT_FETCH_TIMEOUT_MS
): Promise<ProductCompatibilityResponse> {
  const { controller, didTimeout, cleanup } = createLinkedAbortController(signal, timeoutMs);
  try {
    const response = await apiFetch(`/api/products/compatibility/${encodeURIComponent(sku)}`, {
      method: "GET",
      signal: controller.signal,
    });
    if (!response.ok) {
      throw new ApiRequestError(
        await readErrorDetail(response, "Chưa kiểm tra được độ tương thích."),
        response.status
      );
    }
    return (await response.json()) as ProductCompatibilityResponse;
  } catch (err) {
    if (didTimeout()) {
      throw new Error("Máy chủ phản hồi chậm, chưa kiểm tra được độ tương thích.");
    }
    throw err;
  } finally {
    cleanup();
  }
}

export async function fetchChatSession(
  sessionId: string,
  signal?: AbortSignal,
  timeoutMs = DEFAULT_FETCH_TIMEOUT_MS,
  { skipAuth = false }: { skipAuth?: boolean } = {}
): Promise<ChatSessionHistoryResponse> {
  const { controller, didTimeout, cleanup } = createLinkedAbortController(signal, timeoutMs);
  const headers = new Headers();
  const authToken = skipAuth ? "" : readAuthToken();
  if (authToken) {
    headers.set("Authorization", `Bearer ${authToken}`);
  }
  try {
    const response = await apiFetch(
      `/api/chat/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: "GET",
        headers,
        signal: controller.signal,
      }
    );
    if (!response.ok) {
      const detail = await readErrorDetail(
        response,
        `HTTP ${response.status}: Không tải được lịch sử phiên chat.`
      );
      throw new ApiRequestError(detail, response.status);
    }
    return (await response.json()) as ChatSessionHistoryResponse;
  } catch (err) {
    if (err instanceof ApiRequestError) {
      throw err;
    }
    if (didTimeout()) {
      throw new Error("Tải lịch sử phiên chat quá thời gian chờ.");
    }
    throw err;
  } finally {
    cleanup();
  }
}

export async function fetchOrderPaymentStatus(
  orderCode: string,
  sessionId: string,
  signal?: AbortSignal,
  timeoutMs = 10_000
): Promise<OrderPaymentStatusResponse> {
  const { controller, cleanup } = createLinkedAbortController(signal, timeoutMs);
  try {
    const query = `session_id=${encodeURIComponent(sessionId)}`;
    const response = await apiFetch(
      `/api/orders/${encodeURIComponent(orderCode)}/payment-status?${query}`,
      {
        method: "GET",
        signal: controller.signal,
      }
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    return (await response.json()) as OrderPaymentStatusResponse;
  } finally {
    cleanup();
  }
}

export async function simulateOrderPayment(
  orderCode: string,
  sessionId: string,
  signal?: AbortSignal,
  timeoutMs = DEFAULT_FETCH_TIMEOUT_MS
): Promise<SimulatePaymentResponse> {
  const { controller, didTimeout, cleanup } = createLinkedAbortController(signal, timeoutMs);
  try {
    const response = await apiFetch(
      `/api/orders/${encodeURIComponent(orderCode)}/simulate-payment`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
        signal: controller.signal,
      }
    );
    if (!response.ok) {
      const detail = await readErrorDetail(
        response,
        `HTTP ${response.status}: Không giả lập được giao dịch.`
      );
      throw new Error(detail);
    }
    return (await response.json()) as SimulatePaymentResponse;
  } catch (err) {
    if (didTimeout()) {
      throw new Error("Giả lập thanh toán quá thời gian chờ.");
    }
    if (err instanceof Error && err.name === "AbortError") {
      throw err;
    }
    throw new Error(formatFriendlyNetworkError(err));
  } finally {
    cleanup();
  }
}

interface StreamChatParams {
  sessionId: string;
  message: string;
  imageRef?: string | null;
  demoAccessCode?: string;
  skipAuth?: boolean;
  onEvent: (evt: SseEvent) => void;
  signal?: AbortSignal;
  timeoutMs?: number;
}

function parseSseBlock(rawBlock: string): SseEvent | null {
  const lines = rawBlock.split("\n");
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }

  const rawData = dataLines.join("\n");
  try {
    const parsed = JSON.parse(rawData);
    return { event: eventName, data: parsed } as SseEvent;
  } catch {
    return null;
  }
}

export async function streamChat({
  sessionId,
  message,
  imageRef,
  demoAccessCode,
  skipAuth = false,
  onEvent,
  signal,
  timeoutMs = DEFAULT_STREAM_EVENT_TIMEOUT_MS,
}: StreamChatParams): Promise<void> {
  const payload = imageRef
    ? { session_id: sessionId, message, image_ref: imageRef }
    : { session_id: sessionId, message };
  const headers = new Headers({ "Content-Type": "application/json" });
  if (demoAccessCode) headers.set("X-Demo-Access-Code", demoAccessCode);
  // Khách đã đăng nhập: trợ lý AI nhận hồ sơ (tên, SĐT, địa chỉ) mà không cần hỏi lại.
  const authToken = skipAuth ? "" : readAuthToken();
  if (authToken) headers.set("Authorization", `Bearer ${authToken}`);

  const idleWindowMs = Math.min(timeoutMs, DEFAULT_STREAM_IDLE_TIMEOUT_MS);
  const {
    controller: eventController,
    didTimeout: didEventTimeout,
    resetTimeout: resetEventTimeout,
    cleanup: cleanupEventTimer,
  } = createLinkedAbortController(signal, timeoutMs);
  const {
    controller,
    didTimeout: didSocketIdleTimeout,
    resetTimeout: resetSocketIdleTimeout,
    cleanup: cleanupSocketIdleTimer,
  } = createLinkedAbortController(eventController.signal, idleWindowMs);

  let receivedMessage = false;
  let receivedError = false;
  let receivedDone = false;

  const dispatchEvent = (evt: SseEvent) => {
    resetEventTimeout();
    resetSocketIdleTimeout();
    if (evt.event === "message") {
      receivedMessage = true;
    } else if (evt.event === "error") {
      receivedError = true;
    } else if (evt.event === "done") {
      receivedDone = true;
    }
    onEvent(evt);
  };

  try {
    const response = await apiFetch(`/api/chat/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    resetEventTimeout();
    resetSocketIdleTimeout();

    if (!response.ok) {
      if (response.status === 429) {
        const detail = await readErrorDetail(
          response,
          "Hệ thống đang nhận nhiều yêu cầu. Vui lòng đợi vài giây rồi thử lại."
        );
        throw new ApiRequestError(detail, response.status);
      }
      if (response.status >= 500) {
        throw new ApiRequestError(
          `Máy chủ đang tạm bận (HTTP ${response.status}). Vui lòng bấm Thử lại sau giây lát.`,
          response.status
        );
      }
      const errDetail = await readErrorDetail(
        response,
        `Không gửi được yêu cầu (HTTP ${response.status}). Vui lòng thử lại.`
      );
      throw new ApiRequestError(errDetail, response.status);
    }
    if (!response.body) {
      throw new Error("Trình duyệt không nhận được luồng phản hồi SSE từ máy chủ.");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let pendingCR = false;

    const appendDecodedChunk = (rawChunk: string) => {
      if (!rawChunk) {
        return;
      }
      let chunk = rawChunk;
      if (pendingCR) {
        if (chunk.startsWith("\n")) {
          chunk = chunk.slice(1);
        }
        pendingCR = false;
      }
      if (chunk.endsWith("\r")) {
        pendingCR = true;
        chunk = `${chunk.slice(0, -1)}\n`;
      }
      buffer += chunk.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) {
          appendDecodedChunk(decoder.decode());
          break;
        }
        resetSocketIdleTimeout();

        appendDecodedChunk(decoder.decode(value, { stream: true }));

        let boundaryIdx = buffer.indexOf("\n\n");
        while (boundaryIdx !== -1) {
          const rawBlock = buffer.slice(0, boundaryIdx);
          buffer = buffer.slice(boundaryIdx + 2);
          const evt = parseSseBlock(rawBlock);
          if (evt) {
            dispatchEvent(evt);
          }
          boundaryIdx = buffer.indexOf("\n\n");
        }
      }
    } finally {
      reader.releaseLock();
    }

    if (!(receivedMessage && receivedDone) && !receivedError && !controller.signal.aborted) {
      throw new Error("Kết nối tới máy chủ bị gián đoạn trước khi hoàn tất phản hồi. Vui lòng thử lại.");
    }
  } catch (err) {
    if (err instanceof ApiRequestError) {
      throw err;
    }
    if (didEventTimeout() || didSocketIdleTimeout()) {
      throw new Error("Máy chủ phản hồi quá lâu (hết thời gian chờ). Vui lòng bấm Thử lại.");
    }
    if (err instanceof Error && err.name === "AbortError") {
      throw err;
    }
    throw new Error(formatFriendlyNetworkError(err));
  } finally {
    cleanupSocketIdleTimer();
    cleanupEventTimer();
  }
}
