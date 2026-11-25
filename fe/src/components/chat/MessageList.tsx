"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Bot,
  Building2,
  Calculator,
  Check,
  Copy,
  ExternalLink,
  Keyboard,
  QrCode,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  User,
  X,
  ZoomIn,
} from "lucide-react";

import { MarkdownMessage } from "@/components/chat/MarkdownMessage";
import { ProductCards } from "@/components/chat/ProductCards";
import { QuoteTable } from "@/components/chat/QuoteTable";
import { ToolChips } from "@/components/chat/ToolChips";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { resolveApiAssetUrl } from "@/lib/sse";
import type { ChatArtifact, ChatMessageItem, QrArtifact } from "@/lib/types";

const WELCOME_SCENARIOS = [
  {
    tag: "Tư vấn B2C",
    title: "Setup bàn phím không dây cho MacBook",
    prompt:
      "Mình dùng MacBook Air M2, cần tư vấn bàn phím cơ không dây gõ êm dưới 2 triệu và phụ kiện đi kèm.",
    icon: Keyboard,
  },
  {
    tag: "Báo giá & Trả góp",
    title: "Tính báo giá Hub + Sạc GaN trả góp 0%",
    prompt:
      "Báo giá giúp mình 2 Hub USB-C PortLink Pro (HUB-001) và 1 củ sạc GaN 65W (CHG-001), tính trả góp 6 tháng.",
    icon: Calculator,
  },
  {
    tag: "Khách sỉ B2B",
    title: "Báo giá sỉ 12 bộ phím + chuột văn phòng",
    prompt:
      "Công ty mình cần mua sỉ 12 bộ bàn phím cơ KB-001 và chuột công thái học MS-002 cho nhân viên mới, tính chiết khấu giúp mình.",
    icon: Building2,
  },
  {
    tag: "Tra cứu & Bảo hành",
    title: "Kiểm tra đơn DH-0001 & hỗ trợ lỗi",
    prompt:
      "Kiểm tra giúp mình tình trạng đơn hàng DH-0001 của số điện thoại 0901000111, bàn phím bị chập chờn Bluetooth.",
    icon: ShieldCheck,
  },
] as const;

function isSafeQrUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && parsed.hostname === "img.vietqr.io";
  } catch {
    return false;
  }
}

