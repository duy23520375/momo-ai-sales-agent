"use client";

import { useState } from "react";
import { Check, Clock, Columns2, Cpu, ShieldAlert, ShieldCheck, Wrench } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { resolveApiAssetUrl } from "@/lib/sse";
import type { AdminTraceSession } from "@/lib/types";
import { cn } from "@/lib/utils";

const STAGE_LABELS: Record<string, string> = {
  consult: "Tư vấn",
  lead: "Tư vấn",
  sale: "Chốt đơn",
  quote: "Báo giá",
  checkout: "Thanh toán",
  care: "Hậu mãi",
  warranty: "Bảo hành",
};

const FIVE_SHIELDS = [
  { code: "ungrounded_amount", label: "1. Chặn bịa số tiền & trả góp" },
  { code: "unknown_sku", label: "2. Chặn bịa mã SKU ngoài kho" },
  { code: "fabricated_action", label: "3. Chặn bịa đơn / phiếu / thanh toán" },
  { code: "replay_receipt", label: "4. Chặn biên lai trùng tx_ref" },
  { code: "ungrounded_phone", label: "5. Chặn bịa số điện thoại" },
] as const;

interface TracesXRayProps {
  sessions: AdminTraceSession[];
  onlyFlagged: boolean;
  onOnlyFlaggedChange: (next: boolean) => void;
  compactLayout?: boolean;
  onEnableSplit?: () => void;
  focusKeyword?: string | null;
}

