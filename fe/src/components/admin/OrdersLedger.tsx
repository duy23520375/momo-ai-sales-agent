"use client";

import { useState } from "react";
import { ChevronDown, ChevronUp, MapPin, ReceiptText, Search } from "lucide-react";

import {
  formatPaymentMethod,
  resolveOrderDisplayBadges,
} from "@/components/chat/OrderCard";
import { Badge } from "@/components/ui/badge";
import { formatVnd } from "@/lib/catalog";
import type { AdminOrderItem } from "@/lib/types";
import { cn } from "@/lib/utils";

const RECEIPT_STATUS_LABELS: Record<string, string> = {
  verified: "Hợp lệ",
  review_required: "Chờ rà soát",
  rejected: "Từ chối",
  pending_bank: "Chờ SePay báo có",
};

const RECEIPT_REASON_LABELS: Record<string, string> = {
  duplicate_tx_ref: "Trùng mã giao dịch",
  amount_mismatch: "Lệch số tiền",
  memo_mismatch: "Sai nội dung CK",
  account_mismatch: "Sai TK nhận",
  tampered: "Nghi chỉnh sửa ảnh",
  failed_transfer: "GD chưa thành công",
  unreadable: "Ảnh mờ / thiếu mã",
  refund_needed: "Đơn đã hủy/hoàn",
};

interface OrdersLedgerProps {
  items: AdminOrderItem[];
  paymentFilter: string;
  onPaymentFilterChange: (next: string) => void;
  query: string;
  onQueryChange: (next: string) => void;
  onJumpToApprovals?: (orderCode: string) => void;
}

