"use client";

import { useState } from "react";
import { ArrowRight, Boxes, Check, Search, Wrench } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { ownerAdmin } from "@/lib/admin";
import { formatVnd } from "@/lib/catalog";
import type { AdminInventoryItem, AdminWarrantyTicket } from "@/lib/types";
import { cn } from "@/lib/utils";

const WARRANTY_STATUS_META: Record<string, { label: string; className: string }> = {
  open: { label: "Mới tiếp nhận", className: "border-amber-300 bg-amber-100 text-amber-900" },
  in_progress: { label: "Đang xử lý", className: "border-sky-200 bg-sky-50 text-sky-800" },
  resolved: { label: "Đã xử lý", className: "border-emerald-200 bg-emerald-50 text-emerald-800" },
  closed: { label: "Đã đóng", className: "border-slate-200 bg-slate-100 text-slate-700" },
};

interface InventoryCareDeskProps {
  inventory: AdminInventoryItem[];
  outOfStockCount: number;
  lowStockCount: number;
  stockFilter: "all" | "alert" | "out_of_stock" | "low_stock";
  onStockFilterChange: (next: "all" | "alert" | "out_of_stock" | "low_stock") => void;
  stockQuery: string;
  onStockQueryChange: (next: string) => void;
  tickets: AdminWarrantyTicket[];
  onRefresh: () => Promise<void> | void;
  compactLayout?: boolean;
  onInspectOrder?: (orderCode: string) => void;
}