export function TracesXRay({
  sessions,
  onlyFlagged,
  onOnlyFlaggedChange,
  compactLayout = false,
  onEnableSplit,
  focusKeyword,
}: TracesXRayProps) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [expandedTurns, setExpandedTurns] = useState<Record<string, boolean>>({});
  const matchedFocus = focusKeyword
    ? sessions.find(
        (s) =>
          s.session_id === focusKeyword ||
          s.turns.some(
            (t) =>
              t.assistant_text.includes(focusKeyword) ||
              t.user_text.includes(focusKeyword) ||
              t.tools.some((tc) => tc.summary?.includes(focusKeyword))
          )
      )
    : null;
  const selected =
    (selectedId ? sessions.find((s) => s.session_id === selectedId) : matchedFocus) ??
    sessions[0] ??
    null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {[
            { flagged: false, label: "Tất cả phiên chat" },
            { flagged: true, label: "Vướng Guardrail" },
          ].map((opt) => (
            <button
              key={String(opt.flagged)}
              type="button"
              aria-pressed={onlyFlagged === opt.flagged}
              onClick={() => onOnlyFlaggedChange(opt.flagged)}
              className={cn(
                "press min-h-10 rounded-full border px-3.5 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:min-h-9",
                onlyFlagged === opt.flagged
                  ? "border-[var(--carbon)] bg-[var(--carbon)] text-white"
                  : "border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink-dim)] hover:text-[var(--ink)]"
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <p className="text-xs text-[var(--ink-dim)]">
          <span className="font-semibold text-[var(--ink)] tabular-nums">{sessions.length}</span>{" "}
          phiên gần nhất
        </p>
      </div>

      {sessions.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-[var(--line-strong)] bg-[var(--surface)] p-8 text-center sm:p-10">
          <p className="font-display text-lg font-bold text-[var(--ink)]">
            Chưa có nhật ký AI Trace
          </p>
          <p className="mx-auto mt-1.5 max-w-md text-sm text-[var(--ink-dim)]">
            Khi khách hàng trò chuyện qua trang chat hoặc khung Xem Đôi, từng bước GraphRAG, Tool
            và 5 Khiên Guardrails sẽ tự động hiện lên tại đây.
          </p>
          {onEnableSplit ? (
            <button
              type="button"
              onClick={onEnableSplit}
              className="press mt-4 hidden min-h-10 items-center gap-2 rounded-full bg-[var(--plum)] px-5 text-xs font-semibold text-white hover:bg-[var(--plum-hover)] lg:inline-flex"
            >
              <Columns2 className="size-3.5" aria-hidden="true" />
              Bật Xem Đôi Khách ↔ Chủ shop để thử ngay
            </button>
          ) : null}
        </div>
      ) : (
        <div
          className={cn(
            "grid grid-cols-1 gap-4",
            !compactLayout && "lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.55fr)] lg:items-start"
          )}
        >
          <ul className="space-y-2">
            {sessions.map((sess) => {
              const active = selected?.session_id === sess.session_id;
              return (
                <li key={sess.session_id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(sess.session_id)}
                    className={cn(
                      "press w-full rounded-2xl border p-3.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-[var(--plum)]",
                      active
                        ? "border-[var(--plum)] bg-[var(--plum-soft)]/70"
                        : "border-[var(--line)] bg-[var(--surface)] hover:border-[var(--line-strong)]"
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-semibold text-[var(--ink)]">
                        {sess.customer_name || "Khách vãng lai"}
                      </span>
                      <Badge variant="outline" className="text-[11px]">
                        {STAGE_LABELS[sess.stage] ?? sess.stage}
                      </Badge>
                    </div>
                    <p className="mt-1 truncate font-mono text-[11px] text-[var(--ink-faint)]">
                      {sess.session_id}
                    </p>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs text-[var(--ink-dim)] tabular-nums">
                      <span>{sess.turn_count} lượt</span>
                      <span>· {sess.tool_call_count} tool</span>
                      {sess.retried_count > 0 ? (
                        <span className="font-semibold text-[var(--warning)]">
                          · {sess.retried_count} tự sửa
                        </span>
                      ) : null}
                      {sess.blocked_count > 0 ? (
                        <span className="font-semibold text-[var(--destructive)]">
                          · {sess.blocked_count} chặn
                        </span>
                      ) : null}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          {selected ? (
            <div className="space-y-3">
              {selected.turns.map((turn, idx) => {
                const violations = new Set(turn.guardrail?.violations ?? []);
                const turnKey = turn.turn_id ?? `${selected.session_id}-${idx}`;
                const isLongReply =
                  turn.assistant_text.length > 260 || turn.assistant_text.split("\n").length > 5;
                const isExpanded = Boolean(expandedTurns[turnKey]);
                return (
                  <article
                    key={turn.turn_id ?? idx}
                    className="edge-glow rounded-3xl bg-[var(--surface)] p-5 shadow-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--line)] pb-3">
                      <div className="flex items-center gap-2 text-xs font-semibold text-[var(--ink)]">
                        <Cpu className="size-4 text-[var(--plum-bright)]" aria-hidden="true" />
                        <span>Lượt {selected.turns.length - idx}</span>
                        {turn.turn_id ? (
                          <span className="font-mono text-[var(--ink-faint)]">
                            {turn.turn_id.slice(0, 8)}
                          </span>
                        ) : null}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        {typeof turn.latency_ms === "number" ? (
                          <span className="inline-flex items-center gap-1 font-mono text-[var(--ink-dim)] tabular-nums">
                            <Clock className="size-3.5" aria-hidden="true" />
                            {turn.latency_ms}ms
                          </span>
                        ) : null}
                        {turn.model ? (
                          <span className="font-mono text-[var(--ink-dim)]" title="Model AI đã trả lời lượt này">
                            {turn.model}
                          </span>
                        ) : null}
                        {turn.guardrail ? (
                          turn.guardrail.passed ? (
                            <Badge
                              variant="outline"
                              className="border-emerald-200 bg-emerald-50 text-emerald-800"
                            >
                              <ShieldCheck className="mr-1 size-3" aria-hidden="true" />
                              {turn.guardrail.retried ? "Tự sửa & Đạt" : "Guardrail Đạt"}
                            </Badge>
                          ) : (
                            <Badge
                              variant="outline"
                              className="border-rose-200 bg-rose-50 text-rose-700"
                            >
                              <ShieldAlert className="mr-1 size-3" aria-hidden="true" />
                              Đã chặn
                            </Badge>
                          )
                        ) : null}
                      </div>
                    </div>

                    <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="rounded-2xl border border-[var(--line)] bg-[var(--paper)]/70 p-3 text-xs">
                        <p className="font-semibold text-[var(--ink-dim)]">
                          {turn.user_text.trim() ? "Khách hỏi" : "Sự kiện hệ thống"}
                        </p>
                        <p className="mt-1 whitespace-pre-wrap text-[13px] text-[var(--ink)]">
                          {turn.user_text.trim() ||
                            "Chủ shop quyết định phiếu phê duyệt — Trợ lý AI chủ động nhắn kết quả cho khách."}
                        </p>
                        {turn.image_url ? (
                          <div className="mt-2">
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img
                              src={resolveApiAssetUrl(turn.image_url)}
                              alt="Ảnh đính kèm của khách"
                              className="max-h-36 rounded-lg border border-[var(--line)] object-contain"
                            />
                          </div>
                        ) : null}
                      </div>

                      <div className="rounded-2xl border border-[var(--line)] bg-[var(--paper)]/70 p-3 text-xs">
                        <p className="font-semibold text-[var(--ink-dim)]">Trợ lý phản hồi</p>
                        <p
                          className={cn(
                            "mt-1 whitespace-pre-wrap text-[13px] text-[var(--ink)]",
                            !isExpanded && "line-clamp-5"
                          )}
                        >
                          {turn.assistant_text}
                        </p>
                        {isLongReply ? (
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedTurns((prev) => ({
                                ...prev,
                                [turnKey]: !prev[turnKey],
                              }))
                            }
                            className="mt-1.5 text-xs font-semibold text-[var(--plum-bright)] hover:underline focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                          >
                            {isExpanded ? "Thu gọn" : "Xem đầy đủ"}
                          </button>
                        ) : null}
                      </div>
                    </div>

                    {turn.tools.length > 0 ? (
                      <div className="mt-3">
                        <p className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-dim)]">
                          <Wrench className="size-3.5 text-[var(--plum-bright)]" aria-hidden="true" />
                          Tools đã gọi ({turn.tools.length})
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          {turn.tools.map((t, tIdx) => (
                            <span
                              key={`${t.name}-${tIdx}`}
                              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--surface-warm)] px-3 py-1 text-xs"
                            >
                              <span translate="no" className="font-mono font-semibold text-[var(--ink)]">
                                {t.name}
                              </span>
                              {t.summary ? (
                                <span className="text-[var(--ink-dim)]">· {t.summary}</span>
                              ) : null}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    {turn.guardrail ? (
                      <div className="mt-3 rounded-2xl border border-[var(--line)] bg-[var(--paper)]/50 p-3">
                        <p className="mb-2 text-xs font-semibold text-[var(--ink)]">
                          Kiểm tra 5 Khiên Guardrails · Backend Go
                        </p>
                        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
                          {FIVE_SHIELDS.map((shield) => {
                            const hit = violations.has(shield.code);
                            return (
                              <div
                                key={shield.code}
                                className={cn(
                                  "flex items-center justify-between rounded-xl border px-2.5 py-1.5 text-xs",
                                  hit
                                    ? "border-rose-200 bg-rose-50 text-rose-700"
                                    : "border-[var(--line)] bg-[var(--surface)] text-[var(--ink-dim)]"
                                )}
                              >
                                <span className="truncate">{shield.label}</span>
                                <span className="ml-2 shrink-0 font-semibold">
                                  {hit ? (
                                    "Chặn"
                                  ) : (
                                    <Check
                                      className="size-3.5 text-[var(--success)]"
                                      aria-hidden="true"
                                    />
                                  )}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
