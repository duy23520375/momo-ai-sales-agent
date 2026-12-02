"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeftRight,
  Bot,
  Building2,
  Calculator,
  Check,
  Keyboard,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  User,
  X,
} from "lucide-react";

import { ApprovalCard } from "@/components/chat/ApprovalCard";
import { MarkdownMessage } from "@/components/chat/MarkdownMessage";
import { OrderCard } from "@/components/chat/OrderCard";
import { ProductCards } from "@/components/chat/ProductCards";
import { QrBlock } from "@/components/chat/QrBlock";
import { QuoteTable } from "@/components/chat/QuoteTable";
import { TicketCard } from "@/components/chat/TicketCard";
import { ToolChips } from "@/components/chat/ToolChips";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { getApprovedCheckoutUpdates } from "@/lib/chat-approval-updates";
import { resolveApiAssetUrl } from "@/lib/sse";
import type { ChatArtifact, ChatMessageItem, ToolChipState } from "@/lib/types";

const RUNNING_STATUS_MESSAGES: Record<string, string> = {
  search_products: "Đang tìm sản phẩm phù hợp trong kho...",
  search_faq: "Đang xem chính sách bảo hành & đổi trả...",
  calculate_quote: "Đang tính báo giá & ưu đãi trả góp 0%...",
  create_order_with_qr: "Đang tạo đơn hàng & mã VietQR...",
  verify_payment_receipt: "Đang đối chiếu biên lai chuyển khoản...",
  verify_and_lookup_order: "Đang kiểm tra thông tin đơn hàng...",
  upsert_support_ticket: "Đang ghi nhận phiếu hỗ trợ bảo hành...",
  request_owner_approval: "Đang gửi yêu cầu ưu đãi tới chủ shop...",
};

const SYNTHESIS_STATUS_MESSAGES: Record<string, string> = {
  calculate_quote: "Đã tính xong giá — đang trình bày báo giá cho bạn...",
  search_products: "Đã chọn được thiết bị phù hợp — đang soạn tư vấn...",
  search_faq: "Đã tra xong chính sách — đang tổng hợp câu trả lời...",
  create_order_with_qr: "Đang hoàn tất thông tin đơn hàng...",
  verify_payment_receipt: "Đã kiểm tra biên lai — đang gửi kết quả...",
  verify_and_lookup_order: "Đã tra xong đơn hàng — đang phản hồi cho bạn...",
  upsert_support_ticket: "Đã tạo phiếu bảo hành — đang gửi thông tin...",
  request_owner_approval: "Đã gửi yêu cầu tới chủ shop — đang phản hồi...",
};

function getStreamingStatusText(
  tools: ToolChipState[] | undefined,
  hasUserImage: boolean
): string {
  if (!tools || tools.length === 0) {
    return hasUserImage ? "Đang xem ảnh đính kèm của bạn..." : "Đang tìm phương án phù hợp...";
  }
  const running = [...tools].reverse().find((t) => t.status === "running");
  if (running) {
    return RUNNING_STATUS_MESSAGES[running.name] ?? "Đang chuẩn bị thông tin hỗ trợ...";
  }
  const lastDone = [...tools]
    .reverse()
    .find((t) => t.status === "done" && t.name !== "save_customer_profile");
  if (lastDone) {
    return SYNTHESIS_STATUS_MESSAGES[lastDone.name] ?? "Đang soạn phản hồi cho bạn...";
  }
  return "Đang soạn phản hồi cho bạn...";
}

function isOrderConfirmationPrompt(msg: ChatMessageItem): boolean {
  if (msg.role !== "assistant" || !msg.text || msg.error || msg.proactive) {
    return false;
  }
  const hasTerminatedOrCreatedArt = (msg.artifacts ?? []).some(
    (a) => a.type === "order" || a.type === "qr" || a.type === "vietqr" || a.type === "approval"
  );
  if (hasTerminatedOrCreatedArt) {
    return false;
  }
  const hasPhoneOrAmount =
    /(?:\+?84|0)[\d\s.\-]{8,13}/.test(msg.text) ||
    /\d[\d.,]*\s*(?:₫|đ|vnđ|vnd)/i.test(msg.text);
  const asksConfirm =
    /(?:xác nhận|nhắn|gõ|trả lời|phản hồi)[^\n.!?]{0,90}(?:tạo đơn|lên đơn|đặt đơn|chốt đơn|đặt hàng|thông tin nhận hàng|thông tin giao hàng|"đồng ý"|'đồng ý'|đồng ý)|(?:đồng ý|xác nhận)\s+để\s+(?:em|shop|mình)\s+(?:tạo|lên|đặt|chốt)\s+đơn/i.test(
      msg.text
    );
  return hasPhoneOrAmount && asksConfirm;
}

