"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import type { PendingImageAttachment } from "@/components/chat/Composer";
import { coShopping } from "@/components/store/co-shopping";
import { CHAT_SESSION_KEY, onIdentityChange } from "@/lib/auth";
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

const SESSION_KEY = CHAT_SESSION_KEY;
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

export interface UseChatSessionOptions {
  /** Gọi đúng 1 lần khi mount: câu hỏi cần tự gửi sau khi nạp lại lịch sử phiên. */
  getInitialPrompt?: () => string;
}

/**
 * Toàn bộ trạng thái một phiên chat (SSE, ảnh đính kèm, nạp lịch sử, theo dõi thanh toán).
 * Dùng chung cho trang /chat và khung chat nổi trên cửa hàng: cùng session id trong localStorage
 * nên khách mở trang nào cũng thấy tiếp cuộc trò chuyện.
 */
export function useChatSession({ getInitialPrompt }: UseChatSessionOptions = {}) {
  const getInitialPromptRef = useRef(getInitialPrompt);
  // Câu hỏi gửi sẵn được giữ lại tới khi gửi thật: StrictMode (dev) chạy effect mount 2 lần,
  // lần 1 bị hủy ngay — nếu đọc thẳng từ hàng đợi thì lần 2 không còn gì để gửi.
  const initialPromptRef = useRef<string | null>(null);
  const sessionIdRef = useRef<string>("");
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState<string>("");
  const [attachment, setAttachment] = useState<PendingImageAttachment | null>(null);
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  // true khi đã nạp xong lịch sử (và xoay phiên nếu bị 403): mọi hành động 1-chạm từ cửa hàng
  // (ảnh mẫu, file, câu hỏi) chỉ được chạy sau mốc này để không gửi nhầm vào session_id cũ.
  const [hydrated, setHydrated] = useState(false);
  const [enteredDemoCode, setEnteredDemoCode] = useState<string | null>(null);
  const storedDemoCode = useSyncExternalStore(subscribeToStoredDemoCode, readStoredDemoCode, () => "");
  const demoAccessCode = enteredDemoCode ?? storedDemoCode;
  const [demoAccessError, setDemoAccessError] = useState<string | null>(null);
  const needsDemoCode = (DEMO_ACCESS_REQUIRED || demoAccessError !== null) && !demoAccessCode;
  const abortRef = useRef<AbortController | null>(null);
  const blobUrlRef = useRef<string | null>(null);
  // Giữ tham chiếu tới runTurn mới nhất để effect khởi tạo gửi câu hỏi từ trang cửa hàng.
  const runTurnRef = useRef<
    | ((params: { text: string; imageRef?: string | null; imageUrl?: string | null }) => Promise<void>)
    | null
  >(null);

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

    // Câu hỏi gửi sẵn (từ URL ?q= hoặc từ nút "Hỏi AI" trên cửa hàng), chỉ đọc 1 lần khi mount.
    if (initialPromptRef.current === null) {
      initialPromptRef.current = getInitialPromptRef.current?.().trim().slice(0, 1000) ?? "";
    }
    const initialPrompt = initialPromptRef.current;

    const controller = new AbortController();
    async function hydrate() {
      if (!existing) {
        return;
      }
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
      } catch (err) {
        if (err instanceof ApiRequestError && err.status === 403 && sessionIdRef.current === id) {
          // Phiên cũ thuộc tài khoản có mật khẩu khác (vd vừa hết hạn token/đổi mật khẩu): cấp phiên mới sạch.
          const freshId = crypto.randomUUID();
          window.localStorage.setItem(SESSION_KEY, freshId);
          sessionIdRef.current = freshId;
        }
      }
    }
    void hydrate().then(() => {
      if (controller.signal.aborted) {
        return;
      }
      setHydrated(true);
      if (initialPrompt) {
        initialPromptRef.current = "";
        void runTurnRef.current?.({ text: initialPrompt });
      }
    });

    return () => {
      controller.abort();
    };
  }, []);

  // Đăng xuất hoặc đổi sang tài khoản khác: mở phiên chat mới để người sau không thấy hội thoại
  // (và hồ sơ) của người trước. Khách vãng lai vừa đăng nhập thì giữ nguyên cuộc trò chuyện.
  const resetSessionRef = useRef<() => void>(() => {});
  useEffect(() => {
    resetSessionRef.current = handleResetSession;
  });
  useEffect(
    () =>
      onIdentityChange((previousId, nextId) => {
        if (previousId !== null && previousId !== nextId) {
          resetSessionRef.current();
        }
      }),
    []
  );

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
    coShopping.clear();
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

  function handleSubmitDemoCode(code: string) {
    const trimmed = code.trim();
    if (!trimmed) {
      return;
    }
    updateDemoCode(trimmed);
    setDemoAccessError(null);
  }

  function handleDemoAccessError(error: unknown) {
    if (!(error instanceof ApiRequestError) || error.status !== 401) {
      return false;
    }
    updateDemoCode("");
    setDemoAccessError(error.message);
    return true;
  }

  /** Tải ảnh lên và gắn vào ô soạn tin; trả `image_ref` khi thành công. */
  async function handleAttachFile(file: File): Promise<string | null> {
    if (isStreaming || needsDemoCode) {
      return null;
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
        return null;
      }
      setAttachment({
        previewUrl,
        name: file.name,
        sizeBytes: uploaded.size_bytes,
        imageRef: uploaded.image_ref,
        uploading: false,
        error: null,
      });
      return uploaded.image_ref;
    } catch (err) {
      if (blobUrlRef.current !== previewUrl) {
        return null;
      }
      if (handleDemoAccessError(err)) {
        handleRemoveAttachment();
        return null;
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
      return null;
    }
  }

  /** 1 chạm: tải ảnh lên rồi gửi luôn kèm câu hỏi (vd biên lai từ trang tài khoản). */
  async function handleSendFile(file: File, prompt: string) {
    const imageRef = await handleAttachFile(file);
    if (!imageRef) {
      // Lỗi tải ảnh vẫn hiện trên ô đính kèm để khách thử lại; điền sẵn câu hỏi.
      setInput(prompt);
      return;
    }
    revokeTrackedBlobUrl();
    setInput("");
    setAttachment(null);
    void runTurnRef.current?.({
      text: prompt.trim() || DEFAULT_IMAGE_PROMPT,
      imageRef,
      imageUrl: resolveApiAssetUrl(`/api/uploads/${imageRef}`),
    });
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
            const extracted = coShopping.extractFromArtifacts(evt.data.artifacts);
            if (extracted) {
              coShopping.publish({
                skus: extracted.skus,
                relatedSkus: extracted.relatedSkus,
                label: text,
                activateFilter: true,
              });
            }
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
      if (err instanceof ApiRequestError && err.status === 403) {
        const freshId = crypto.randomUUID();
        window.localStorage.setItem(SESSION_KEY, freshId);
        sessionIdRef.current = freshId;
        // Xóa các tin nhắn của phiên cũ không còn quyền truy cập, chỉ giữ lượt vừa gửi để thử lại.
        setMessages((prev) => prev.slice(-2));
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

  useEffect(() => {
    runTurnRef.current = runTurn;
  });

  function handleSendPrompt(rawText: string) {
    const text = rawText.trim();
    if (!text || isStreaming || needsDemoCode) {
      return;
    }
    void runTurn({ text });
  }

  function handleSendSample(sampleRef: string, rawPrompt: string) {
    const cleanRef = sampleRef.trim();
    if (!cleanRef || isStreaming || needsDemoCode) {
      return;
    }
    const text = rawPrompt.trim() || DEFAULT_IMAGE_PROMPT;
    const imageUrl = resolveApiAssetUrl(`/api/uploads/${cleanRef}`);
    revokeTrackedBlobUrl();
    setInput("");
    setAttachment(null);
    void runTurn({ text, imageRef: cleanRef, imageUrl });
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
          const pStatus =
            art.type === "order" || art.type === "qr" || art.type === "vietqr"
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

  return {
    messages,
    input,
    setInput,
    attachment,
    isStreaming,
    sendPrompt: handleSendPrompt,
    sendSample: handleSendSample,
    submitComposer: handleSubmitComposer,
    stopStream: handleStopStream,
    resetSession: handleResetSession,
    retryLast: handleRetryLast,
    hydrated,
    attachFile: handleAttachFile,
    sendFile: handleSendFile,
    removeAttachment: handleRemoveAttachment,
    selectSample: handleSelectSample,
    simulateOrderPayment: handleSimulateOrderPayment,
    needsDemoCode,
    demoAccessError,
    submitDemoCode: handleSubmitDemoCode,
  };
}
