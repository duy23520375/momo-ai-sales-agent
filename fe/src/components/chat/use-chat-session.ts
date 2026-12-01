"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import type { PendingImageAttachment } from "@/components/chat/Composer";
import { coShopping } from "@/components/store/co-shopping";
import { CHAT_SESSION_KEY, onIdentityChange } from "@/lib/auth";
import {
  appendProactiveMessages,
  isPendingApproval,
  mergeApprovalUpdates,
} from "@/lib/chat-approval-updates";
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
import type {
  ChatArtifact,
  ChatMessageItem,
  OrderPaymentStatusResponse,
  SseEvent,
  ToolChipState,
} from "@/lib/types";

const SESSION_KEY = CHAT_SESSION_KEY;
const ARENA_SESSION_KEY = "techdesk_arena_session_id";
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

function subscribeArenaMode() {
  return () => {};
}

function readArenaMode() {
  try {
    return new URLSearchParams(window.location.search).get("arena") === "1";
  } catch {
    return false;
  }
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
  /** Gọi ngay khi bắt đầu gửi lượt chat của khách trên cửa hàng. */
  onUserTurnStart?: (params: {
    turnKey: string;
    text: string;
    imageRef: string | null;
  }) => void;
  /** Gọi khi nhận sự kiện `message` từ trợ lý AI trên cửa hàng. */
  onAssistantMessage?: (params: {
    turnKey: string;
    userText: string;
    assistantText: string;
    artifacts: ChatArtifact[];
  }) => void;
  /** Gọi khi trạng thái đơn hàng thay đổi nền (mô phỏng thanh toán / chủ shop duyệt phiếu). */
  onOrderActivity?: (orderCode?: string | null) => void;
  /** Gọi thêm khi bắt đầu cuộc trò chuyện mới. */
  onResetSession?: () => void;
}

/**
 * Toàn bộ trạng thái một phiên chat (SSE, ảnh đính kèm, nạp lịch sử, theo dõi thanh toán).
 * Dùng chung cho trang /chat và khung chat nổi trên cửa hàng: cùng session id trong localStorage
 * nên khách mở trang nào cũng thấy tiếp cuộc trò chuyện.
 */
