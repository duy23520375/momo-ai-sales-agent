"use client";

import { useEffect, useRef, useState } from "react";
import { Bot, QrCode, User } from "lucide-react";

import { ProductCards } from "@/components/chat/ProductCards";
import { QuoteTable } from "@/components/chat/QuoteTable";
import { ToolChips } from "@/components/chat/ToolChips";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import type { ChatArtifact, ChatMessageItem, QrArtifact } from "@/lib/types";

interface TypewriterTextProps {
  text: string;
}

function TypewriterText({ text }: TypewriterTextProps) {
  const [shown, setShown] = useState(text ? "" : "");

  useEffect(() => {
    if (!text) {
      return;
    }
    let idx = 0;
    const step = Math.max(2, Math.ceil(text.length / 28));
    const timer = window.setInterval(() => {
      idx = Math.min(text.length, idx + step);
      setShown(text.slice(0, idx));
      if (idx >= text.length) {
        window.clearInterval(timer);
      }
    }, 16);
    return () => window.clearInterval(timer);
  }, [text]);

  return <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">{shown}</p>;
}

function QrBlock({ artifact }: { artifact: QrArtifact }) {
  return (
    <Card className="mt-3 max-w-xs gap-2 border-slate-200 bg-white py-3 shadow-xs">
      <CardHeader className="px-3.5 pb-1">
        <CardTitle className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
          <QrCode className="size-4 text-[#A50064]" />
          VietQR · {artifact.order_code}
        </CardTitle>
      </CardHeader>
      <CardContent className="px-3.5">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={artifact.url}
          alt={`VietQR ${artifact.order_code}`}
          className="mx-auto h-48 w-48 rounded-md border border-slate-200 object-contain"
        />
        <div className="mt-2 text-center text-sm font-bold text-[#A50064]">
          {artifact.amount.toLocaleString("vi-VN")}₫
        </div>
      </CardContent>
    </Card>
  );
}

function ArtifactRenderer({ artifact }: { artifact: ChatArtifact }) {
  if (artifact.type === "products") {
    return <ProductCards artifact={artifact} />;
  }
  if (artifact.type === "quote") {
    return <QuoteTable artifact={artifact} />;
  }
  return <QrBlock artifact={artifact} />;
}

interface MessageListProps {
  messages: ChatMessageItem[];
  isStreaming: boolean;
}

export function MessageList({ messages, isStreaming }: MessageListProps) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isStreaming]);

  return (
    <ScrollArea className="flex-1 px-4 py-4">
      <div className="mx-auto flex max-w-3xl flex-col gap-4 pb-4">
        {messages.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-600">
            <p className="font-medium text-slate-900">
              Chào anh/chị đến với TechDesk AI Sales Agent
            </p>
            <p className="mt-1">
              Chọn một kịch bản gợi ý bên dưới hoặc nhắn nhu cầu setup góc làm việc để trải nghiệm.
            </p>
          </div>
        ) : null}

        {messages.map((msg) => {
          const isUser = msg.role === "user";
          return (
            <div
              key={msg.id}
              className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
            >
              {!isUser ? (
                <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-[#A50064] text-white">
                  <Bot className="size-4" />
                </div>
              ) : null}

              <div
                className={`max-w-[85%] rounded-2xl px-4 py-3 ${
                  isUser
                    ? "bg-[#A50064] text-white"
                    : "border border-slate-200 bg-white text-slate-900 shadow-xs"
                }`}
              >
                {isUser ? (
                  <p className="whitespace-pre-wrap text-sm leading-relaxed">{msg.text}</p>
                ) : (
                  <>
                    <ToolChips tools={msg.tools} guardrail={msg.guardrail} />
                    {msg.text ? (
                      <TypewriterText text={msg.text} />
                    ) : isStreaming ? (
                      <p className="text-sm italic text-slate-500">Đang xử lý yêu cầu...</p>
                    ) : null}
                    {msg.error ? (
                      <p className="mt-2 rounded bg-red-50 px-2.5 py-1.5 text-xs text-red-700">
                        Lỗi: {msg.error}
                      </p>
                    ) : null}
                    {msg.artifacts?.map((artifact, idx) => (
                      <ArtifactRenderer key={`${msg.id}-art-${idx}`} artifact={artifact} />
                    ))}
                  </>
                )}
              </div>

              {isUser ? (
                <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-700">
                  <User className="size-4" />
                </div>
              ) : null}
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>
    </ScrollArea>
  );
}
