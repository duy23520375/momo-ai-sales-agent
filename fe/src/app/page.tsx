"use client";

import { useEffect, useRef, useState } from "react";
import { RotateCcw, Sparkles } from "lucide-react";

import { Composer } from "@/components/chat/Composer";
import { MessageList } from "@/components/chat/MessageList";
import { Button } from "@/components/ui/button";
import { streamChat } from "@/lib/sse";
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
  }, []);

  function handleResetSession() {
    abortRef.current?.abort();
    const freshId = crypto.randomUUID();
    window.localStorage.setItem(SESSION_KEY, freshId);
    sessionIdRef.current = freshId;
    setMessages([]);
    setIsStreaming(false);
  }

  async function handleSend() {
    const text = input.trim();
    if (!text || isStreaming) {
      return;
    }

    if (!sessionIdRef.current) {
      const existing = window.localStorage.getItem(SESSION_KEY);
      const id = existing || crypto.randomUUID();
      window.localStorage.setItem(SESSION_KEY, id);
      sessionIdRef.current = id;
    }
    const activeSessionId = sessionIdRef.current;

    const userMsgId = crypto.randomUUID();
    const assistantMsgId = crypto.randomUUID();

    setInput("");
    setIsStreaming(true);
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

    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (updater: (msg: ChatMessageItem) => ChatMessageItem) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantMsgId ? updater(m) : m))
      );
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

  return (
    <div className="flex h-screen flex-col bg-slate-50">
      <header className="border-b border-slate-200 bg-white px-4 py-3">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-lg bg-[#A50064] text-white">
              <Sparkles className="size-4" />
            </div>
            <div>
              <h1 className="text-base font-bold text-slate-900">
                TechDesk · Trợ lý bán hàng AI
              </h1>
              <p className="text-xs text-slate-500">
                Tư vấn setup góc làm việc · Báo giá trả góp 0% · Bảo hành
              </p>
            </div>
          </div>

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleResetSession}
            className="gap-1.5 text-xs"
          >
            <RotateCcw className="size-3.5" />
            <span>Cuộc trò chuyện mới</span>
          </Button>
        </div>
      </header>

      <MessageList messages={messages} isStreaming={isStreaming} />

      <Composer
        value={input}
        onChange={setInput}
        onSubmit={handleSend}
        disabled={isStreaming}
      />
    </div>
  );
}