const WELCOME_SCENARIOS = [
  {
    tag: "Tư vấn B2C",
    title: "Setup bàn phím không dây cho MacBook",
    prompt:
      "Mình dùng MacBook Air M2, cần tư vấn bàn phím cơ không dây gõ êm dưới 2 triệu và phụ kiện đi kèm.",
    icon: Keyboard,
  },
  {
    tag: "GraphRAG thay thế",
    title: "Sạc GaN CHG-002 hết hàng → gợi ý thay thế",
    prompt:
      "Củ sạc GaN CHG-002 còn hàng không shop? Nếu đang hết hàng thì gợi ý giúp mình mẫu sạc thay thế tương đương còn kho nhé.",
    icon: ArrowLeftRight,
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
    title: "Báo giá sỉ 12 bộ phím + chuột kèm VAT",
    prompt:
      "Công ty mình cần mua sỉ 12 bộ bàn phím cơ KB-001 và chuột công thái học MS-002 cho nhân viên mới, tính chiết khấu và xuất hóa đơn VAT giúp mình.",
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

function UserAttachmentImage({ url }: { url: string }) {
  const [zoomed, setZoomed] = useState(false);
  const triggerBtnRef = useRef<HTMLButtonElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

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
      } else if (e.key === "Tab") {
        e.preventDefault();
        closeBtnRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
      triggerEl?.focus();
    };
  }, [zoomed]);

  return (
    <>
      <button
        ref={triggerBtnRef}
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
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-[1px]"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="relative max-w-2xl rounded-2xl border border-[var(--line-strong)] bg-[var(--surface)] p-3 shadow-xl"
          >
            <Button
              ref={closeBtnRef}
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setZoomed(false)}
              aria-label="Đóng ảnh"
              className="absolute top-3 right-3 size-8 bg-[var(--surface)]/90 p-0 text-[var(--ink-dim)] shadow-xs hover:bg-[var(--surface)]"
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
  compact: boolean;
  onSelectPrompt: (prompt: string) => void;
  onQuickQuote: (sku: string, name: string, outOfStock: boolean) => void;
  onBundleQuote: (prompt: string) => void;
  onSimulatePayment?: (orderCode: string) => Promise<void>;
  disabled: boolean;
}

function ArtifactRenderer({
  artifact,
  compact,
  onSelectPrompt,
  onQuickQuote,
  onBundleQuote,
  onSimulatePayment,
  disabled,
}: ArtifactRendererProps) {
  if (artifact.type === "products") {
    return (
      <ProductCards
        artifact={artifact}
        compact={compact}
        onQuickQuote={onQuickQuote}
        onBundleQuote={onBundleQuote}
        disabled={disabled}
      />
    );
  }
  if (artifact.type === "quote") {
    return <QuoteTable artifact={artifact} onActionPrompt={onSelectPrompt} disabled={disabled} />;
  }
  if (artifact.type === "qr" || artifact.type === "vietqr") {
    return <QrBlock artifact={artifact} onSimulatePayment={onSimulatePayment} />;
  }
  if (artifact.type === "order") {
    return <OrderCard artifact={artifact} />;
  }
  if (artifact.type === "ticket") {
    return <TicketCard artifact={artifact} />;
  }
  if (artifact.type === "approval") {
    return <ApprovalCard artifact={artifact} />;
  }
  return null;
}

interface MessageListProps {
  /** Dạng thu gọn cho khung chat nổi trên cửa hàng (không phải landmark <main>). */
  compact?: boolean;
  /** Bật chi tiết kỹ thuật (Guardrail, lỗi tool) cho chế độ Arena (Xem Đôi). */
  showTechnicalTrace?: boolean;
  messages: ChatMessageItem[];
  isStreaming: boolean;
  onSelectPrompt: (prompt: string) => void;
  onPrefillInput?: (text: string) => void;
  onRetryLast: () => void;
  onSimulatePayment?: (orderCode: string) => Promise<void>;
}

