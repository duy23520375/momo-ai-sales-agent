"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { RotateCcw, Sparkles } from "lucide-react";

import { Composer, type PendingImageAttachment } from "@/components/chat/Composer";
import { MessageList } from "@/components/chat/MessageList";
import { Button } from "@/components/ui/button";
import {
  ApiRequestError,
  fetchChatSession,
  fetchOrderPaymentStatus,
  formatFriendlyNetworkError,
  resolveApiAssetUrl,
  simulateOrderPayment,
  streamChat,
  uploadChatImage,
} from "@/lib/sse";
import type { ChatArtifact, ChatMessageItem, SseEvent, ToolChipState } from "@/lib/types";

const SESSION_KEY = "techdesk_session_id";
const DEMO_CODE_KEY = "techdesk_demo_access_code";
const DEFAULT_IMAGE_PROMPT = "Nhờ shop xem giúp mình ảnh đính kèm này ạ.";
const DEMO_ACCESS_REQUIRED = process.env.NEXT_PUBLIC_DEMO_ACCESS_REQUIRED === "true";

function readStoredDemoCode() {
  try {
    return window.sessionStorage.getItem(DEMO_CODE_KEY) ?? "";
  } catch {
    return "";
  }
}

function subscribeToStoredDemoCode(onChange: () => void) {
  window.addEventListener("storage", onChange);
  return () => window.removeEventListener("storage", onChange);
}

function settleRunningTools(
  tools: ToolChipState[] | undefined,
  fallbackSummary: string
): ToolChipState[] | undefined {
  if (!tools?.some((t) => t.status === "running")) {
    return tools;
  }
  return tools.map((t) =>
    t.status === "running"
      ? { ...t, status: "error" as const, summary: t.summary ?? fallbackSummary }
      : t
  );
}

