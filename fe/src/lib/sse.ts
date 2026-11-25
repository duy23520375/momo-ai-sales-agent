import type { ChatSessionHistoryResponse, SseEvent, UploadImageResponse } from "./types";

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const ALLOWED_IMAGE_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

function getApiBaseUrl(): string {
  return (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
}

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

async function readErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    // Ignore non-JSON error bodies
  }
  return fallback;
}

export async function uploadChatImage(
  file: File,
  signal?: AbortSignal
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

  const response = await fetch(`${getApiBaseUrl()}/api/uploads`, {
    method: "POST",
    body: formData,
    signal,
  });
  if (!response.ok) {
    const message = await readErrorDetail(
      response,
      `HTTP ${response.status}: Không tải được ảnh lên máy chủ.`
    );
    throw new Error(message);
  }
  return (await response.json()) as UploadImageResponse;
}

export async function fetchChatSession(
  sessionId: string,
  signal?: AbortSignal
): Promise<ChatSessionHistoryResponse> {
  const response = await fetch(
    `${getApiBaseUrl()}/api/chat/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: "GET",
      signal,
    }
  );
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: Không tải được lịch sử phiên chat.`);
  }
  return (await response.json()) as ChatSessionHistoryResponse;
}

interface StreamChatParams {
  sessionId: string;
  message: string;
  imageRef?: string | null;
  onEvent: (evt: SseEvent) => void;
  signal?: AbortSignal;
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
  onEvent,
  signal,
}: StreamChatParams): Promise<void> {
  const payload = imageRef
    ? { session_id: sessionId, message, image_ref: imageRef }
    : { session_id: sessionId, message };

  const response = await fetch(`${getApiBaseUrl()}/api/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok) {
    const errDetail = await readErrorDetail(
      response,
      `HTTP ${response.status}: Không kết nối được tới máy chủ.`
    );
    throw new Error(errDetail);
  }
  if (!response.body) {
    throw new Error("Trình duyệt không nhận được luồng phản hồi SSE.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    buffer = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");

    let boundaryIdx = buffer.indexOf("\n\n");
    while (boundaryIdx !== -1) {
      const rawBlock = buffer.slice(0, boundaryIdx);
      buffer = buffer.slice(boundaryIdx + 2);
      const evt = parseSseBlock(rawBlock);
      if (evt) {
        onEvent(evt);
      }
      boundaryIdx = buffer.indexOf("\n\n");
    }
  }

  const tail = buffer.trim();
  if (tail) {
    const evt = parseSseBlock(tail);
    if (evt) {
      onEvent(evt);
    }
  }
}
