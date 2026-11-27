"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Bot, Maximize2, Minus, RotateCcw, ScanSearch } from "lucide-react";
import {
  AnimatePresence,
  motion,
  useMotionValueEvent,
  useScroll,
} from "motion/react";

import { AiInspector } from "@/components/chat/AiInspector";
import { Composer } from "@/components/chat/Composer";
import { DemoCodeForm } from "@/components/chat/DemoCodeForm";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { MessageList } from "@/components/chat/MessageList";
import { useChatSession } from "@/components/chat/use-chat-session";

import { chatWidget, useChatWidget } from "./chat-widget";
import { useShortlist } from "./shortlist";
import { useReducedMotionSafe } from "./Reveal";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

/* Khung chat "nở" ra từ đúng vị trí viên thuốc nút mở ở góc phải dưới (clip-path, chạy trên GPU). */
const PANEL_VARIANTS = {
  closed: (reduce: boolean) => ({
    opacity: 0,
    clipPath: reduce ? "inset(0% 0% 0% 0% round 24px)" : "inset(90% 0% 0% 58% round 28px)",
    transition: { duration: reduce ? 0.12 : 0.2, ease: EASE_OUT },
    transitionEnd: { visibility: "hidden" as const },
  }),
  open: (reduce: boolean) => ({
    opacity: 1,
    visibility: "visible" as const,
    clipPath: "inset(0% 0% 0% 0% round 24px)",
    transition: { duration: reduce ? 0.12 : 0.42, ease: EASE_OUT },
  }),
};

