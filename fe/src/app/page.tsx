"use client";

import { useEffect, useRef, useState } from "react";
import { RotateCcw, Sparkles } from "lucide-react";

import { Composer } from "@/components/chat/Composer";
import { MessageList } from "@/components/chat/MessageList";
import { Button } from "@/components/ui/button";
import { fetchChatSession, streamChat } from "@/lib/sse";
import type { ChatMessageItem, SseEvent } from "@/lib/types";

const SESSION_KEY = "techdesk_session_id";

export default function HomePage() {
  const sessionIdRef = useRef<string>("");
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState<string>("");
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const abortRef = useRef<AbortController | null>(null);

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
          setMessages((prev) =>
            prev.length === 0
              ? data.messages.map((item) => ({
                  id: item.id,
                  role: item.role,
                  text: item.text,
                  tools: item.tools,
                  guardrail: item.guardrail,
                  artifacts: item.artifacts,
                  error: null,
                }))
              : prev
          );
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

  function handleResetSession() {
    abortRef.current?.abort();
    const freshId = crypto.randomUUID();
    window.localStorage.setItem(SESSION_KEY, freshId);
    sessionIdRef.current = freshId;
    setMessages([]);
    setInput("");
    setIsStreaming(false);
  }

  async function runTurn(text: string, retryAssistantId?: string) {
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
        { id: userMsgId, role: "user", text },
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
            updateAssistant((m) => ({ ...m, error: evt.data.message }));
          }
        },
      });
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        const message =
          err instanceof Error ? err.message : "Đã có lỗi xảy ra khi kết nối máy chủ.";
        updateAssistant((m) => ({ ...m, error: message }));
      }
    } finally {
      setIsStreaming(false);
    }
  }

  function handleSendPrompt(rawText: string) {
    const text = rawText.trim();
    if (!text || isStreaming) {
      return;
    }
    setInput("");
    void runTurn(text);
  }

  function handleRetryLast() {
    if (isStreaming || messages.length < 2) {
      return;
    }
    const lastMsg = messages[messages.length - 1];
    const prevUser = [...messages].reverse().find((m) => m.role === "user");
    if (!lastMsg || lastMsg.role !== "assistant" || !prevUser) {
      return;
    }
    void runTurn(prevUser.text, lastMsg.id);
  }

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
            <span>Phiên mới</span>
          </Button>
        </div>
      </header>

      <MessageList
        messages={messages}
        isStreaming={isStreaming}
        onSelectPrompt={handleSendPrompt}
        onRetryLast={handleRetryLast}
      />

      <Composer
        value={input}
        onChange={setInput}
        onSubmit={() => handleSendPrompt(input)}
        onQuickSend={handleSendPrompt}
        showQuickChips={messages.length > 0}
        disabled={isStreaming}
      />
    </div>
  );
}
