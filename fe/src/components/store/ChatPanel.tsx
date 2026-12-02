"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Bot,
  Compass,
  Laptop,
  Layers,
  Maximize2,
  Minus,
  PackageCheck,
  RotateCcw,
  ScanSearch,
  Sparkles,
  X,
} from "lucide-react";
import { motion } from "motion/react";

import { AiInspector } from "@/components/chat/AiInspector";
import { Composer } from "@/components/chat/Composer";
import { DemoCodeForm } from "@/components/chat/DemoCodeForm";
import { MessageList } from "@/components/chat/MessageList";
import { useChatSession } from "@/components/chat/use-chat-session";
import { onIdentityChange, useAuth } from "@/lib/auth";
import {
  planAutopilotTurn,
  type AutopilotStage,
  type MatchedChatDevice,
} from "@/lib/store-autopilot-core";
import type { ChatArtifact } from "@/lib/types";
import { cn } from "@/lib/utils";

import { chatWidget, useChatWidget } from "./chat-widget";
import { deviceLens } from "./device-lens";
import { useReducedMotionSafe } from "./Reveal";
import { shortlist, useShortlist } from "./shortlist";
import {
  isWideDesktopViewport,
  storeAutopilot,
  useStoreAutopilot,
  useWideDesktopViewport,
} from "./store-autopilot";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

const STAGE_ICON: Record<AutopilotStage, typeof Sparkles> = {
  catalog: Sparkles,
  lens: Laptop,
  shortlist: Layers,
  account: PackageCheck,
};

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

function collectArtifactImages(artifacts: ChatArtifact[]): Map<string, string | null> {
  const map = new Map<string, string | null>();
  for (const art of artifacts) {
    if (art.type === "products" && Array.isArray(art.items)) {
      for (const item of art.items) {
        if (item?.sku && item.image_url) {
          map.set(item.sku.trim().toUpperCase(), item.image_url);
        }
      }
    }
  }
  return map;
}