function ChatPanel({ open }: { open: boolean }) {
  const reduce = useReducedMotionSafe();
  const { nonce } = useChatWidget();
  const panelRef = useRef<HTMLDivElement>(null);
  const chat = useChatSession({ getInitialPrompt: () => chatWidget.takePending() ?? "" });
  const session = useAuth();
  const [inspecting, setInspecting] = useState(false);
  const inspectingRef = useRef(false);
  useEffect(() => {
    inspectingRef.current = inspecting;
  }, [inspecting]);
  const { isStreaming, hydrated, sendPrompt, sendSample, sendFile, attachFile, selectSample, setInput } =
    chat;

  // Câu hỏi / ảnh mẫu / file mới từ cửa hàng: chỉ lấy khỏi hàng đợi SAU khi phiên chat đã hydrate.
  // Mount lần đầu (kể cả 2 lượt effect của StrictMode) chưa đụng tới hàng đợi nên không mất yêu cầu,
  // và lượt gửi luôn dùng session_id đã được xoay (nếu phiên cũ bị 403).
  useEffect(() => {
    if (!hydrated) {
      return;
    }
    const sample = chatWidget.takePendingSample();
    if (sample) {
      if (isStreaming) {
        selectSample(sample.sampleRef, sample.label, sample.prompt);
      } else {
        sendSample(sample.sampleRef, sample.prompt);
      }
      return;
    }
    const uploaded = chatWidget.takePendingFile();
    if (uploaded) {
      if (uploaded.autoSend && !isStreaming) {
        void sendFile(uploaded.file, uploaded.prompt);
        return;
      }
      if (uploaded.prompt) {
        setInput(uploaded.prompt);
      }
      void attachFile(uploaded.file);
      return;
    }
    const text = chatWidget.takePending();
    if (!text) {
      return;
    }
    if (isStreaming) {
      setInput(text);
    } else {
      sendPrompt(text);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- chỉ phản ứng khi có yêu cầu mới từ cửa hàng
  }, [nonce, hydrated]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const focusTimer = window.setTimeout(() => {
      panelRef.current?.querySelector<HTMLTextAreaElement>("textarea")?.focus({ preventScroll: true });
    }, 120);
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") {
        return;
      }
      // Escape đóng lớp AI Inspector trước, lần sau mới thu nhỏ khung chat.
      if (inspectingRef.current) {
        setInspecting(false);
        return;
      }
      chatWidget.close();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <motion.div
      ref={panelRef}
      role="dialog"
      aria-label="Trợ lý mua sắm TechDesk"
      aria-hidden={!open}
      inert={!open}
      custom={reduce}
      variants={PANEL_VARIANTS}
      initial="closed"
      animate={open ? "open" : "closed"}
      className="fixed inset-0 z-[65] flex flex-col overflow-hidden bg-[var(--surface)] text-[var(--ink)] shadow-[0_40px_100px_-30px_rgb(40_20_90/0.55)] sm:inset-auto sm:right-6 sm:bottom-6 sm:h-[min(42rem,calc(100dvh-7rem))] sm:w-[25.5rem] sm:rounded-[24px] sm:border sm:border-[var(--line-strong)]"
    >
      {/* Dải sáng mảnh trên đầu khung, đồng bộ thanh tiến trình cuộn của header */}
      <div
        aria-hidden="true"
        className="h-[2px] w-full shrink-0 bg-gradient-to-r from-[var(--neon-pink)] via-[var(--neon-violet)] to-[var(--neon-cyan)]"
      />
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--line)] px-3.5 py-3 pt-[max(0.75rem,env(safe-area-inset-top))] sm:pt-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="relative flex size-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[var(--plum)] to-[var(--carbon)] text-white">
            <Bot className="size-[18px]" aria-hidden="true" />
            <span className="absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full border-2 border-[var(--surface)] bg-emerald-400" />
          </span>
          <div className="min-w-0">
            <p className="font-display truncate text-[15px] font-bold tracking-tight">Trợ lý TechDesk</p>
            <p className="truncate text-xs text-[var(--ink-dim)]">
              {isStreaming
                ? "Đang soạn câu trả lời…"
                : session.status === "authed"
                  ? `Đang hỗ trợ ${session.customer.name}`
                  : "Thường trả lời trong vài giây"}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={() => setInspecting((v) => !v)}
            aria-pressed={inspecting}
            aria-label="AI Inspector: xem Agent đã làm gì"
            title="AI Inspector"
            className={cn(
              "press tap-target flex size-9 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-[var(--plum)]",
              inspecting
                ? "bg-[var(--plum-soft)] text-[var(--plum)]"
                : "text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)]"
            )}
          >
            <ScanSearch className="size-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={chat.resetSession}
            aria-label="Bắt đầu cuộc trò chuyện mới"
            title="Cuộc trò chuyện mới"
            className="press tap-target flex size-9 items-center justify-center rounded-full text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
          >
            <RotateCcw className="size-4" aria-hidden="true" />
          </button>
          <Link
            href="/chat"
            data-full-chat=""
            onClick={() => chatWidget.close()}
            aria-label="Mở toàn màn hình"
            title="Mở toàn màn hình"
            className="press tap-target hidden size-9 items-center justify-center rounded-full text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:flex"
          >
            <Maximize2 className="size-4" aria-hidden="true" />
          </Link>
          <button
            type="button"
            onClick={() => {
              setInspecting(false);
              chatWidget.close();
            }}
            aria-label="Thu nhỏ khung chat"
            title="Thu nhỏ"
            className="press tap-target flex size-9 items-center justify-center rounded-full text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
          >
            <Minus className="size-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="relative flex min-h-0 flex-1 flex-col">
        <MessageList
          compact
          messages={chat.messages}
          isStreaming={isStreaming}
          onSelectPrompt={sendPrompt}
          onRetryLast={chat.retryLast}
          onSimulatePayment={chat.simulateOrderPayment}
        />
        {inspecting ? (
          <AiInspector messages={chat.messages} onClose={() => setInspecting(false)} />
        ) : null}
      </div>

      <div className="shrink-0 pb-[env(safe-area-inset-bottom)]">
        {chat.needsDemoCode ? (
          <DemoCodeForm
            error={chat.demoAccessError}
            onSubmit={chat.submitDemoCode}
            className="px-3 pt-2"
          />
        ) : null}
        <Composer
          compact
          value={chat.input}
          onChange={setInput}
          onSubmit={chat.submitComposer}
          onStop={isStreaming ? chat.stopStream : undefined}
          onQuickSend={sendPrompt}
          showQuickChips={chat.messages.length > 0}
          disabled={isStreaming || chat.needsDemoCode}
          attachment={chat.attachment}
          onAttachFile={chat.attachFile}
          onRemoveAttachment={chat.removeAttachment}
          onSelectSample={chat.selectSample}
        />
      </div>
    </motion.div>
  );
}