export function OrdersLedger({
  items,
  paymentFilter,
  onPaymentFilterChange,
  query,
  onQueryChange,
  onJumpToApprovals,
}: OrdersLedgerProps) {
  const [expandedCode, setExpandedCode] = useState<string | null>(null);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Lọc trạng thái thanh toán">
          {[
            { key: "", label: "Tất cả đơn" },
            { key: "review_required", label: "Cần rà soát" },
            { key: "pending", label: "Chờ thanh toán" },
            { key: "paid", label: "Đã thanh toán" },
          ].map((opt) => (
            <button
              key={opt.key || "all"}
              type="button"
              aria-pressed={paymentFilter === opt.key}
              onClick={() => onPaymentFilterChange(opt.key)}
              className={cn(
                "press min-h-9 rounded-full border px-3.5 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-[var(--plum)]",
                paymentFilter === opt.key
                  ? "border-[var(--carbon)] bg-[var(--carbon)] text-white"
                  : "border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink-dim)] hover:text-[var(--ink)]"
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <label className="relative flex min-w-0 items-center sm:w-72">
          <span className="sr-only">Tìm đơn hàng theo mã, tên hoặc SĐT</span>
          <Search
            className="pointer-events-none absolute left-3 size-4 text-[var(--ink-faint)]"
            aria-hidden="true"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder="Tìm DH-0001, SĐT, tên khách…"
            className="h-10 w-full rounded-full border border-[var(--line-strong)] bg-[var(--surface)] pr-4 pl-9 text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus-visible:border-[var(--plum)] focus-visible:outline-none"
          />
        </label>
      </div>

      {items.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-[var(--line-strong)] bg-[var(--surface)] p-10 text-center text-sm text-[var(--ink-dim)]">
          Không tìm thấy đơn hàng nào khớp bộ lọc.
        </div>
      ) : (
        <ul className="space-y-3">
          {items.map((ord) => {
            const expanded = expandedCode === ord.order_code;
            const { orderBadge, paymentBadge } = resolveOrderDisplayBadges(
              ord.order_status,
              ord.payment_status
            );
            return (
              <li
                key={ord.order_code}
                className="edge-glow rounded-2xl bg-[var(--surface)] p-4 transition-colors sm:p-5"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span translate="no" className="font-mono text-sm font-bold text-[var(--ink)]">
                        {ord.order_code}
                      </span>
                      <Badge variant="outline" className={orderBadge.className}>
                        {orderBadge.label}
                      </Badge>
                      {paymentBadge ? (
                        <Badge variant="outline" className={paymentBadge.className}>
                          {paymentBadge.label}
                        </Badge>
                      ) : null}
                      {ord.payment_status === "review_required" && onJumpToApprovals ? (
                        <button
                          type="button"
                          onClick={() => onJumpToApprovals(ord.order_code)}
                          className="press inline-flex items-center rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--plum-bright)] hover:bg-[var(--plum)] hover:text-white"
                        >
                          Xử lý phiếu duyệt →
                        </button>
                      ) : null}
                    </div>
                    <p className="mt-1 text-xs text-[var(--ink-dim)]">
                      {ord.customer_name || "Khách vãng lai"}{" "}
                      {ord.customer_phone ? `· ${ord.customer_phone}` : ""} ·{" "}
                      {formatPaymentMethod(ord.payment_method, ord.installment_months)}
                    </p>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <p className="font-display text-lg font-bold text-[var(--ink)] tabular-nums">
                        {formatVnd(ord.total)}
                      </p>
                      {ord.discount > 0 ? (
                        <p className="text-xs font-medium text-[var(--success)] tabular-nums">
                          Giảm {formatVnd(ord.discount)}
                        </p>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() => setExpandedCode(expanded ? null : ord.order_code)}
                      aria-expanded={expanded}
                      aria-label={`Xem chi tiết ${ord.order_code}`}
                      className="press flex size-9 items-center justify-center rounded-full border border-[var(--line)] text-[var(--ink-dim)] hover:border-[var(--plum)] hover:text-[var(--ink)]"
                    >
                      {expanded ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
                    </button>
                  </div>
                </div>

                {expanded ? (
                  <div className="mt-3 space-y-3 border-t border-[var(--line)] pt-3 text-xs">
                    {ord.shipping_address ? (
                      <p className="flex items-center gap-1.5 text-[var(--ink-dim)]">
                        <MapPin className="size-3.5 shrink-0" aria-hidden="true" />
                        {ord.shipping_address}
                      </p>
                    ) : null}

                    <ul className="space-y-1 rounded-xl bg-[var(--paper)]/70 p-3">
                      {ord.items.map((line, i) => (
                        <li key={`${line.sku}-${i}`} className="flex justify-between gap-2">
                          <span>
                            <span className="font-mono font-semibold text-[var(--ink)]">{line.sku}</span>{" "}
                            {line.name ?? ""} × {line.qty}
                          </span>
                          {typeof line.line_total === "number" ? (
                            <span className="font-medium text-[var(--ink)] tabular-nums">
                              {formatVnd(line.line_total)}
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>

                    {ord.receipts.length > 0 ? (
                      <div className="rounded-xl border border-[var(--line)] bg-[var(--paper)]/60 p-3">
                        <p className="mb-1.5 flex items-center gap-1.5 font-semibold text-[var(--ink)]">
                          <ReceiptText className="size-3.5 text-[var(--plum-bright)]" aria-hidden="true" />
                          Nhật ký đối soát giao dịch
                        </p>
                        <ul className="space-y-1">
                          {ord.receipts.map((rec) => (
                            <li key={rec.tx_ref} className="flex flex-wrap justify-between gap-2">
                              <span className="font-mono font-semibold text-[var(--ink)]">
                                {rec.tx_ref}
                              </span>
                              <span className="text-[var(--ink-dim)] tabular-nums">
                                {formatVnd(rec.amount)} ·{" "}
                                {RECEIPT_STATUS_LABELS[rec.risk_status] ?? rec.risk_status}
                                {rec.risk_reason
                                  ? ` (${RECEIPT_REASON_LABELS[rec.risk_reason] ?? rec.risk_reason})`
                                  : ""}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
