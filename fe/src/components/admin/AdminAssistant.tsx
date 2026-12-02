"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, Bot, Loader2, TrendingDown, TrendingUp } from "lucide-react";

import { MarkdownMessage } from "@/components/chat/MarkdownMessage";
import { ownerAdmin } from "@/lib/admin";
import { formatVnd } from "@/lib/catalog";
import type { AdminAssistantMetric, AdminAssistantResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

const STARTER_QUESTIONS = [
  "Doanh thu tuần này",
  "Doanh thu tháng này",
  "Doanh thu quý này",
  "Doanh thu năm nay",
  "Top 5 sản phẩm bán chạy tháng này",
  "Sản phẩm nào tồn kho nhiều?",
  "Sản phẩm nào sắp hết hàng?",
];

interface AssistantTurn {
  id: string;
  question: string;
  answer: AdminAssistantResponse | null;
  error: string | null;
}

function formatMetric(metric: AdminAssistantMetric): string {
  return metric.unit === "vnd" ? formatVnd(metric.value) : metric.value.toLocaleString("vi-VN");
}

function formatSeriesValue(intent: AdminAssistantResponse["intent"], value: number): string {
  return intent === "revenue" || intent === "overview"
    ? formatVnd(value)
    : value.toLocaleString("vi-VN");
}

function MetricTiles({ metrics }: { metrics: AdminAssistantMetric[] }) {
  if (metrics.length === 0) return null;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {metrics.map((metric) => (
        <div
          key={metric.label}
          className="rounded-xl border border-[var(--line)] bg-[var(--paper)] px-3 py-2.5"
        >
          <p className="line-clamp-2 text-[11px] font-medium text-[var(--ink-dim)]">{metric.label}</p>
          <p className="font-display mt-0.5 text-base font-bold text-[var(--ink)] tabular-nums">
            {formatMetric(metric)}
          </p>
          {typeof metric.change_pct === "number" ? (
            <p
              className={cn(
                "mt-0.5 inline-flex items-center gap-1 text-[11px] font-semibold tabular-nums",
                metric.change_pct >= 0 ? "text-[var(--success)]" : "text-[var(--destructive)]"
              )}
            >
              {metric.change_pct >= 0 ? (
                <TrendingUp className="size-3" aria-hidden="true" />
              ) : (
                <TrendingDown className="size-3" aria-hidden="true" />
              )}
              {metric.change_pct >= 0 ? "+" : "−"}
              {Math.abs(metric.change_pct).toLocaleString("vi-VN")}% so với kỳ đối chiếu
            </p>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/** Biểu đồ cột một chuỗi: một màu, không cần chú giải; di chuột/chạm để xem giá trị. */
function SeriesBars({ answer }: { answer: AdminAssistantResponse }) {
  const [active, setActive] = useState<number | null>(null);
  const series = answer.series;
  if (series.length < 2) return null;
  const max = Math.max(...series.map((p) => p.value), 1);
  const activePoint = active !== null ? series[active] : null;
  const caption =
    answer.intent === "revenue" || answer.intent === "overview"
      ? "Doanh thu theo " + (series.length > 12 || answer.period === "week" ? "ngày" : "tháng")
      : answer.intent === "top_selling"
        ? "Số lượng đã bán"
        : "Số lượng tồn kho";
  const labelEvery = Math.max(1, Math.ceil(series.length / 6));
  // Few bars (top products) stay slim instead of stretching into blocks.
  const slim = series.length <= 8;

  return (
    <figure className="rounded-xl border border-[var(--line)] bg-[var(--paper)] p-3">
      <figcaption className="flex items-center justify-between gap-2 text-[11px] font-semibold text-[var(--ink-dim)]">
        <span>{caption}</span>
        <span aria-live="polite" className="font-mono text-[var(--ink)] tabular-nums">
          {activePoint
            ? `${activePoint.label}: ${formatSeriesValue(answer.intent, activePoint.value)}`
            : ""}
        </span>
      </figcaption>
      <div
        className={cn("mt-3 flex h-32 items-end gap-[2px]", slim && "justify-around")}
        role="img"
        aria-label={`${caption}: ${series
          .map((p) => `${p.label} ${formatSeriesValue(answer.intent, p.value)}`)
          .join(", ")}`}
        onMouseLeave={() => setActive(null)}
      >
        {series.map((point, idx) => (
          <button
            key={point.label}
            type="button"
            tabIndex={-1}
            aria-hidden="true"
            onMouseEnter={() => setActive(idx)}
            onFocus={() => setActive(idx)}
            onClick={() => setActive(idx)}
            className={cn(
              "group flex h-full min-w-0 cursor-default items-end justify-center",
              slim ? "w-full max-w-14" : "flex-1"
            )}
          >
            <span
              className={cn(
                "block w-full rounded-t-[4px] bg-[var(--plum)] transition-opacity",
                active !== null && active !== idx && "opacity-45"
              )}
              style={{ height: `${point.value > 0 ? Math.max(2, (point.value / max) * 100) : 0}%` }}
            />
          </button>
        ))}
      </div>
      <div
        className={cn(
          "mt-1 flex gap-[2px] border-t border-[var(--line)] pt-1",
          slim && "justify-around"
        )}
      >
        {series.map((point, idx) => (
          <span
            key={point.label}
            className={cn(
              "min-w-0 overflow-visible text-center font-mono text-[10px] whitespace-nowrap text-[var(--ink-faint)]",
              slim ? "w-full max-w-14" : "flex-1"
            )}
          >
            {idx % labelEvery === 0 ? point.label : ""}
          </span>
        ))}
      </div>
    </figure>
  );
}

function isNumericColumn(table: NonNullable<AdminAssistantResponse["table"]>, idx: number) {
  const cell = table.rows[0]?.[idx];
  return typeof cell === "number" || /₫$/.test(String(cell ?? ""));
}

function AnswerTable({ table }: { table: NonNullable<AdminAssistantResponse["table"]> }) {
  if (table.rows.length === 0) return null;
  const productIndex = table.columns.indexOf("Sản phẩm");
  const skuIndex = table.columns.indexOf("SKU");
  const rankIndex = table.columns.indexOf("#");
  return (
    <>
      <ul aria-label="Kết quả theo sản phẩm" className="grid gap-2 sm:hidden">
        {table.rows.map((row, index) => (
          <li key={index} className="rounded-xl border border-[var(--line)] p-3">
            <p className="text-xs text-[var(--ink-dim)]">
              {rankIndex >= 0 ? `Hạng ${row[rankIndex]} · ` : null}
              {skuIndex >= 0 ? row[skuIndex] : null}
            </p>
            {productIndex >= 0 ? (
              <p className="mt-1 text-sm font-semibold text-[var(--ink)]">{row[productIndex]}</p>
            ) : null}
            <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-2">
              {table.columns.map((label, columnIndex) => {
                if ([productIndex, skuIndex, rankIndex].includes(columnIndex)) return null;
                const value = row[columnIndex];
                return (
                  <div key={label} className="min-w-0">
                    <dt className="text-xs text-[var(--ink-dim)]">{label}</dt>
                    <dd className="text-sm font-semibold text-[var(--ink)] tabular-nums">
                      {typeof value === "number" ? value.toLocaleString("vi-VN") : value}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </li>
        ))}
      </ul>
      <div className="hidden overflow-x-auto rounded-xl border border-[var(--line)] sm:block">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-[var(--line)] bg-[var(--surface-warm)] text-[11px] text-[var(--ink-dim)]">
              {table.columns.map((col, cIdx) => (
                <th
                  key={col}
                  className={cn(
                    "px-3 py-2 font-semibold whitespace-nowrap",
                    isNumericColumn(table, cIdx) && "text-right"
                  )}
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, rIdx) => (
              <tr key={rIdx} className="border-b border-[var(--line)] last:border-0">
                {row.map((cell, cIdx) => (
                  <td
                    key={cIdx}
                    className={cn(
                      "px-3 py-2 text-[var(--ink)]",
                      typeof cell === "number" || /₫$/.test(String(cell))
                        ? "text-right whitespace-nowrap tabular-nums"
                        : "",
                      /^[A-Z]{2,4}-\d{3}$/.test(String(cell)) && "font-mono text-[11px] whitespace-nowrap",
                      typeof cell === "string" && cell.length > 24 && "min-w-44"
                    )}
                  >
                    {typeof cell === "number" ? cell.toLocaleString("vi-VN") : cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function AdminAssistant({ active }: { active: boolean }) {
  const [turns, setTurns] = useState<AssistantTurn[]>(() => [
    { id: "boot-month", question: "Doanh thu tháng này", answer: null, error: null },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bootFetchedRef = useRef(false);
  const bootSettledRef = useRef(false);

  const isBootPending = turns.some((t) => t.id === "boot-month" && !t.answer && !t.error);
  const isBusy = busy || isBootPending;

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    if (!active || bootFetchedRef.current) return;
    bootFetchedRef.current = true;
    const controller = new AbortController();
    ownerAdmin
      .askAssistant("Doanh thu tháng này", controller.signal)
      .then((answer) => {
        bootSettledRef.current = true;
        setTurns((prev) => prev.map((t) => (t.id === "boot-month" ? { ...t, answer } : t)));
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        bootSettledRef.current = true;
        const message = err instanceof Error ? err.message : "Không lấy được số liệu.";
        setTurns((prev) => prev.map((t) => (t.id === "boot-month" ? { ...t, error: message } : t)));
      });
    return () => {
      if (!bootSettledRef.current) {
        bootFetchedRef.current = false;
      }
      controller.abort();
    };
  }, [active]);

  useEffect(() => {
    if (active && turns.length > 1) {
      const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      endRef.current?.scrollIntoView({ block: "nearest", behavior: reduceMotion ? "auto" : "smooth" });
    }
  }, [active, turns]);

  async function ask(raw: string) {
    const question = raw.trim();
    if (!question || isBusy) return;
    const id = crypto.randomUUID();
    setTurns((prev) => [...prev, { id, question, answer: null, error: null }]);
    setInput("");
    setBusy(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const answer = await ownerAdmin.askAssistant(question, controller.signal);
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, answer } : t)));
    } catch (err) {
      if (controller.signal.aborted) return;
      const message = err instanceof Error ? err.message : "Không lấy được số liệu.";
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, error: message } : t)));
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      setBusy(false);
    }
  }

  const lastSuggestions = turns.at(-1)?.answer?.suggestions ?? STARTER_QUESTIONS;

  return (
    <section
      aria-label="Trợ lý số liệu cho Chủ shop"
      className="flex flex-col gap-4 rounded-3xl border border-[var(--line)] bg-[var(--surface)] p-4 sm:p-5"
    >
      <header className="flex items-start gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-2xl bg-[var(--plum-soft)] text-[var(--plum-bright)]">
          <Bot className="size-5" aria-hidden="true" />
        </span>
        <div className="min-w-0">
          <h2 className="font-display text-base font-bold text-[var(--ink)]">Trợ lý số liệu</h2>
          <p className="text-xs text-[var(--ink-dim)]">
            Truy vấn BI tất định trực tiếp từ sổ đơn &amp; kho (0% ảo giác số liệu) — xem doanh thu
            theo kỳ, top sản phẩm bán chạy và cảnh báo tồn kho.
          </p>
        </div>
      </header>

      {turns.length > 0 ? (
        <ol className="flex flex-col gap-4" aria-live="polite">
          {turns.map((turn) => (
            <li key={turn.id} className="flex flex-col gap-2.5">
              <p className="max-w-[85%] self-end rounded-2xl rounded-tr-sm bg-[var(--plum)] px-3.5 py-2 text-sm text-white">
                {turn.question}
              </p>
              <div className="flex flex-col gap-3 rounded-2xl rounded-tl-sm border border-[var(--line-strong)] bg-[var(--surface)] p-3.5">
                {turn.answer ? (
                  <>
                    {turn.answer.period_label ? (
                      <span className="w-fit rounded-full border border-[var(--line)] bg-[var(--paper)] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[var(--ink-dim)]">
                        {turn.answer.period_label}
                      </span>
                    ) : null}
                    <MarkdownMessage content={turn.answer.answer} />
                    <MetricTiles metrics={turn.answer.metrics} />
                    <SeriesBars answer={turn.answer} />
                    {turn.answer.table ? <AnswerTable table={turn.answer.table} /> : null}
                  </>
                ) : turn.error ? (
                  <p role="alert" className="text-sm text-[var(--destructive)]">
                    {turn.error}
                  </p>
                ) : (
                  <p className="flex items-center gap-2 text-sm text-[var(--ink-dim)]">
                    <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                    Đang tổng hợp số liệu…
                  </p>
                )}
              </div>
            </li>
          ))}
        </ol>
      ) : null}
      <div ref={endRef} aria-hidden="true" />

      <div className="flex flex-wrap gap-1.5" aria-label="Câu hỏi gợi ý">
        {lastSuggestions.map((q) => (
          <button
            key={q}
            type="button"
            disabled={isBusy}
            onClick={() => void ask(q)}
            className="press min-h-9 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-3 text-xs font-semibold text-[var(--plum-bright)] hover:bg-[var(--plum)] hover:text-white disabled:opacity-60"
          >
            {q}
          </button>
        ))}
      </div>

      <form
        className="flex items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void ask(input);
        }}
      >
        <label htmlFor="admin-assistant-input" className="sr-only">
          Câu hỏi cho trợ lý số liệu
        </label>
        <input
          id="admin-assistant-input"
          value={input}
          maxLength={500}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ví dụ: Doanh thu quý này so với quý trước?"
          className="h-11 min-w-0 flex-1 rounded-full border border-[var(--line-strong)] bg-[var(--paper)] px-4 text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus-visible:border-[var(--plum)] focus-visible:outline-none"
        />
        <button
          type="submit"
          disabled={isBusy || !input.trim()}
          aria-label="Gửi câu hỏi"
          className="press flex size-11 shrink-0 items-center justify-center rounded-full bg-[var(--plum)] text-white hover:bg-[var(--plum-hover)] disabled:opacity-50"
        >
          {isBusy ? (
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          ) : (
            <ArrowUp className="size-4" aria-hidden="true" />
          )}
        </button>
      </form>
    </section>
  );
}