export default function HomePage() {
  const sessionIdRef = useRef<string>("");
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState<string>("");
  const [attachment, setAttachment] = useState<PendingImageAttachment | null>(null);
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [enteredDemoCode, setEnteredDemoCode] = useState<string | null>(null);
  const storedDemoCode = useSyncExternalStore(subscribeToStoredDemoCode, readStoredDemoCode, () => "");
  const demoAccessCode = enteredDemoCode ?? storedDemoCode;
  const [demoAccessError, setDemoAccessError] = useState<string | null>(null);
  const needsDemoCode = (DEMO_ACCESS_REQUIRED || demoAccessError !== null) && !demoAccessCode;
  const demoCodeInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const blobUrlRef = useRef<string | null>(null);

  function revokeTrackedBlobUrl() {
    if (blobUrlRef.current) {
      URL.revokeObjectURL(blobUrlRef.current);
      blobUrlRef.current = null;
    }
  }

  useEffect(() => {
    return () => {
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const existing = window.localStorage.getItem(SESSION_KEY);
    const id = existing || crypto.randomUUID();
    window.localStorage.setItem(SESSION_KEY, id);
    sessionIdRef.current = id;

    if (!existing) {
      return;
    }

    const controller = new AbortController();
    async function hydrate() {
      try {
        const data = await fetchChatSession(id, controller.signal);
        if (
          !controller.signal.aborted &&
          sessionIdRef.current === id &&
          data.exists &&
          data.messages.length > 0
        ) {
          setMessages((prev) => {
            const hydrated: ChatMessageItem[] = data.messages.map((item) => ({
              id: item.id,
              role: item.role,
              text: item.text,
              imageRef: item.image_ref ?? null,
              imageUrl: item.image_url ? resolveApiAssetUrl(item.image_url) : null,
              tools: item.tools,
              guardrail: item.guardrail,
              artifacts: item.artifacts,
              error: null,
            }));
            if (prev.length === 0) {
              return hydrated;
            }
            const existingIds = new Set(prev.map((m) => m.id));
            let prefix = hydrated.filter((m) => !existingIds.has(m.id));
            // Guard against slow hydration returning after the first local turn was persisted
            // with server-generated IDs ("msg-N" vs client UUID).
            if (
              prefix.length >= 2 &&
              prev.length >= 2 &&
              prefix[prefix.length - 2]?.role === "user" &&
              prefix[prefix.length - 1]?.role === "assistant" &&
              prefix[prefix.length - 2]?.text === prev[0]?.text &&
              Boolean(prev[1]?.text) &&
              prefix[prefix.length - 1]?.text === prev[1]?.text
            ) {
              prefix = prefix.slice(0, -2);
            }
            return prefix.length > 0 ? [...prefix, ...prev] : prev;
          });
        }
      } catch {
        // Ignore abort or network errors when backend is unavailable
      }
    }
    void hydrate();

    return () => {
      controller.abort();
    };
  }, []);

  function ensureSessionId(): string {
    if (!sessionIdRef.current) {
      const existing = window.localStorage.getItem(SESSION_KEY);
      const id = existing || crypto.randomUUID();
      window.localStorage.setItem(SESSION_KEY, id);
      sessionIdRef.current = id;
    }
    return sessionIdRef.current;
  }

  function handleStopStream() {
    abortRef.current?.abort();
  }

  function handleResetSession() {
    const activeController = abortRef.current;
    abortRef.current = null;
    activeController?.abort();
    revokeTrackedBlobUrl();
    const freshId = crypto.randomUUID();
    window.localStorage.setItem(SESSION_KEY, freshId);
    sessionIdRef.current = freshId;
    setMessages([]);
    setInput("");
    setAttachment(null);
    setIsStreaming(false);
  }

  function updateDemoCode(code: string) {
    setEnteredDemoCode(code);
    try {
      if (code) {
        window.sessionStorage.setItem(DEMO_CODE_KEY, code);
      } else {
        window.sessionStorage.removeItem(DEMO_CODE_KEY);
      }
    } catch {
      // The current page can still use the code when browser storage is blocked.
    }
  }

  function handleDemoAccessError(error: unknown) {
    if (!(error instanceof ApiRequestError) || error.status !== 401) {
      return false;
    }
    updateDemoCode("");
    setDemoAccessError(error.message);
    return true;
  }

  async function handleAttachFile(file: File) {
    if (isStreaming || needsDemoCode) {
      return;
    }
    const previewUrl = URL.createObjectURL(file);
    revokeTrackedBlobUrl();
    blobUrlRef.current = previewUrl;
    setAttachment({
      previewUrl,
      name: file.name,
      sizeBytes: file.size,
      imageRef: null,
      uploading: true,
      error: null,
    });

    try {
      const uploaded = await uploadChatImage(file, undefined, {
        sessionId: ensureSessionId(),
        demoAccessCode,
      });
      if (blobUrlRef.current !== previewUrl) {
        return;
      }
      setAttachment({
        previewUrl,
        name: file.name,
        sizeBytes: uploaded.size_bytes,
        imageRef: uploaded.image_ref,
        uploading: false,
        error: null,
      });
    } catch (err) {
      if (blobUrlRef.current !== previewUrl) {
        return;
      }
      if (handleDemoAccessError(err)) {
        handleRemoveAttachment();
        return;
      }
      const message = err instanceof Error ? err.message : "Không tải ảnh lên được.";
      setAttachment({
        previewUrl,
        name: file.name,
        sizeBytes: file.size,
        imageRef: null,
        uploading: false,
        error: message,
      });
    }
  }

  function handleRemoveAttachment() {
    revokeTrackedBlobUrl();
    setAttachment(null);
  }

  function handleSelectSample(sampleRef: string, label: string, prompt: string) {
    if (isStreaming || needsDemoCode) {
      return;
    }
    revokeTrackedBlobUrl();
    setAttachment({
      previewUrl: resolveApiAssetUrl(`/api/uploads/${sampleRef}`),
      name: label,
      imageRef: sampleRef,
      uploading: false,
      error: null,
    });
    setInput(prompt);
  }

  async function runTurn(params: {
    text: string;
    imageRef?: string | null;
    imageUrl?: string | null;
    retryAssistantId?: string;
  }) {
    const { text, imageRef = null, imageUrl = null, retryAssistantId } = params;
    const activeSessionId = ensureSessionId();
    const assistantMsgId = retryAssistantId ?? crypto.randomUUID();

    setIsStreaming(true);
    if (retryAssistantId) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === retryAssistantId
            ? {
                id: assistantMsgId,
                role: "assistant",
                text: "",
                tools: [],
                guardrail: null,
                artifacts: [],
                error: null,
              }
            : m
        )
      );
    } else {
      const userMsgId = crypto.randomUUID();
      setMessages((prev) => [
        ...prev,
        { id: userMsgId, role: "user", text, imageRef, imageUrl },
        {
          id: assistantMsgId,
          role: "assistant",
          text: "",
          tools: [],
          guardrail: null,
          artifacts: [],
        },
      ]);
    }

    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (updater: (msg: ChatMessageItem) => ChatMessageItem) => {
      setMessages((prev) => prev.map((m) => (m.id === assistantMsgId ? updater(m) : m)));
    };

    try {
      await streamChat({
        sessionId: activeSessionId,
        message: text,
        imageRef,
        demoAccessCode,
        signal: controller.signal,
        onEvent: (evt: SseEvent) => {
          if (evt.event === "tool_start") {
            updateAssistant((m) => ({
              ...m,
              tools: [...(m.tools ?? []), { name: evt.data.name, status: "running" }],
            }));
          } else if (evt.event === "tool_end") {
            updateAssistant((m) => {
              const tools = [...(m.tools ?? [])];
              const runningIdx = tools.findIndex(
                (t) => t.name === evt.data.name && t.status === "running"
              );
              const updated = {
                name: evt.data.name,
                status: evt.data.ok ? ("done" as const) : ("error" as const),
                summary: evt.data.summary,
              };
              if (runningIdx !== -1) {
                tools[runningIdx] = updated;
              } else {
                tools.push(updated);
              }
              return { ...m, tools };
            });
          } else if (evt.event === "guardrail") {
            updateAssistant((m) => ({ ...m, guardrail: evt.data }));
          } else if (evt.event === "message") {
            updateAssistant((m) => ({
              ...m,
              text: evt.data.text,
              artifacts: evt.data.artifacts,
            }));
          } else if (evt.event === "error") {
            const rawErr = (evt.data.message ?? "").trim();
            const safeErr =
              rawErr &&
              !/traceback|sqlalchemy|psycopg|postgresql:\/\/|error:/i.test(rawErr)
                ? rawErr
                : "Hệ thống đang tạm gián đoạn khi xử lý yêu cầu. Vui lòng bấm Thử lại.";
            updateAssistant((m) => ({
              ...m,
              tools: settleRunningTools(m.tools, "Gián đoạn"),
              error: safeErr,
            }));
          }
        },
      });
    } catch (err) {
      if (abortRef.current !== controller) {
        return;
      }
      handleDemoAccessError(err);
      if ((err as Error).name === "AbortError") {
        updateAssistant((m) =>
          m.text
            ? { ...m, tools: settleRunningTools(m.tools, "Đã dừng") }
            : {
                ...m,
                tools: settleRunningTools(m.tools, "Đã dừng"),
                error: "Đã dừng nhận phản hồi. Bạn có thể bấm Thử lại nếu cần.",
              }
        );
      } else {
        updateAssistant((m) => ({
          ...m,
          tools: settleRunningTools(m.tools, "Gián đoạn"),
          error: formatFriendlyNetworkError(err),
        }));
      }
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
        setIsStreaming(false);
      }
    }
  }

  function handleSendPrompt(rawText: string) {
    const text = rawText.trim();
    if (!text || isStreaming || needsDemoCode) {
      return;
    }
    void runTurn({ text });
  }

  function handleSubmitComposer() {
    if (isStreaming || needsDemoCode || attachment?.uploading || attachment?.error) {
      return;
    }
    const trimmed = input.trim();
    const imageRef = attachment?.imageRef ?? null;
    if (!trimmed && !imageRef) {
      return;
    }
    const text = trimmed || DEFAULT_IMAGE_PROMPT;
    const imageUrl = imageRef ? resolveApiAssetUrl(`/api/uploads/${imageRef}`) : null;
    revokeTrackedBlobUrl();
    setInput("");
    setAttachment(null);
    void runTurn({ text, imageRef, imageUrl });
  }

  function handleRetryLast() {
    if (isStreaming || needsDemoCode || messages.length < 2) {
      return;
    }
    const lastMsg = messages[messages.length - 1];
    const prevUser = [...messages].reverse().find((m) => m.role === "user");
    if (!lastMsg || lastMsg.role !== "assistant" || !prevUser) {
      return;
    }
    void runTurn({
      text: prevUser.text,
      imageRef: prevUser.imageRef ?? null,
      imageUrl: prevUser.imageUrl ?? null,
      retryAssistantId: lastMsg.id,
    });
  }

  function applyOrderStatusUpdate(
    orderCode: string,
    paymentStatus: string,
    orderStatus: string,
    allowSimulation?: boolean
  ) {
    setMessages((prev) => {
      let changed = false;
      const next = prev.map((msg) => {
        if (!msg.artifacts?.length) {
          return msg;
        }
        let msgChanged = false;
        const nextArts: ChatArtifact[] = msg.artifacts.map((art) => {
          if (
            (art.type === "order" || art.type === "qr" || art.type === "vietqr") &&
            art.order_code === orderCode
          ) {
            if (art.type === "order") {
              if (art.payment_status !== paymentStatus || art.order_status !== orderStatus) {
                msgChanged = true;
                return { ...art, payment_status: paymentStatus, order_status: orderStatus };
              }
            } else {
              const nextSim = allowSimulation ?? art.allow_simulation ?? null;
              if (
                art.payment_status !== paymentStatus ||
                art.order_status !== orderStatus ||
                (art.allow_simulation ?? null) !== nextSim
              ) {
                msgChanged = true;
                return {
                  ...art,
                  payment_status: paymentStatus,
                  order_status: orderStatus,
                  allow_simulation: nextSim,
                };
              }
            }
          }
          return art;
        });
        if (!msgChanged) {
          return msg;
        }
        changed = true;
        return { ...msg, artifacts: nextArts };
      });
      return changed ? next : prev;
    });
  }

  async function handleSimulateOrderPayment(orderCode: string) {
    const sid = ensureSessionId();
    const res = await simulateOrderPayment(orderCode, sid);
    if (res.payment_status && res.order_status) {
      applyOrderStatusUpdate(orderCode, res.payment_status, res.order_status);
    }
  }

  const pendingOrderCodesKey = Array.from(
    new Set(
      messages.flatMap((msg) =>
        (msg.artifacts ?? []).flatMap((art) => {
          const pStatus = art.type === "order" || art.type === "qr" || art.type === "vietqr"
            ? (art.payment_status ?? "pending")
            : "";
          // Only bank-transfer orders can flip to paid via webhook: COD/installment orders
          // stay "pending" until delivery, so polling them would never stop.
          const awaitsBankTransfer =
            art.type === "qr" ||
            art.type === "vietqr" ||
            (art.type === "order" && art.payment_method === "vietqr");
          if (
            awaitsBankTransfer &&
            art.order_code &&
            (pStatus === "pending" || pStatus === "review_required") &&
            art.order_status !== "refund_approved" &&
            art.order_status !== "cancelled"
          ) {
            return [art.order_code];
          }
          return [];
        })
      )
    )
  )
    .sort()
    .join(",");

  useEffect(() => {
    if (!pendingOrderCodesKey) {
      return;
    }
    const codes = pendingOrderCodesKey.split(",").filter(Boolean);
    const controller = new AbortController();
    let pollCount = 0;
    const maxPolls = 120;

    async function pollPendingOrders(intervalRef?: number) {
      if (controller.signal.aborted || document.visibilityState === "hidden") {
        return;
      }
      pollCount += 1;
      if (pollCount > maxPolls) {
        if (intervalRef !== undefined) {
          window.clearInterval(intervalRef);
        }
        return;
      }
      const sid = sessionIdRef.current;
      if (!sid) {
        return;
      }
      await Promise.all(
        codes.map(async (code) => {
          try {
            const status = await fetchOrderPaymentStatus(code, sid, controller.signal);
            if (!controller.signal.aborted) {
              applyOrderStatusUpdate(
                status.order_code,
                status.payment_status,
                status.order_status,
                status.allow_simulation
              );
            }
          } catch {
            // Ignore transient polling failures
          }
        })
      );
    }

    const initialTimer = window.setTimeout(() => {
      void pollPendingOrders();
    }, 600);
    const intervalId = window.setInterval(() => {
      void pollPendingOrders(intervalId);
    }, 3000);
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        pollCount = 0;
        void pollPendingOrders(intervalId);
      }
    };
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      controller.abort();
      window.clearTimeout(initialTimer);
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [pendingOrderCodesKey]);

  return (
    <div className="flex h-dvh w-full max-w-full flex-col overflow-x-hidden bg-[#F6F7F9]">
      <header className="sticky top-0 z-20 w-full border-b border-[#E4E7EC]/90 bg-white/85 px-3 py-3 backdrop-blur-md sm:px-6">
        <div className="mx-auto flex w-full max-w-3xl min-w-0 items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#A50064] to-[#7A004B] text-white shadow-xs">
              <Sparkles className="size-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="truncate text-[15px] font-bold tracking-tight text-[#101828]">
                  TechDesk Studio
                </h1>
                <span className="hidden rounded-full border border-[#FBCFE8] bg-[#FDF2F8] px-2 py-0.5 text-[10.5px] font-semibold text-[#A50064] sm:inline-flex">
                  AI Sales Agent
                </span>
              </div>
              <p className="truncate text-xs text-[#667085]">
                Tư vấn setup góc làm việc · Báo giá trả góp 0% · Bảo hành
              </p>
            </div>
          </div>

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleResetSession}
            className="shrink-0 gap-1.5 rounded-xl border-[#D0D5DD] bg-white text-xs font-medium text-[#344054] hover:bg-[#F9FAFB]"
          >
            <RotateCcw className="size-3.5" />
            <span className="sm:hidden">Phiên mới</span>
            <span className="hidden sm:inline">Cuộc trò chuyện mới</span>
          </Button>
        </div>
      </header>

      <MessageList
        messages={messages}
        isStreaming={isStreaming}
        onSelectPrompt={handleSendPrompt}
        onRetryLast={handleRetryLast}
        onSimulatePayment={handleSimulateOrderPayment}
      />

      {needsDemoCode && (
        <form
          className="mx-auto w-full max-w-3xl px-3 py-2 sm:px-6"
          onSubmit={(event) => {
            event.preventDefault();
            const code = demoCodeInputRef.current?.value.trim();
            if (code) {
              updateDemoCode(code);
              setDemoAccessError(null);
            }
          }}
        >
          <label htmlFor="demo-code" className="mb-1 block text-sm font-medium text-[#344054]">
            Mã truy cập demo
          </label>
          <div className="flex gap-2">
            <input
              id="demo-code"
              ref={demoCodeInputRef}
              type="password"
              autoComplete="off"
              required
              pattern="[!-~]{1,128}"
              maxLength={128}
              placeholder="Mã được gửi cùng đường dẫn demo"
              className="min-w-0 flex-1 rounded-xl border border-[#D0D5DD] bg-white px-3 text-sm"
            />
            <Button type="submit" className="rounded-xl">Tiếp tục</Button>
          </div>
          {demoAccessError && <p role="alert" className="mt-1 text-sm text-red-700">{demoAccessError}</p>}
        </form>
      )}

      <Composer
        value={input}
        onChange={setInput}
        onSubmit={handleSubmitComposer}
        onStop={isStreaming ? handleStopStream : undefined}
        onQuickSend={handleSendPrompt}
        showQuickChips={messages.length > 0}
        disabled={isStreaming || needsDemoCode}
        attachment={attachment}
        onAttachFile={handleAttachFile}
        onRemoveAttachment={handleRemoveAttachment}
        onSelectSample={handleSelectSample}
      />
    </div>
  );
}