/**
 * Nút "Hỏi trợ lý" nổi góc phải dưới + khung chat thu gọn.
 * Mọi liên kết tới /chat trên cửa hàng (nút Hỏi AI, thẻ sản phẩm, báo giá…) được chặn lại
 * và mở khung chat ngay tại trang, câu hỏi ?q= được gửi luôn. Ctrl/Cmd+click vẫn mở tab mới.
 */
function ChatWidgetInner() {
  const pathname = usePathname();
  const reduce = useReducedMotionSafe();
  const { open, mounted } = useChatWidget();
  const { open: listOpen } = useShortlist();
  const { scrollY } = useScroll();
  const [pastHero, setPastHero] = useState(false);

  useMotionValueEvent(scrollY, "change", (y) => {
    const next = y > 340;
    if (next !== pastHero) {
      setPastHero(next);
    }
  });

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
        return;
      }
      const anchor = (e.target as Element | null)?.closest?.("a[href]");
      if (
        !(anchor instanceof HTMLAnchorElement) ||
        anchor.hasAttribute("data-full-chat") ||
        anchor.target === "_blank"
      ) {
        return;
      }
      const url = new URL(anchor.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname !== "/chat") {
        return;
      }
      e.preventDefault();
      chatWidget.open(url.searchParams.get("q") ?? undefined);
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, []);

  // Mở ngăn kéo báo giá thì thu khung chat lại (cả hai cùng chiếm cạnh phải).
  useEffect(() => {
    if (listOpen) {
      chatWidget.close();
    }
  }, [listOpen]);

  // Trang đăng nhập/đăng ký: ẩn nút nổi để không đè lên nút gửi form trên mobile.
  const onAuthPage = pathname === "/dang-nhap" || pathname === "/dang-ky";
  const showLauncher =
    !open && !listOpen && !onAuthPage && (pathname !== "/" || pastHero);

  return (
    <>
      <AnimatePresence>
        {showLauncher ? (
          <motion.div
            initial={{ opacity: 0, y: reduce ? 0 : 14, scale: reduce ? 1 : 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: reduce ? 0 : 10, scale: reduce ? 1 : 0.96 }}
            transition={{ duration: 0.22, ease: EASE_OUT }}
            className="fixed right-4 bottom-[calc(1rem+env(safe-area-inset-bottom,0px))] z-30 sm:right-6 sm:bottom-6"
          >
            <button
              type="button"
              onClick={() => chatWidget.open()}
              aria-label="Mở trợ lý mua sắm"
              aria-haspopup="dialog"
              className="press group relative flex h-12 items-center gap-2 rounded-full border border-white/12 bg-[var(--carbon)] pr-4 pl-2 text-white shadow-[0_18px_38px_-12px_rgb(40_20_90/0.6)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--plum)]"
            >
              <span className="relative flex size-8 items-center justify-center rounded-full bg-[var(--plum)]">
                <span aria-hidden="true" className="pulse-ring absolute inset-0 rounded-full bg-[var(--plum)]" />
                <Bot className="relative size-4 text-white" aria-hidden="true" />
                <span
                  aria-hidden="true"
                  className="absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full border-2 border-[var(--carbon)] bg-emerald-400"
                />
              </span>
              <span className="text-[13px] font-semibold tracking-tight">Hỏi trợ lý</span>
            </button>
          </motion.div>
        ) : null}
      </AnimatePresence>

      {mounted ? <ChatPanel open={open} /> : null}
    </>
  );
}

export function ChatWidget() {
  return (
    <Suspense fallback={null}>
      <ChatWidgetInner />
    </Suspense>
  );
}
