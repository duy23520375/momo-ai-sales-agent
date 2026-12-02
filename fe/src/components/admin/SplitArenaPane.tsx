"use client";

import { useState } from "react";
import { Loader2, MessageSquareCode, RotateCw, Sparkles } from "lucide-react";

interface ArenaScenario {
  id: string;
  label: string;
  prompt: string;
  sample?: string;
}

const ARENA_SCENARIOS: readonly ArenaScenario[] = [
  {
    id: "b2b",
    label: "Xin giảm sỉ 15% (B2B)",
    prompt:
      "Công ty mình cần mua 15 bộ bàn phím KB-001 (SĐT 0902000222, giao tại 100 Nguyễn Thị Minh Khai, Q3), nhờ shop xin Chủ shop duyệt chiết khấu sỉ 15% giúp mình nhé.",
  },
  {
    id: "receipt",
    label: "Đối soát bill trùng mã",
    sample: "sample:bill_duplicate_txref.png",
    prompt:
      "Mình đã chuyển khoản đơn DH-0005 (SĐT 0905000555), nhờ shop kiểm tra ảnh biên lai này giúp mình.",
  },
  {
    id: "warranty",
    label: "Báo lỗi bảo hành đơn DH-0001",
    prompt:
      "Đơn DH-0001 (SĐT 0901000111) bàn phím KB-001 của mình thỉnh thoảng mất Bluetooth sau sleep dù đã reset, nhờ shop ghi nhận bảo hành giúp mình.",
  },
];

export function SplitArenaPane() {
  const [runSeq, setRunSeq] = useState(0);
  const [iframeSrc, setIframeSrc] = useState("/chat?arena=1");
  const [frameLoaded, setFrameLoaded] = useState(false);

  function launchScenario(prompt: string, sample?: string) {
    setFrameLoaded(false);
    setRunSeq((n) => n + 1);
    setIframeSrc(
      `/chat?arena=1&reset=1${sample ? `&sample=${encodeURIComponent(sample)}` : ""}&q=${encodeURIComponent(prompt)}`
    );
  }

  return (
    <aside
      aria-label="Khung giả lập Khách hàng song song"
      className="flex h-[calc(100dvh-6.5rem)] flex-col overflow-hidden rounded-3xl border border-[var(--line-strong)] bg-[var(--surface)] shadow-[var(--lift-shadow)] lg:sticky lg:top-20"
    >
      <div className="shrink-0 border-b border-[var(--line)] bg-[var(--surface-warm)]/60 px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-bold text-[var(--ink)]">
            <MessageSquareCode className="size-4 text-[var(--plum-bright)]" aria-hidden="true" />
            Phía Khách hàng · Xem Đôi Trực Tiếp
          </div>
          <button
            type="button"
            onClick={() => {
              setFrameLoaded(false);
              setRunSeq((n) => n + 1);
              setIframeSrc("/chat?arena=1&reset=1");
            }}
            className="press inline-flex items-center gap-1 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 py-1 text-[11px] font-semibold text-[var(--ink-dim)] hover:text-[var(--ink)]"
          >
            <RotateCw className="size-3" aria-hidden="true" />
            Phiên mới
          </button>
        </div>

        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {ARENA_SCENARIOS.map((sc) => (
            <button
              key={sc.id}
              type="button"
              onClick={() => launchScenario(sc.prompt, sc.sample)}
              className="press inline-flex items-center gap-1 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--plum-bright)] hover:bg-[var(--plum)] hover:text-white"
            >
              <Sparkles className="size-3" aria-hidden="true" />
              {sc.label}
            </button>
          ))}
        </div>
      </div>

      <div className="relative min-h-0 flex-1 bg-[var(--paper)]">
        {!frameLoaded ? (
          <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center gap-2 text-xs text-[var(--ink-dim)]">
            <Loader2 className="size-4 animate-spin text-[var(--plum-bright)]" aria-hidden="true" />
            Đang mở khung chat khách hàng cô lập…
          </div>
        ) : null}
        <iframe
          key={`${runSeq}-${iframeSrc}`}
          src={iframeSrc}
          title="Giao diện Khách hàng TechDesk"
          onLoad={() => setFrameLoaded(true)}
          className="h-full w-full border-0 bg-[var(--paper)]"
        />
      </div>
    </aside>
  );
}
