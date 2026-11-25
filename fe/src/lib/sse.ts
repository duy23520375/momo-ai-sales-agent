import type { ChatSessionHistoryResponse, SseEvent } from "./types";

function getApiBaseUrl(): string {
  return (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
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
  onEvent,
  signal,
}: StreamChatParams): Promise<void> {
  const response = await fetch(`${getApiBaseUrl()}/api/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
    signal,
  });

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: Không kết nối được tới máy chủ.`);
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
