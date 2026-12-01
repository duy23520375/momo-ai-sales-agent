"use client";

import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Bot } from "lucide-react";
import {
  AnimatePresence,
  motion,
  useMotionValueEvent,
  useScroll,
} from "motion/react";

import { chatWidget, useChatWidget } from "./chat-widget";
import { useShortlist } from "./shortlist";
import { useWideDesktopViewport } from "./store-autopilot";
import { useReducedMotionSafe } from "./Reveal";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

const LazyChatPanel = dynamic(
  () => import("./ChatPanel").then((m) => m.ChatPanel),
  { ssr: false }
);

/**
 * Nút "Hỏi trợ lý" nổi góc phải dưới + khung chat thu gọn (code-split, chỉ tải khi khách bấm mở).
 * Mọi liên kết tới /chat trên cửa hàng (nút Hỏi AI, thẻ sản phẩm, báo giá…) được chặn lại
 * và mở khung chat ngay tại trang, câu hỏi ?q= được gửi luôn. Ctrl/Cmd+click vẫn mở tab mới.
 */
function ChatWidgetInner() {
  const pathname = usePathname();
  const reduce = useReducedMotionSafe();
  const { open, mounted } = useChatWidget();
  const { open: listOpen } = useShortlist();
  const wideDesktop = useWideDesktopViewport();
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

  // Trên màn hẹp (< 1280px), mở ngăn kéo báo giá sẽ thu khung chat để không đè nhau; màn lớn đứng song song.
  useEffect(() => {
    if (listOpen && !wideDesktop) {
      chatWidget.close();
    }
  }, [listOpen, wideDesktop]);

  // Trang đăng nhập/đăng ký: ẩn nút nổi để không đè lên nút gửi form trên mobile.
  const onAuthPage = pathname === "/dang-nhap" || pathname === "/dang-ky";
  const showLauncher =
    !open && (!listOpen || wideDesktop) && !onAuthPage && (pathname !== "/" || pastHero);

  return (
    <>
      <AnimatePresence>
        {showLauncher ? (
          <motion.div
            initial={{ opacity: 0, y: reduce ? 0 : 14, scale: reduce ? 1 : 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: reduce ? 0 : 10, scale: reduce ? 1 : 0.96 }}
            transition={{ duration: 0.22, ease: EASE_OUT }}
            className={`fixed bottom-[calc(1rem+env(safe-area-inset-bottom,0px))] z-30 transition-[right] duration-300 ease-[var(--ease-out)] sm:bottom-6 ${
              listOpen && wideDesktop ? "right-4 xl:right-[27rem]" : "right-4 sm:right-6"
            }`}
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

      {mounted ? <LazyChatPanel open={open} /> : null}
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