export function InventoryCareDesk({
  inventory,
  outOfStockCount,
  lowStockCount,
  stockFilter,
  onStockFilterChange,
  stockQuery,
  onStockQueryChange,
  tickets,
  onRefresh,
  compactLayout = false,
  onInspectOrder,
}: InventoryCareDeskProps) {
  const [editingCode, setEditingCode] = useState<string | null>(null);
  const [nextStatus, setNextStatus] = useState<"open" | "in_progress" | "resolved" | "closed">(
    "in_progress"
  );
  const [ownerNote, setOwnerNote] = useState("");
  const [savingCode, setSavingCode] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  async function saveWarranty(code: string) {
    setSavingCode(code);
    setMsg(null);
    try {
      await ownerAdmin.updateWarrantyTicket(code, nextStatus, ownerNote);
      setEditingCode(null);
      setOwnerNote("");
      setMsg({ tone: "ok", text: `Đã cập nhật phiếu ${code}.` });
      await onRefresh();
    } catch (err) {
      setMsg({
        tone: "err",
        text: err instanceof Error ? err.message : `Không thể cập nhật phiếu ${code}.`,
      });
    } finally {
      setSavingCode(null);
    }
  }

  return (
    <div
      className={cn(
        "grid grid-cols-1 gap-6",
        !compactLayout && "xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] xl:items-start"
      )}
    >
      {/* Cột trái: Nhịp tồn kho & điều hướng thay thế GraphRAG */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-sm font-bold text-[var(--ink)]">
            <Boxes className="size-4 text-[var(--plum-bright)]" aria-hidden="true" />
            Tồn kho &amp; Gợi ý thay thế tự động
          </h3>
          <div className="flex flex-wrap gap-1.5 text-xs">
            <Badge variant="outline" className="border-rose-200 bg-rose-50 text-rose-700">
              {outOfStockCount} hết hàng
            </Badge>
            <Badge variant="outline" className="border-amber-300 bg-amber-100 text-amber-900">
              {lowStockCount} sắp hết (≤5)
            </Badge>
          </div>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap gap-1.5">
            {(
              [
                { key: "all", label: "Tất cả" },
                { key: "alert", label: "Cần nhập hàng" },
                { key: "out_of_stock", label: "Hết hàng" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.key}
                type="button"
                aria-pressed={stockFilter === opt.key}
                onClick={() => onStockFilterChange(opt.key)}
                className={cn(
                  "press min-h-9 rounded-full border px-3 text-xs font-semibold sm:min-h-8",
                  stockFilter === opt.key
                    ? "border-[var(--carbon)] bg-[var(--carbon)] text-white"
                    : "border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink-dim)]"
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <label className="relative flex min-w-0 items-center sm:w-56">
            <Search
              className="pointer-events-none absolute left-3 size-3.5 text-[var(--ink-faint)]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={stockQuery}
              onChange={(e) => onStockQueryChange(e.target.value)}
              placeholder="Tìm SKU, tên món…"
              className="h-9 w-full rounded-full border border-[var(--line-strong)] bg-[var(--surface)] pr-3 pl-8 text-xs text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus-visible:border-[var(--plum)] focus-visible:outline-none"
            />
          </label>
        </div>

        <ul className="space-y-2 xl:max-h-[42rem] xl:overflow-y-auto xl:pr-1">
          {inventory.map((item) => {
            const stockTone =
              item.stock <= 0
                ? "border-rose-200 bg-rose-50 text-rose-700"
                : item.stock <= 5
                  ? "border-amber-300 bg-amber-100 text-amber-900"
                  : "border-emerald-200 bg-emerald-50 text-emerald-800";
            return (
              <li
                key={item.sku}
                className="rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        translate="no"
                        className="font-mono text-xs font-bold text-[var(--plum-bright)]"
                      >
                        {item.sku}
                      </span>
                      <span className="truncate text-sm font-semibold text-[var(--ink)]">
                        {item.name}
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs text-[var(--ink-dim)]">
                      {item.category} ·{" "}
                      <span className="tabular-nums">{formatVnd(item.price)}</span>
                    </p>
                  </div>
                  <Badge variant="outline" className={cn("tabular-nums", stockTone)}>
                    {item.stock <= 0 ? "Hết hàng (0)" : `Còn ${item.stock}`}
                  </Badge>
                </div>

                {item.replacements.length > 0 ? (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5 rounded-xl bg-[var(--paper)]/80 px-2.5 py-1.5 text-xs text-[var(--ink-dim)]">
                    <ArrowRight className="size-3.5 text-[var(--plum-bright)]" aria-hidden="true" />
                    <span>Gợi ý thay thế cùng hệ:</span>
                    {item.replacements.map((rep) => (
                      <span
                        key={rep.sku}
                        translate="no"
                        className="font-mono font-semibold text-[var(--ink)]"
                      >
                        {rep.sku} (còn {rep.stock})
                      </span>
                    ))}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      </section>

      {/* Cột phải: Phiếu bảo hành BH-xxxx (sticky cạnh danh sách kho) */}
      <section className={cn("space-y-3", !compactLayout && "xl:sticky xl:top-24")}>
        <div className="flex items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-sm font-bold text-[var(--ink)]">
            <Wrench className="size-4 text-[var(--plum-bright)]" aria-hidden="true" />
            Phiếu bảo hành &amp; Hậu mãi
          </h3>
          <span className="text-xs text-[var(--ink-dim)] tabular-nums">{tickets.length} phiếu</span>
        </div>

        {msg ? (
          <div
            role={msg.tone === "err" ? "alert" : "status"}
            className={cn(
              "flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium",
              msg.tone === "err"
                ? "border-rose-200 bg-rose-50 text-rose-700"
                : "border-emerald-200 bg-emerald-50 text-emerald-800"
            )}
          >
            <Check className="size-3.5 shrink-0" aria-hidden="true" />
            {msg.text}
          </div>
        ) : null}

        {tickets.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[var(--line-strong)] bg-[var(--surface)] p-8 text-center text-sm text-[var(--ink-dim)]">
            Chưa có phiếu bảo hành nào.
          </div>
        ) : (
          <ul className="space-y-3">
            {tickets.map((t) => {
              const badge = WARRANTY_STATUS_META[t.status] ?? {
                label: t.status,
                className: "",
              };
              const isEditing = editingCode === t.code;
              return (
                <li key={t.code} className="edge-glow rounded-2xl bg-[var(--surface)] p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span translate="no" className="font-mono text-sm font-bold text-[var(--ink)]">
                        {t.code}
                      </span>
                      {t.order_code ? (
                        onInspectOrder ? (
                          <button
                            type="button"
                            translate="no"
                            onClick={() => onInspectOrder(t.order_code!)}
                            className="font-mono text-[var(--ink-dim)] hover:text-[var(--plum-bright)] hover:underline"
                          >
                            · {t.order_code}
                          </button>
                        ) : (
                          <span translate="no" className="font-mono text-[var(--ink-dim)]">
                            · {t.order_code}
                          </span>
                        )
                      ) : null}
                    </div>
                    <Badge variant="outline" className={badge.className}>
                      {badge.label}
                    </Badge>
                  </div>

                  <p className="mt-1.5 text-[13px] leading-snug text-[var(--ink)]">{t.summary}</p>
                  {t.customer_phone || t.sku ? (
                    <p className="mt-1 text-[var(--ink-dim)]">
                      {t.sku ? `SKU: ${t.sku}` : ""}
                      {t.sku && t.customer_phone ? " · " : ""}
                      {t.customer_phone ? `SĐT: ${t.customer_phone}` : ""}
                    </p>
                  ) : null}

                  {t.comments.length > 0 ? (
                    <ul className="mt-2 space-y-1 border-t border-[var(--line)] pt-2 text-[var(--ink-dim)]">
                      {t.comments.slice(-3).map((c, idx) => (
                        <li key={idx} className="leading-snug">
                          • {c.text}
                        </li>
                      ))}
                    </ul>
                  ) : null}

                  {isEditing ? (
                    <div className="mt-3 space-y-2 border-t border-[var(--line)] pt-3">
                      <select
                        value={nextStatus}
                        onChange={(e) =>
                          setNextStatus(
                            e.target.value as "open" | "in_progress" | "resolved" | "closed"
                          )
                        }
                        className="h-10 w-full rounded-xl border border-[var(--line-strong)] bg-[var(--paper)] px-2.5 text-xs font-medium text-[var(--ink)]"
                      >
                        <option value="open">Mới tiếp nhận</option>
                        <option value="in_progress">Đang xử lý kỹ thuật</option>
                        <option value="resolved">Đã xử lý xong</option>
                        <option value="closed">Đã đóng phiếu</option>
                      </select>
                      <input
                        type="text"
                        value={ownerNote}
                        onChange={(e) => setOwnerNote(e.target.value)}
                        placeholder="Ghi chú xử lý của Chủ shop (tùy chọn)…"
                        className="h-10 w-full rounded-xl border border-[var(--line-strong)] bg-[var(--paper)] px-2.5 text-xs text-[var(--ink)]"
                      />
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={savingCode === t.code}
                          onClick={() => void saveWarranty(t.code)}
                          className="press min-h-9 rounded-full bg-[var(--plum)] px-4 text-xs font-semibold text-white"
                        >
                          {savingCode === t.code ? "Đang lưu…" : "Lưu trạng thái"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingCode(null)}
                          className="press min-h-9 rounded-full border border-[var(--line-strong)] px-3.5 text-xs text-[var(--ink-dim)]"
                        >
                          Hủy
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => {
                        setEditingCode(t.code);
                        setNextStatus(
                          (t.status as "open" | "in_progress" | "resolved" | "closed") ||
                            "in_progress"
                        );
                        setOwnerNote("");
                      }}
                      className="press mt-3 inline-flex min-h-9 items-center rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-3.5 text-xs font-semibold text-[var(--plum-bright)] hover:bg-[var(--plum)] hover:text-white"
                    >
                      Cập nhật xử lý →
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
