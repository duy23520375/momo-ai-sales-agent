"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Drawer } from "@base-ui/react/drawer";
import { Bot, Minus, Package, Plus, Trash2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import { chatHref, formatVnd } from "@/lib/catalog";
import { cn } from "@/lib/utils";

import { useChatWidget } from "./chat-widget";
import { shortlist, shortlistPrompt, useShortlist } from "./shortlist";
import { DeskMap, WholesaleProgress } from "./ShortlistInsights";
import { isWideDesktopViewport, useWideDesktopViewport } from "./store-autopilot";

function ShortlistThumb({ src, sku, alt }: { src: string; sku: string; alt: string }) {
  const skuFallback = `/products/${sku}.webp`;
  const [stage, setStage] = useState<"primary" | "fallback" | "failed">("primary");
  const activeSrc =
    stage === "primary" ? src || skuFallback : stage === "fallback" ? skuFallback : null;

  return (
    <div className="flex h-[62px] w-20 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-[var(--surface-warm)]">
      {activeSrc ? (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img
          src={activeSrc}
          alt={alt}
          width={80}
          height={62}
          loading="eager"
          onError={() =>
            setStage((prev) =>
              prev === "primary" && activeSrc !== skuFallback ? "fallback" : "failed"
            )
          }
          className="size-full object-cover"
        />
      ) : (
        <Package className="size-6 text-[var(--ink-faint)]" aria-hidden="true" />
      )}
    </div>
  );
}

export function ShortlistDrawer({
  onSubmitPrompt,
  isBusy = false,
}: {
  /** Khi đang đứng sẵn ở trang /chat, truyền hàm gửi trực tiếp vào phiên hiện tại. */
  onSubmitPrompt?: (prompt: string) => void;
  /** Khóa nút gửi khi phiên chat đang stream dở. */
  isBusy?: boolean;
} = {}) {
  const { items, open } = useShortlist();
  const { open: chatOpen } = useChatWidget();
  const wideDesktop = useWideDesktopViewport();
  const sideBySide = open && chatOpen && wideDesktop;
  const [confirmClear, setConfirmClear] = useState(false);
  const clearTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prompt = shortlistPrompt(items);

  useEffect(() => {
    return () => {
      if (clearTimerRef.current) {
        clearTimeout(clearTimerRef.current);
      }
    };
  }, []);

  function handleClearClick() {
    if (!confirmClear) {
      setConfirmClear(true);
      if (clearTimerRef.current) {
        clearTimeout(clearTimerRef.current);
      }
      clearTimerRef.current = setTimeout(() => setConfirmClear(false), 3000);
      return;
    }
    if (clearTimerRef.current) {
      clearTimeout(clearTimerRef.current);
    }
    setConfirmClear(false);
    shortlist.clear();
  }

  return (
    <Drawer.Root
      swipeDirection="right"
      open={open}
      modal={!sideBySide}
      disablePointerDismissal={sideBySide}
      onOpenChange={(next) => {
        if (!next) {
          setConfirmClear(false);
        }
        shortlist.setOpen(next);
      }}
    >
      <Drawer.Portal>
        <Drawer.Backdrop
          className={cn(
            "fixed inset-0 z-50 min-h-dvh bg-black/40 opacity-[calc(1-var(--drawer-swipe-progress))] backdrop-blur-[2px] transition-opacity duration-[360ms] ease-[var(--ease-drawer)] data-ending-style:opacity-0 data-starting-style:opacity-0 data-swiping:duration-0",
            sideBySide && "pointer-events-none opacity-0"
          )}
        />
        <Drawer.Viewport
          className={cn(
            "fixed inset-0 z-50 flex items-stretch justify-end",
            sideBySide && "pointer-events-none"
          )}
        >
          <Drawer.Popup className="store pointer-events-auto flex h-full w-[26rem] max-w-[100vw] flex-col overflow-hidden border-l border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] shadow-2xl outline-none [transform:translateX(var(--drawer-swipe-movement-x))] transition-transform duration-[360ms] ease-[var(--ease-drawer)] overscroll-contain data-ending-style:[transform:translateX(100%)] data-starting-style:[transform:translateX(100%)] data-swiping:select-none">
            <div className="flex items-start justify-between gap-3 border-b border-[var(--line)] bg-[rgb(var(--tint)/0.05)] p-5">
              <div>
                <Drawer.Title className="font-display text-xl font-bold text-[var(--ink)]">
                  Danh sách báo giá
                </Drawer.Title>
                <Drawer.Description className="mt-1 text-[13.5px] leading-relaxed text-[var(--ink-dim)]">
                  Gom sản phẩm bạn quan tâm — Trợ lý AI sẽ tính chuẩn tổng tiền, chiết khấu sỉ và kỳ trả góp 0%.
                </Drawer.Description>
              </div>
              <Drawer.Close
                aria-label="Đóng danh sách"
                className="press flex size-9 shrink-0 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink-dim)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
              >
                <X className="size-4" aria-hidden="true" />
              </Drawer.Close>
            </div>

            <Drawer.Content className="flex min-h-0 flex-1 flex-col">
              {items.length === 0 ? (
                <div className="flex flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
                  <div className="flex size-14 items-center justify-center rounded-2xl border border-[var(--plum-border)] bg-[var(--plum-soft)]">
                    <Plus className="size-6 text-[var(--plum)]" aria-hidden="true" />
                  </div>
                  <p className="max-w-xs text-sm leading-relaxed text-[var(--ink-dim)]">
                    Danh sách đang trống. Bấm nút <span className="font-semibold text-[var(--ink)]">+</span> trên thẻ
                    sản phẩm để gom món cần tư vấn &amp; báo giá.
                  </p>
                  <Link
                    href="/san-pham"
                    onClick={() => shortlist.setOpen(false)}
                    className="press rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-5 py-2.5 text-sm font-semibold text-[var(--ink)] hover:bg-[var(--surface-warm)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                  >
                    Khám phá sản phẩm
                  </Link>
                </div>
              ) : (
                <div className="flex-1 space-y-3 overflow-y-auto p-5">
                <WholesaleProgress items={items} />
                <ul className="space-y-2.5">
                  <AnimatePresence mode="popLayout" initial={false}>
                    {items.map((it) => (
                      <motion.li
                        key={it.sku}
                        layout="position"
                        initial={{ opacity: 0, x: 18 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0, x: 28, transition: { duration: 0.16 } }}
                        transition={{ duration: 0.24, ease: [0.23, 1, 0.32, 1] }}
                        className="flex gap-3 rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-3 shadow-[0_1px_2px_rgb(0_0_0/0.6)]"
                      >
                        <ShortlistThumb src={it.image} sku={it.sku} alt={it.name} />
                        <div className="min-w-0 flex-1">
                          <Link
                            href={`/san-pham/${encodeURIComponent(it.sku)}`}
                            onClick={() => shortlist.setOpen(false)}
                            className="line-clamp-2 rounded text-sm leading-snug font-semibold text-[var(--ink)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                          >
                            {it.name}
                          </Link>
                          <p className="mt-0.5 text-xs text-[var(--ink-dim)] tabular-nums">
                            <span translate="no" className="font-mono font-medium text-[var(--ink-faint)]">
                              {it.sku}
                            </span>{" "}
                            · {formatVnd(it.price)} / món
                          </p>
                          <div className="mt-2 flex items-center justify-between">
                            <div className="flex items-center rounded-full border border-[var(--line)] bg-[var(--paper)]">
                              <button
                                type="button"
                                aria-label={`Giảm số lượng ${it.name}`}
                                onClick={() =>
                                  it.qty > 1
                                    ? shortlist.setQty(it.sku, it.qty - 1)
                                    : shortlist.remove(it.sku)
                                }
                                className="flex size-7 items-center justify-center rounded-full text-[var(--ink-dim)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                              >
                                <Minus className="size-3.5" aria-hidden="true" />
                              </button>
                              <span
                                className="w-7 text-center text-sm font-semibold tabular-nums text-[var(--ink)]"
                                aria-live="polite"
                              >
                                {it.qty}
                              </span>
                              <button
                                type="button"
                                aria-label={`Tăng số lượng ${it.name}`}
                                onClick={() => shortlist.setQty(it.sku, it.qty + 1)}
                                className="flex size-7 items-center justify-center rounded-full text-[var(--ink-dim)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                              >
                                <Plus className="size-3.5" aria-hidden="true" />
                              </button>
                            </div>
                            <button
                              type="button"
                              aria-label={`Bỏ ${it.name} khỏi danh sách`}
                              onClick={() => shortlist.remove(it.sku)}
                              className="flex size-8 items-center justify-center rounded-full text-[var(--ink-faint)] transition-colors hover:bg-rose-50 hover:text-rose-600 focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                            >
                              <Trash2 className="size-4" aria-hidden="true" />
                            </button>
                          </div>
                        </div>
                      </motion.li>
                    ))}
                  </AnimatePresence>
                </ul>
                <DeskMap items={items} onAskMissing={onSubmitPrompt} />
                </div>
              )}

              {items.length > 0 ? (
                <div className="space-y-2.5 border-t border-[var(--line)] bg-[rgb(var(--tint)/0.05)] p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom,0px))]">
                  <p className="text-xs leading-relaxed text-[var(--ink-dim)]">
                    Tổng thanh toán, chiết khấu mua sỉ (từ 10 sản phẩm) và kỳ trả góp 0% (3 hoặc 6 tháng) được tính chính xác tại máy chủ khi gửi cho AI.
                  </p>
                  {onSubmitPrompt ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        shortlist.setOpen(false);
                        onSubmitPrompt(prompt);
                      }}
                      className="press flex h-12 w-full items-center justify-center gap-2 rounded-full bg-[var(--plum)] text-sm font-semibold text-white shadow-[0_12px_28px_-12px_rgb(165_0_100/0.6)] hover:bg-[var(--plum-hover)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                    >
                      <Bot className="size-4" aria-hidden="true" />
                      {isBusy ? "Đang chờ phản hồi hiện tại…" : "Gửi danh sách này vào khung chat"}
                    </button>
                  ) : (
                    <Link
                      href={chatHref(prompt)}
                      onClick={() => {
                        if (!isWideDesktopViewport()) {
                          shortlist.setOpen(false);
                        }
                      }}
                      className="press flex h-12 w-full items-center justify-center gap-2 rounded-full bg-[var(--plum)] text-sm font-semibold text-white shadow-[0_12px_28px_-12px_rgb(165_0_100/0.6)] hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                    >
                      <Bot className="size-4" aria-hidden="true" />
                      Nhờ AI báo giá &amp; đặt hàng
                    </Link>
                  )}
                  <button
                    type="button"
                    onClick={handleClearClick}
                    className="w-full rounded-full py-1.5 text-xs font-medium text-[var(--ink-faint)] transition-colors hover:text-rose-700 focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                  >
                    {confirmClear ? "Bấm lần nữa để xác nhận xóa hết" : "Xóa toàn bộ danh sách"}
                  </button>
                </div>
              ) : null}
            </Drawer.Content>
          </Drawer.Popup>
        </Drawer.Viewport>
      </Drawer.Portal>
    </Drawer.Root>
  );
}