export function useChatSession({
  getInitialPrompt,
  onUserTurnStart,
  onAssistantMessage,
  onOrderActivity,
  onResetSession,
}: UseChatSessionOptions = {}) {
  const getInitialPromptRef = useRef(getInitialPrompt);
  const callbacksRef = useRef({
    onUserTurnStart,
    onAssistantMessage,
    onOrderActivity,
    onResetSession,
  });
  useEffect(() => {
    callbacksRef.current = {
      onUserTurnStart,
      onAssistantMessage,
      onOrderActivity,
      onResetSession,
    };
  });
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
  const isolatedArenaRef = useRef<boolean>(false);
  const isArenaMode = useSyncExternalStore(subscribeArenaMode, readArenaMode, () => false);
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
    const search = new URLSearchParams(window.location.search);
    const arena = search.get("arena") === "1";
    const forceReset = search.get("reset") === "1";
    isolatedArenaRef.current = arena;
    if (forceReset) {
      const cleaned = new URL(window.location.href);
      cleaned.searchParams.delete("reset");
      window.history.replaceState(null, "", `${cleaned.pathname}${cleaned.search}${cleaned.hash}`);
    }

    const storage = arena ? window.sessionStorage : window.localStorage;
    const storageKey = arena ? ARENA_SESSION_KEY : SESSION_KEY;
    const existing = forceReset ? null : storage.getItem(storageKey);
    const id = existing || crypto.randomUUID();
    storage.setItem(storageKey, id);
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
        const data = await fetchChatSession(id, controller.signal, undefined, { skipAuth: arena });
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
              proactive: item.proactive === true,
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
          storage.setItem(storageKey, freshId);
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
        if (!isolatedArenaRef.current && previousId !== null && previousId !== nextId) {
          resetSessionRef.current();
        }
      }),
    []
  );

  function getSessionStoragePair() {
    const arena = isolatedArenaRef.current;
    return {
      storage: arena ? window.sessionStorage : window.localStorage,
      key: arena ? ARENA_SESSION_KEY : SESSION_KEY,
    };
  }

  function ensureSessionId(): string {
    if (!sessionIdRef.current) {
      const { storage, key } = getSessionStoragePair();
      const existing = storage.getItem(key);
      const id = existing || crypto.randomUUID();
      storage.setItem(key, id);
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
    const { storage, key } = getSessionStoragePair();
    storage.setItem(key, freshId);
    sessionIdRef.current = freshId;
    setMessages([]);
    setInput("");
    setAttachment(null);
    setIsStreaming(false);
    if (!isolatedArenaRef.current) {
      coShopping.clear();
      callbacksRef.current.onResetSession?.();
    }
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
    const turnKey = crypto.randomUUID();

    if (!isolatedArenaRef.current) {
      callbacksRef.current.onUserTurnStart?.({ turnKey, text, imageRef });
    }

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
        skipAuth: isolatedArenaRef.current,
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
            if (!isolatedArenaRef.current) {
              const extracted = coShopping.extractFromArtifacts(evt.data.artifacts);
              if (extracted) {
                coShopping.publish({
                  skus: extracted.skus,
                  relatedSkus: extracted.relatedSkus,
                  label: text,
                  activateFilter: true,
                });
              }
              callbacksRef.current.onAssistantMessage?.({
                turnKey,
                userText: text,
                assistantText: evt.data.text,
                artifacts: evt.data.artifacts ?? [],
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
      const isSampleReceiptForbidden =
        Boolean(imageRef?.startsWith("sample:bill_")) ||
        /biên lai mẫu|demo giả lập/i.test(err instanceof Error ? err.message : "");
      if (err instanceof ApiRequestError && err.status === 403 && !isSampleReceiptForbidden) {
        const freshId = crypto.randomUUID();
        const { storage, key } = getSessionStoragePair();
        storage.setItem(key, freshId);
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
    update: Pick<OrderPaymentStatusResponse, "order_code" | "payment_status" | "order_status"> &
      Partial<Pick<OrderPaymentStatusResponse, "allow_simulation" | "total" | "discount">>
  ) {
    const { order_code, payment_status, order_status, allow_simulation, total, discount } = update;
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
            art.order_code === order_code
          ) {
            if (art.type === "order") {
              const nextTotal = total ?? art.total;
              const nextDiscount = discount ?? art.discount;
              if (
                art.payment_status !== payment_status ||
                art.order_status !== order_status ||
                art.total !== nextTotal ||
                art.discount !== nextDiscount
              ) {
                msgChanged = true;
                return { ...art, payment_status, order_status, total: nextTotal, discount: nextDiscount };
              }
            } else {
              const nextSim = allow_simulation ?? art.allow_simulation ?? null;
              const nextAmount = total ?? art.amount;
              if (
                art.payment_status !== payment_status ||
                art.order_status !== order_status ||
                (art.allow_simulation ?? null) !== nextSim ||
                art.amount !== nextAmount
              ) {
                let url = art.url;
                if (art.amount !== nextAmount) {
                  try {
                    const updatedQr = new URL(url);
                    updatedQr.searchParams.set("amount", String(nextAmount));
                    url = updatedQr.href;
                  } catch {
                    // QrBlock already hides malformed QR URLs.
                  }
                }
                msgChanged = true;
                return {
                  ...art,
                  payment_status,
                  order_status,
                  allow_simulation: nextSim,
                  amount: nextAmount,
                  url,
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
      applyOrderStatusUpdate({
        order_code: orderCode,
        payment_status: res.payment_status,
        order_status: res.order_status,
      });
      if (!isolatedArenaRef.current) {
        callbacksRef.current.onOrderActivity?.(orderCode);
      }
    }
  }

  const chatArtifacts = messages.flatMap((message) => message.artifacts ?? []);
  const hasPendingApproval = chatArtifacts.some(isPendingApproval);
  // A guest can verify an order after its approval was already shown.
  const approvalRefreshKey = !hasPendingApproval && !isStreaming
    ? chatArtifacts
        .filter(
          (approval) =>
            approval.type === "approval" &&
            approval.status === "approved" &&
            approval.approval_kind === "b2b_discount" &&
            approval.order_code &&
            chatArtifacts.some(
              (art) =>
                art.type === "order" &&
                art.order_code === approval.order_code &&
                (art.payment_method === "vietqr" || art.payment_method === "installment") &&
                art.payment_status === "pending"
            ) &&
            !chatArtifacts.some(
              (art) =>
                (art.type === "qr" || art.type === "vietqr") &&
                art.order_code === approval.order_code
            )
        )
        .map((approval) => approval.type === "approval" && approval.code)
        .join(",")
    : "";

  useEffect(() => {
    if (!hydrated || (!hasPendingApproval && !approvalRefreshKey)) return;
    const sid = sessionIdRef.current;
    if (!sid) return;

    const controller = new AbortController();
    let loading = false;
    let accessDenied = false;
    async function refreshApprovals() {
      if (loading || accessDenied || controller.signal.aborted || document.hidden ||
          sessionIdRef.current !== sid) return;
      loading = true;
      try {
        const data = await fetchChatSession(sid, controller.signal, undefined, {
          skipAuth: isolatedArenaRef.current,
        });
        if (data.exists && data.session_id === sid && !controller.signal.aborted) {
          setMessages((prev) =>
            sessionIdRef.current === sid && !controller.signal.aborted
              ? mergeApprovalUpdates(appendProactiveMessages(prev, data.messages), data.messages)
              : prev
          );
        }
      } catch (error) {
        accessDenied = error instanceof ApiRequestError &&
          (error.status === 401 || error.status === 403);
      } finally {
        loading = false;
      }
    }

    void refreshApprovals();
    const timer = hasPendingApproval
      ? window.setInterval(() => void refreshApprovals(), 3000)
      : undefined;
    const onVisibility = () => void refreshApprovals();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [hydrated, hasPendingApproval, approvalRefreshKey]);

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
              applyOrderStatusUpdate(status);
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
    isArenaMode,
  };
}