export function MessageList({
  compact = false,
  showTechnicalTrace = false,
  messages,
  isStreaming,
  onSelectPrompt,
  onPrefillInput,
  onRetryLast,
  onSimulatePayment,
}: MessageListProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const checkoutUpdates = useMemo(() => getApprovedCheckoutUpdates(messages), [messages]);

  // Chỉ cuộn khung tin nhắn, không kéo cả trang (quan trọng khi nằm trong khung chat nổi).
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) {
      return;
    }
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: el.scrollHeight, behavior: reduce ? "auto" : "smooth" });
  }, [messages, isStreaming]);

  function handleQuickQuote(sku: string, name: string, outOfStock: boolean) {
    if (outOfStock) {
      onSelectPrompt(
        `Mẫu ${name} (${sku}) đang hết hàng, gợi ý giúp mình mẫu thay thế tương đương còn hàng nhé.`
      );
      return;
    }
    onSelectPrompt(`Báo giá giúp mình 1 ${name} (${sku}) và kiểm tra xem có đủ trả góp 0% không.`);
  }

  return (
    <div
      ref={scrollRef}
      role={compact ? undefined : "main"}
      className={
        compact
          ? "w-full min-w-0 flex-1 overflow-y-auto overscroll-contain px-3.5 py-4"
          : "w-full min-w-0 flex-1 overflow-y-auto px-3 py-5 sm:px-6 sm:py-7"
      }
    >
      <div
        className={`@container mx-auto flex w-full max-w-3xl min-w-0 flex-col pb-4 ${
          compact ? "gap-4" : "gap-6"
        }`}
      >
        {messages.length === 0 ? (
          <section className="flex w-full min-w-0 flex-col gap-6 py-4 @lg:py-8">
            <div className="flex flex-col items-center text-center">
              <Badge
                variant="outline"
                className="mb-3 max-w-full gap-1.5 rounded-full border-[var(--plum-border)] bg-[var(--plum-soft)] px-3 py-1 text-xs font-medium text-[var(--plum)]"
              >
                <Sparkles className="size-3.5 shrink-0" />
                <span className="truncate">Trợ lý mua sắm TechDesk</span>
              </Badge>
              <h2 className="font-display max-w-xl text-lg font-bold tracking-tight text-[var(--ink)] @lg:text-2xl">
                Tư vấn góc làm việc, báo giá trả góp 0% và bảo hành tức thì
              </h2>
              <p className="mt-2 max-w-lg text-[14px] leading-relaxed text-[var(--ink-dim)]">
                Hỏi về sản phẩm, độ tương thích với máy bạn, giá sỉ hay đơn hàng — trợ lý trả lời
                bằng tồn kho và giá thật của cửa hàng.
              </p>
            </div>

            <div className="grid w-full grid-cols-1 gap-3 @lg:grid-cols-2">
              {WELCOME_SCENARIOS.map((item, idx) => {
                const Icon = item.icon;
                const spanFull = WELCOME_SCENARIOS.length % 2 === 1 && idx === WELCOME_SCENARIOS.length - 1;
                return (
                  <button
                    key={item.title}
                    type="button"
                    disabled={isStreaming}
                    onClick={() => onSelectPrompt(item.prompt)}
                    className={`group flex w-full min-w-0 flex-col items-start gap-2 rounded-2xl border border-[var(--line-strong)] bg-[var(--surface)] p-4 text-left shadow-[0_1px_2px_rgba(16,24,40,0.04)] transition-all hover:border-[var(--plum)]/45 hover:shadow-md focus-visible:ring-2 focus-visible:ring-[var(--plum)] focus-visible:outline-none disabled:opacity-50 ${
                      spanFull ? "@lg:col-span-2" : ""
                    }`}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="inline-flex size-8 items-center justify-center rounded-xl bg-[var(--plum-soft)] text-[var(--plum)] transition-colors group-hover:bg-[var(--plum)] group-hover:text-white">
                        <Icon className="size-4" />
                      </span>
                      <span className="rounded-full bg-[var(--surface-warm)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--ink-dim)]">
                        {item.tag}
                      </span>
                    </div>
                    <div className="text-[14px] font-semibold text-[var(--ink)]">{item.title}</div>
                    <p className="line-clamp-2 text-[12.5px] leading-relaxed text-[var(--ink-dim)]">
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
          const updatedOrder = checkoutUpdates.get(msg.id);
          const payable =
            updatedOrder?.payment_status === "pending" &&
            updatedOrder.order_status !== "cancelled" &&
            updatedOrder.order_status !== "refund_approved";

          if (isUser) {
            const safeImageUrl = msg.imageUrl ? resolveApiAssetUrl(msg.imageUrl) : "";
            return (
              <div key={msg.id} className="flex items-start justify-end gap-2.5">
                <div className="max-w-[84%] break-words rounded-2xl rounded-tr-sm bg-[var(--plum)] px-4 py-2.5 text-[14.5px] leading-[1.6] text-white shadow-xs @lg:max-w-[75%]">
                  {safeImageUrl ? <UserAttachmentImage url={safeImageUrl} /> : null}
                  {msg.text ? <p className="whitespace-pre-wrap">{msg.text}</p> : null}
                </div>
                <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-xl border border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink-dim)]">
                  <User className="size-4" />
                </div>
              </div>
            );
          }

          const prevMsg = msgIndex > 0 ? messages[msgIndex - 1] : undefined;
          const prevHasImage = Boolean(prevMsg?.role === "user" && prevMsg.imageUrl);

          return (
            <div key={msg.id} className="flex items-start gap-2.5 @lg:gap-3">
              <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--plum)] to-[var(--plum-hover)] text-white shadow-xs">
                <Bot className="size-4" />
              </div>

              <div className="flex min-w-0 flex-1 flex-col gap-3">
                {msg.proactive ? (
                  <span className="inline-flex w-fit items-center gap-1.5 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--plum)]">
                    <span className="size-1.5 rounded-full bg-[var(--plum)]" aria-hidden="true" />
                    Cập nhật từ chủ shop
                  </span>
                ) : null}
                {updatedOrder ? (
                  <div className="rounded-xl border border-[var(--line)] bg-[var(--surface-warm)] px-3 py-2 text-xs text-[var(--ink-dim)]">
                    <p className="font-semibold">Nội dung bên dưới ghi lại giá lúc tạo đơn</p>
                    {typeof updatedOrder.total === "number" ? (
                      <p className="mt-1 text-sm font-semibold text-[var(--ink)]">
                        {payable ? "Số tiền cần thanh toán hiện tại" : "Tổng đơn hiện tại"}{" · "}
                        {updatedOrder.total.toLocaleString("vi-VN")}₫
                      </p>
                    ) : null}
                  </div>
                ) : null}
                <ToolChips
                  tools={msg.tools}
                  guardrail={msg.guardrail}
                  technical={showTechnicalTrace}
                />

                <div className="min-w-0 break-words rounded-2xl rounded-tl-sm border border-[var(--line-strong)] bg-[var(--surface)] px-4 py-3.5 shadow-[0_1px_2px_rgba(16,24,40,0.04)] @lg:px-5 @lg:py-4">
                  {msg.text ? (
                    <>
                      <MarkdownMessage content={msg.text} />
                      {isLastMessage && !isStreaming && isOrderConfirmationPrompt(msg) ? (
                        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--line)] pt-3">
                          <button
                            type="button"
                            onClick={() => onSelectPrompt("Đồng ý chốt đơn")}
                            className="press inline-flex min-h-9 items-center gap-1.5 rounded-full bg-[var(--plum)] px-4 text-xs font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                          >
                            <Check className="size-3.5 shrink-0" aria-hidden="true" />
                            Đồng ý chốt đơn
                          </button>
                          {onPrefillInput ? (
                            <button
                              type="button"
                              onClick={() => onPrefillInput("Mình muốn đổi thông tin nhận hàng: ")}
                              className="press inline-flex min-h-9 items-center rounded-full border border-[var(--line-strong)] bg-[var(--surface-warm)] px-3.5 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                            >
                              Đổi thông tin nhận hàng
                            </button>
                          ) : null}
                        </div>
                      ) : null}
                    </>
                  ) : isStreaming && isLastMessage ? (
                    <div className="flex flex-col gap-2 py-0.5" role="status" aria-live="polite">
                      <div className="flex items-center gap-2 text-[13px] font-medium text-[var(--ink-dim)]">
                        <span className="size-2 animate-pulse rounded-full bg-[var(--plum)]" />
                        <span>{getStreamingStatusText(msg.tools, prevHasImage)}</span>
                      </div>
                      <div className="h-3 w-3/4 animate-pulse rounded-full bg-[var(--surface-warm)]" />
                      <div className="h-3 w-1/2 animate-pulse rounded-full bg-[var(--surface-warm)]" />
                    </div>
                  ) : msg.error ? (
                    <p className="text-sm text-[var(--ink-dim)]">
                      Không thể hoàn tất phản hồi cho lượt này.
                    </p>
                  ) : null}

                  {msg.error ? (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                      <div className="flex min-w-0 items-center gap-2">
                        <AlertCircle className="size-4 shrink-0 text-rose-600" />
                        <span className="break-words">{msg.error}</span>
                      </div>
                      {isLastMessage && !isStreaming ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={onRetryLast}
                          className="shrink-0 gap-1 border-rose-200 bg-[var(--surface)] text-rose-700 hover:bg-rose-100"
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
                    compact={compact}
                    onSelectPrompt={onSelectPrompt}
                    onQuickQuote={handleQuickQuote}
                    onBundleQuote={onSelectPrompt}
                    onSimulatePayment={onSimulatePayment}
                    disabled={isStreaming}
                  />
                ))}
              </div>
            </div>
          );
        })}

      </div>
    </div>
  );
}