function QrBlock({ artifact }: { artifact: QrArtifact }) {
  const [copied, setCopied] = useState(false);
  const [zoomed, setZoomed] = useState(false);
  const copyTimerRef = useRef<number | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const triggerBtnRef = useRef<HTMLButtonElement | null>(null);
  const safeUrl = isSafeQrUrl(artifact.url) ? artifact.url : null;

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!zoomed) {
      return;
    }
    const triggerEl = triggerBtnRef.current;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setZoomed(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
      triggerEl?.focus();
    };
  }, [zoomed]);

  async function handleCopyOrderCode() {
    try {
      await navigator.clipboard.writeText(artifact.order_code);
      setCopied(true);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard may be unavailable outside secure contexts
    }
  }

  if (!safeUrl) {
    return null;
  }

  return (
    <>
      <Card className="max-w-xs gap-2.5 border border-[#E4E7EC] bg-white py-3.5 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
        <CardHeader className="flex flex-row items-center justify-between gap-2 px-4 pb-1">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold text-[#101828]">
            <QrCode className="size-4 text-[#A50064]" />
            <span>VietQR · {artifact.order_code}</span>
          </CardTitle>
          <Button
            ref={triggerBtnRef}
            type="button"
            variant="ghost"
            size="xs"
            onClick={() => setZoomed(true)}
            className="gap-1 text-[11px] text-[#475467] hover:text-[#A50064]"
            aria-label="Phóng to mã VietQR"
          >
            <ZoomIn className="size-3" />
            <span>Phóng to</span>
          </Button>
        </CardHeader>
        <CardContent className="px-4">
          <button
            type="button"
            onClick={() => setZoomed(true)}
            className="group relative mx-auto block overflow-hidden rounded-lg border border-[#EAECF0] bg-white p-1 focus:outline-none focus:ring-2 focus:ring-[#A50064]/40"
            title="Bấm để phóng to mã VietQR"
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={safeUrl}
              alt={`VietQR ${artifact.order_code}`}
              className="size-48 object-contain transition group-hover:scale-[1.02]"
            />
            <span className="pointer-events-none absolute right-1.5 bottom-1.5 rounded bg-[#101828]/75 px-1.5 py-0.5 text-[10px] font-medium text-white opacity-0 transition group-hover:opacity-100">
              Bấm để phóng to
            </span>
          </button>

          <div className="mt-2.5 text-center text-[15px] font-bold text-[#A50064] tabular-nums">
            {artifact.amount.toLocaleString("vi-VN")}₫
          </div>

          <div className="mt-2.5 flex items-center justify-center gap-2 border-t border-[#EAECF0] pt-2.5">
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={handleCopyOrderCode}
              className="gap-1 border-[#E4E7EC] text-[11px] text-[#344054] hover:text-[#101828]"
            >
              {copied ? <Check className="size-3 text-emerald-600" /> : <Copy className="size-3" />}
              <span>{copied ? "Đã chép" : `CK: ${artifact.order_code}`}</span>
            </Button>

            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-6 items-center gap-1 rounded-md border border-[#E4E7EC] bg-[#F9FAFB] px-2 text-[11px] font-medium text-[#344054] transition hover:border-[#A50064]/40 hover:bg-[#FDF2F8] hover:text-[#A50064]"
            >
              <ExternalLink className="size-3" />
              <span>Mở ảnh QR</span>
            </a>
          </div>
        </CardContent>
      </Card>

      {zoomed ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Mã VietQR đơn ${artifact.order_code}`}
          onClick={() => setZoomed(false)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/70 p-4 backdrop-blur-[1px]"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="relative w-full max-w-md rounded-2xl border border-[#E4E7EC] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between gap-2 pb-3">
              <div className="flex items-center gap-2">
                <QrCode className="size-5 text-[#A50064]" />
                <div>
                  <div className="text-sm font-bold text-[#101828]">
                    Quét mã VietQR · {artifact.order_code}
                  </div>
                  <div className="text-xs text-[#667085]">
                    Nội dung chuyển khoản:{" "}
                    <strong className="text-[#101828]">{artifact.order_code}</strong>
                  </div>
                </div>
              </div>
              <Button
                ref={closeBtnRef}
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setZoomed(false)}
                aria-label="Đóng"
                className="size-8 p-0 text-[#475467]"
              >
                <X className="size-4" />
              </Button>
            </div>

            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={safeUrl}
              alt={`VietQR ${artifact.order_code}`}
              className="mx-auto max-h-[65vh] w-full rounded-lg border border-[#EAECF0] object-contain p-1"
            />

            <div className="mt-3 flex items-center justify-between gap-2">
              <span className="text-lg font-bold text-[#A50064] tabular-nums">
                {artifact.amount.toLocaleString("vi-VN")}₫
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleCopyOrderCode}
                  className="gap-1.5 text-xs"
                >
                  {copied ? (
                    <Check className="size-3.5 text-emerald-600" />
                  ) : (
                    <Copy className="size-3.5" />
                  )}
                  <span>{copied ? "Đã chép mã" : "Chép nội dung CK"}</span>
                </Button>
                <a
                  href={safeUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#A50064] px-3 text-xs font-medium text-white transition hover:bg-[#8A0053]"
                >
                  <ExternalLink className="size-3.5" />
                  <span>Mở tab mới</span>
                </a>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}

function UserAttachmentImage({ url }: { url: string }) {
  const [zoomed, setZoomed] = useState(false);

  useEffect(() => {
    if (!zoomed) {
      return;
    }
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setZoomed(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [zoomed]);

  return (
    <>
      <button
        type="button"
        onClick={() => setZoomed(true)}
        className="mb-2 block overflow-hidden rounded-xl border border-white/25 bg-black/10 focus:outline-none focus:ring-2 focus:ring-white/60"
        title="Bấm để phóng to ảnh"
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url}
          alt="Ảnh đính kèm của khách hàng"
          className="max-h-56 w-auto max-w-full rounded-xl object-contain"
        />
      </button>

      {zoomed ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Ảnh đính kèm của khách hàng"
          onClick={() => setZoomed(false)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/75 p-4 backdrop-blur-[1px]"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="relative max-w-2xl rounded-2xl border border-[#E4E7EC] bg-white p-3 shadow-xl"
          >
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setZoomed(false)}
              aria-label="Đóng ảnh"
              className="absolute top-3 right-3 size-8 bg-white/90 p-0 text-[#475467] shadow-xs hover:bg-white"
            >
              <X className="size-4" />
            </Button>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={url}
              alt="Ảnh đính kèm của khách hàng"
              className="max-h-[80vh] w-full rounded-xl object-contain"
            />
          </div>
        </div>
      ) : null}
    </>
  );
}

interface ArtifactRendererProps {
  artifact: ChatArtifact;
  onQuickQuote: (sku: string, name: string, outOfStock: boolean) => void;
  disabled: boolean;
}

function ArtifactRenderer({ artifact, onQuickQuote, disabled }: ArtifactRendererProps) {
  if (artifact.type === "products") {
    return <ProductCards artifact={artifact} onQuickQuote={onQuickQuote} disabled={disabled} />;
  }
  if (artifact.type === "quote") {
    return <QuoteTable artifact={artifact} />;
  }
  return <QrBlock artifact={artifact} />;
}

interface MessageListProps {
  messages: ChatMessageItem[];
  isStreaming: boolean;
  onSelectPrompt: (prompt: string) => void;
  onRetryLast: () => void;
}

export function MessageList({
  messages,
  isStreaming,
  onSelectPrompt,
  onRetryLast,
}: MessageListProps) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isStreaming]);

  function handleQuickQuote(sku: string, name: string, outOfStock: boolean) {
    if (outOfStock) {
      onSelectPrompt(`Mẫu ${name} (${sku}) đang hết hàng, gợi ý giúp mình mẫu thay thế tương đương còn hàng nhé.`);
      return;
    }
    onSelectPrompt(`Báo giá giúp mình 1 ${name} (${sku}) và kiểm tra xem có đủ trả góp 0% không.`);
  }

  return (
    <main className="w-full min-w-0 flex-1 overflow-y-auto px-3 py-5 sm:px-6 sm:py-7">
      <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-col gap-6 pb-4">
        {messages.length === 0 ? (
          <section className="flex w-full min-w-0 flex-col gap-6 py-4 sm:py-8">
            <div className="flex flex-col items-center text-center">
              <Badge
                variant="outline"
                className="mb-3 max-w-full gap-1.5 rounded-full border-[#FBCFE8] bg-[#FDF2F8] px-3 py-1 text-xs font-medium text-[#A50064]"
              >
                <Sparkles className="size-3.5 shrink-0" />
                <span className="truncate">TechDesk Studio · MoMo AI Sales Concierge</span>
              </Badge>
              <h2 className="max-w-xl text-xl font-bold tracking-tight text-[#101828] sm:text-2xl">
                Tư vấn góc làm việc, báo giá trả góp 0% và bảo hành tức thì
              </h2>
              <p className="mt-2 max-w-lg text-[14px] leading-relaxed text-[#667085]">
                Tra cứu tồn kho 50 SKU theo thời gian thực qua GraphRAG, tính giá chính xác tại máy
                chủ và xuất thẻ sản phẩm trực quan.
              </p>
            </div>

            <div className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2">
              {WELCOME_SCENARIOS.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.title}
                    type="button"
                    disabled={isStreaming}
                    onClick={() => onSelectPrompt(item.prompt)}
                    className="group flex w-full min-w-0 flex-col items-start gap-2 rounded-2xl border border-[#E4E7EC] bg-white p-4 text-left shadow-[0_1px_2px_rgba(16,24,40,0.04)] transition-all hover:border-[#A50064]/45 hover:shadow-md focus-visible:ring-2 focus-visible:ring-[#A50064] focus-visible:outline-none disabled:opacity-50"
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="inline-flex size-8 items-center justify-center rounded-xl bg-[#FDF2F8] text-[#A50064] transition-colors group-hover:bg-[#A50064] group-hover:text-white">
                        <Icon className="size-4" />
                      </span>
                      <span className="rounded-full bg-[#F2F4F7] px-2.5 py-0.5 text-[11px] font-medium text-[#475467]">
                        {item.tag}
                      </span>
                    </div>
                    <div className="text-[14px] font-semibold text-[#101828]">{item.title}</div>
                    <p className="line-clamp-2 text-[12.5px] leading-relaxed text-[#667085]">
                      {item.prompt}
                    </p>
                  </button>
                );
              })}
            </div>
          </section>
        ) : null}

        {messages.map((msg, msgIndex) => {
          const isUser = msg.role === "user";
          const isLastMessage = msgIndex === messages.length - 1;

          if (isUser) {
            const safeImageUrl = msg.imageUrl ? resolveApiAssetUrl(msg.imageUrl) : "";
            return (
              <div key={msg.id} className="flex items-start justify-end gap-2.5">
                <div className="max-w-[84%] rounded-2xl rounded-tr-sm bg-[#A50064] px-4 py-2.5 text-[14.5px] leading-[1.6] text-white shadow-xs sm:max-w-[75%]">
                  {safeImageUrl ? <UserAttachmentImage url={safeImageUrl} /> : null}
                  {msg.text ? <p className="whitespace-pre-wrap">{msg.text}</p> : null}
                </div>
                <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-xl border border-[#E4E7EC] bg-white text-[#475467]">
                  <User className="size-4" />
                </div>
              </div>
            );
          }

          return (
            <div key={msg.id} className="flex items-start gap-3">
              <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#A50064] to-[#7A004B] text-white shadow-xs">
                <Bot className="size-4" />
              </div>

              <div className="flex min-w-0 flex-1 flex-col gap-3">
                <ToolChips tools={msg.tools} guardrail={msg.guardrail} />

                <div className="rounded-2xl rounded-tl-sm border border-[#E4E7EC] bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(16,24,40,0.04)] sm:px-5 sm:py-4">
                  {msg.text ? (
                    <MarkdownMessage content={msg.text} />
                  ) : isStreaming && isLastMessage ? (
                    <div className="flex flex-col gap-2 py-0.5">
                      <div className="flex items-center gap-2 text-[13px] font-medium text-[#667085]">
                        <span className="size-2 animate-pulse rounded-full bg-[#A50064]" />
                        <span>Đang tra cứu dữ liệu &amp; kiểm chứng phản hồi...</span>
                      </div>
                      <div className="h-3 w-3/4 animate-pulse rounded-full bg-[#F2F4F7]" />
                      <div className="h-3 w-1/2 animate-pulse rounded-full bg-[#F2F4F7]" />
                    </div>
                  ) : msg.error ? (
                    <p className="text-sm text-[#667085]">Không thể hoàn tất phản hồi cho lượt này.</p>
                  ) : null}

                  {msg.error ? (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                      <div className="flex items-center gap-2">
                        <AlertCircle className="size-4 shrink-0 text-rose-600" />
                        <span>{msg.error}</span>
                      </div>
                      {isLastMessage && !isStreaming ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={onRetryLast}
                          className="gap-1 border-rose-200 bg-white text-rose-700 hover:bg-rose-100"
                        >
                          <RotateCcw className="size-3" />
                          <span>Thử lại</span>
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                </div>

                {msg.artifacts?.map((artifact, idx) => (
                  <ArtifactRenderer
                    key={`${msg.id}-art-${idx}`}
                    artifact={artifact}
                    onQuickQuote={handleQuickQuote}
                    disabled={isStreaming}
                  />
                ))}
              </div>
            </div>
          );
        })}

        <div ref={bottomRef} />
      </div>
    </main>
  );
}
