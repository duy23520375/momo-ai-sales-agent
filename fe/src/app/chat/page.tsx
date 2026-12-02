"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft, LayoutGrid, ListChecks, RotateCcw, ScanSearch } from "lucide-react";

import { AiInspector } from "@/components/chat/AiInspector";
import { Composer } from "@/components/chat/Composer";
import { DemoCodeForm } from "@/components/chat/DemoCodeForm";
import { MessageList } from "@/components/chat/MessageList";
import { useChatSession } from "@/components/chat/use-chat-session";
import { StoreMotion } from "@/components/store/Reveal";
import { ShortlistDrawer } from "@/components/store/ShortlistDrawer";
import { AccountAvatar, Logo, ShortlistCountBadge } from "@/components/store/SiteHeader";
import { shortlist, useShortlist } from "@/components/store/shortlist";
import { ThemeToggle } from "@/components/store/ThemeToggle";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";

/** Đọc câu hỏi gửi sẵn từ cửa hàng (/chat?q=...) rồi xoá khỏi URL để tải lại không gửi lại. */
function takeUrlPrompt(): string {
  const url = new URL(window.location.href);
  const prompt = url.searchParams.get("q") ?? "";
  if (prompt) {
    url.searchParams.delete("q");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }
  return prompt;
}

export default function ChatPage() {
  const chat = useChatSession({ getInitialPrompt: takeUrlPrompt });
  const session = useAuth();
  const { items: shortlistItems } = useShortlist();
  const shortlistCount = shortlistItems.reduce((n, it) => n + it.qty, 0);
  const [inspecting, setInspecting] = useState(false);

  // Escape đóng ngăn AI Inspector (không ảnh hưởng ô soạn tin khi ngăn đang đóng).
  useEffect(() => {
    if (!inspecting) {
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setInspecting(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [inspecting]);

  return (
    <StoreMotion>
      <div className="flex h-dvh w-full max-w-full flex-col overflow-x-hidden bg-[var(--paper)]">
      <header className="sticky top-0 z-20 w-full border-b border-[var(--line)] bg-[var(--paper)]/90 px-3 py-2.5 backdrop-blur-xl sm:px-6">
        <div className="mx-auto flex w-full max-w-6xl min-w-0 items-center justify-between gap-2.5">
          <div className="flex min-w-0 flex-1 items-center gap-2.5 sm:gap-3">
            <Link
              href="/"
              aria-label="Về trang chủ TechDesk"
              className="press flex size-9 shrink-0 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <ArrowLeft className="size-4" aria-hidden="true" />
            </Link>
            <Link
              href="/"
              aria-label="TechDesk"
              className="hidden shrink-0 lg:inline-flex"
            >
              <Logo compact />
            </Link>
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 items-center gap-2">
                <h1 className="font-display shrink-0 whitespace-nowrap text-[15px] font-bold tracking-tight text-[var(--ink)]">
                  Trợ lý TechDesk
                </h1>
                <span className="hidden shrink-0 whitespace-nowrap rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--plum)] uppercase md:inline-flex">
                  {chat.isArenaMode ? "Phiên độc lập" : "Trực tuyến"}
                </span>
              </div>
              <p className="truncate text-xs text-[var(--ink-dim)]">
                {!chat.isArenaMode && session.status === "authed"
                  ? `Đang hỗ trợ ${session.customer.name} · đã nhớ thông tin giao hàng`
                  : "Hỏi về sản phẩm, giá, trả góp và bảo hành"}
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <ThemeToggle className="hidden sm:flex" />
            <Link
              href="/san-pham"
              className="press hidden h-9 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--line-strong)] sm:inline-flex"
            >
              <LayoutGrid className="size-3.5 text-[var(--ink-dim)]" aria-hidden="true" />
              <span>Sản phẩm</span>
            </Link>

            {!chat.isArenaMode && session.status === "authed" ? (
              <Link
                href="/tai-khoan"
                aria-label={`Tài khoản của ${session.customer.name}`}
                title={session.customer.name}
                className="press hidden size-9 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] p-0.5 hover:border-[var(--plum-border)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:flex"
              >
                <AccountAvatar name={session.customer.name} className="size-full text-[11px]" />
              </Link>
            ) : !chat.isArenaMode && session.status === "guest" ? (
              <Link
                href="/dang-nhap?next=%2Fchat"
                className="press hidden h-9 items-center rounded-full border border-[var(--line)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:inline-flex"
              >
                Đăng nhập
              </Link>
            ) : null}

            {chat.isArenaMode ? (
              <button
                type="button"
                onClick={() => setInspecting((v) => !v)}
                aria-pressed={inspecting}
                aria-label="AI Inspector: xem luồng xử lý & Guardrails của Agent"
                title="AI Inspector"
                className={`press tap-target flex h-9 items-center gap-1.5 rounded-full border px-2.5 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:px-3 ${
                  inspecting
                    ? "border-[var(--plum)] bg-[var(--plum-soft)] text-[var(--plum)]"
                    : "border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)]"
                }`}
              >
                <ScanSearch className="size-4 text-[var(--plum)]" aria-hidden="true" />
                <span className="hidden md:inline">AI Inspector</span>
              </button>
            ) : null}

            <button
              type="button"
              onClick={() => shortlist.setOpen(true)}
              aria-label={`Mở danh sách báo giá (${shortlistCount} sản phẩm)`}
              className="press relative flex size-9 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <ListChecks className="size-4" aria-hidden="true" />
              <ShortlistCountBadge count={shortlistCount} />
            </button>

            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={chat.resetSession}
              className="h-9 shrink-0 gap-1.5 rounded-full border-[var(--line-strong)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--ink)] hover:bg-[var(--surface-warm)]"
            >
              <RotateCcw className="size-3.5" aria-hidden="true" />
              <span className="sm:hidden">Mới</span>
              <span className="hidden sm:inline">Phiên mới</span>
            </Button>
          </div>
        </div>
      </header>

      <div className="relative flex min-h-0 flex-1 overflow-hidden">
        <div className="flex min-w-0 flex-1 flex-col">
          <MessageList
            showTechnicalTrace={chat.isArenaMode}
            messages={chat.messages}
            isStreaming={chat.isStreaming}
            onSelectPrompt={chat.sendPrompt}
            onPrefillInput={chat.setInput}
            onRetryLast={chat.retryLast}
            onSimulatePayment={chat.simulateOrderPayment}
          />

          {chat.needsDemoCode ? (
            <DemoCodeForm
              error={chat.demoAccessError}
              onSubmit={chat.submitDemoCode}
              className="mx-auto w-full max-w-3xl px-3 py-2 sm:px-6"
            />
          ) : null}

          <Composer
            value={chat.input}
            onChange={chat.setInput}
            onSubmit={chat.submitComposer}
            onStop={chat.isStreaming ? chat.stopStream : undefined}
            onQuickSend={chat.sendPrompt}
            showQuickChips={chat.messages.length > 0}
            disabled={chat.isStreaming || chat.needsDemoCode}
            attachment={chat.attachment}
            onAttachFile={chat.attachFile}
            onRemoveAttachment={chat.removeAttachment}
            onSelectSample={chat.selectSample}
          />
        </div>

        {chat.isArenaMode && inspecting ? (
          <aside
            aria-label="Ngăn AI Inspector"
            className="absolute inset-0 z-10 lg:relative lg:inset-auto lg:w-[23rem] lg:shrink-0 lg:border-l lg:border-[var(--line)]"
          >
            <AiInspector messages={chat.messages} onClose={() => setInspecting(false)} />
          </aside>
        ) : null}
      </div>

        <ShortlistDrawer onSubmitPrompt={chat.sendPrompt} isBusy={chat.isStreaming} />
      </div>
    </StoreMotion>
  );
}