export function ChatPanel({ open }: { open: boolean }) {
  const router = useRouter();
  const pathname = usePathname();
  const reduce = useReducedMotionSafe();
  const { nonce } = useChatWidget();
  const { items: shortlistItems, open: listOpen } = useShortlist();
  const autopilot = useStoreAutopilot();
  const wideDesktop = useWideDesktopViewport();
  const panelRef = useRef<HTMLDivElement>(null);
  const pendingDeviceByTurnRef = useRef(
    new Map<string, { epoch: number; promise: Promise<MatchedChatDevice | null> }>()
  );
  const autopilotEpochRef = useRef(0);
  const session = useAuth();
  const isAuthed = session.status === "authed";
  const isAuthedRef = useRef(isAuthed);
  useEffect(() => {
    isAuthedRef.current = isAuthed;
  }, [isAuthed]);

  useEffect(() => {
    storeAutopilot.restore();
    return onIdentityChange((previousId, nextId) => {
      if (previousId !== null && previousId !== nextId) {
        autopilotEpochRef.current += 1;
        pendingDeviceByTurnRef.current.clear();
      }
    });
  }, []);

  const chat = useChatSession({
    getInitialPrompt: () => chatWidget.takePending() ?? "",
    onUserTurnStart: ({ turnKey, text }) => {
      if (!storeAutopilot.isEnabled()) {
        return;
      }
      const epoch = autopilotEpochRef.current;
      const promise = deviceLens.syncChatDevice(text);
      pendingDeviceByTurnRef.current.set(turnKey, { epoch, promise });
    },
    onAssistantMessage: ({ turnKey, userText, artifacts }) => {
      const pendingEntry = pendingDeviceByTurnRef.current.get(turnKey);
      pendingDeviceByTurnRef.current.delete(turnKey);
      const turnEpoch = pendingEntry?.epoch ?? autopilotEpochRef.current;
      const devicePromise = pendingEntry?.promise ?? Promise.resolve(null);

      void devicePromise.then((matchedChatDevice) => {
        if (turnEpoch !== autopilotEpochRef.current) {
          return;
        }
        const livePath =
          typeof window !== "undefined" ? window.location.pathname : pathname;
        const decision = planAutopilotTurn({
          enabled: storeAutopilot.isEnabled(),
          isAuthed: isAuthedRef.current,
          pathname: livePath,
          userText,
          artifacts,
          matchedChatDevice,
        });

        if (decision.quoteLines.length > 0) {
          shortlist.syncFromQuote(decision.quoteLines, collectArtifactImages(artifacts));
        }
        if (decision.hasOrderActivity && !decision.navigation) {
          storeAutopilot.notifyOrderActivity(decision.orderActivityCode);
        }
        if (!decision.navigation) {
          return;
        }

        storeAutopilot.recordNavigation(decision.navigation, decision.orderActivityCode);

        if (decision.navigation.stage === "account") {
          shortlist.setOpen(false);
        } else if (decision.navigation.revealShortlist && isWideDesktopViewport()) {
          shortlist.setOpen(true);
        }

        const targetHref = decision.navigation.targetHref;
        if (!targetHref) {
          return;
        }
        const currentFull =
          typeof window !== "undefined"
            ? `${window.location.pathname}${window.location.search}`
            : pathname;
        if (currentFull === targetHref) {
          return;
        }
        if (decision.navigation.navMode === "replace") {
          router.replace(targetHref, { scroll: false });
        } else if (decision.navigation.navMode === "push") {
          router.push(targetHref, { scroll: false });
        }
      });
    },
    onTurnSettled: (turnKey) => {
      pendingDeviceByTurnRef.current.delete(turnKey);
    },
    onOrderActivity: (orderCode) => {
      storeAutopilot.notifyOrderActivity(orderCode);
    },
    onResetSession: () => {
      autopilotEpochRef.current += 1;
      pendingDeviceByTurnRef.current.clear();
      deviceLens.clearChatDevice();
      storeAutopilot.clearSession();
    },
  });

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

  // Chỉ đếm tổng số món nguyên dương từ shortlist để hiển thị nút mở nhanh trên màn hẹp (BR-01).
  const totalShortlistQty = useMemo(
    () => shortlistItems.reduce((sum, it) => sum + it.qty, 0),
    [shortlistItems]
  );

  const sideBySideShift = listOpen && wideDesktop;
  const notice = autopilot.lastNotice;
  const NoticeIcon = notice ? STAGE_ICON[notice.stage] : Sparkles;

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
      className={cn(
        "fixed inset-0 z-[65] flex flex-col overflow-hidden bg-[var(--surface)] text-[var(--ink)] shadow-[0_40px_100px_-30px_rgb(40_20_90/0.55)] transition-[right] duration-300 ease-[var(--ease-out)] sm:inset-auto sm:bottom-6 sm:h-[min(42rem,calc(100dvh-7rem))] sm:w-[25.5rem] sm:rounded-[24px] sm:border sm:border-[var(--line-strong)]",
        sideBySideShift ? "sm:right-6 xl:right-[27rem]" : "sm:right-6"
      )}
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
                  : autopilot.enabled
                    ? "Tự động mở kệ hàng & đơn hàng theo câu hỏi"
                    : "Thường trả lời trong vài giây"}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-0.5 sm:gap-1">
          <button
            type="button"
            onClick={() => storeAutopilot.toggle()}
            aria-pressed={autopilot.enabled}
            aria-label={
              autopilot.enabled
                ? "Tự động chuyển trang theo AI: Đang bật"
                : "Tự động chuyển trang theo AI: Đang tắt"
            }
            title={
              autopilot.enabled
                ? "Autopilot đang bật: tự chuyển qua kệ hàng, khay giá sỉ hoặc trạm đơn hàng"
                : "Autopilot đang tắt: giữ nguyên trang đang xem"
            }
            className={cn(
              "press tap-target flex size-9 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-[var(--plum)]",
              autopilot.enabled
                ? "bg-[var(--plum-soft)] text-[var(--plum)]"
                : "text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)]"
            )}
          >
            <Compass className="size-4" aria-hidden="true" />
          </button>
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

      {notice ? (
        <div
          role="status"
          aria-live="polite"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--plum-border)]/60 bg-[var(--plum-soft)]/70 px-3.5 py-2 text-xs text-[var(--ink)]"
        >
          <span className="flex min-w-0 items-center gap-1.5">
            <NoticeIcon className="size-3.5 shrink-0 text-[var(--plum)]" aria-hidden="true" />
            <span className="truncate font-medium">{notice.text}</span>
          </span>
          <div className="flex shrink-0 items-center gap-1.5">
            {notice.guestOrderCode !== null && notice.guestOrderCode !== undefined ? (
              <Link
                href={`/dang-nhap?next=${encodeURIComponent(
                  notice.guestOrderCode
                    ? `/tai-khoan?tab=orders&order=${encodeURIComponent(notice.guestOrderCode)}`
                    : "/tai-khoan"
                )}`}
                onClick={() => chatWidget.close()}
                className="inline-flex items-center gap-1 rounded-full bg-[var(--plum)] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
              >
                Đăng nhập
                <ArrowRight className="size-3" aria-hidden="true" />
              </Link>
            ) : null}
            <button
              type="button"
              onClick={() => storeAutopilot.dismissNotice()}
              aria-label="Ẩn thông báo điều hướng"
              className="flex size-6 items-center justify-center rounded-full text-[var(--ink-dim)] hover:bg-[var(--surface)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <X className="size-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      ) : null}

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

      {!wideDesktop && totalShortlistQty > 0 ? (
        <div className="shrink-0 border-t border-[var(--line)] bg-[var(--surface-warm)]/80 px-3 py-2">
          <button
            type="button"
            onClick={() => shortlist.setOpen(true)}
            className="press flex w-full items-center justify-between gap-2 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-3.5 py-2 text-xs font-semibold text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
          >
            <span className="flex min-w-0 items-center gap-1.5 truncate">
              <Layers className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="truncate">
                Khay góc bàn &amp; Giá sỉ ({totalShortlistQty} món)
              </span>
            </span>
            <span className="inline-flex shrink-0 items-center gap-1">
              Xem sơ đồ
              <ArrowRight className="size-3.5" aria-hidden="true" />
            </span>
          </button>
        </div>
      ) : null}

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
