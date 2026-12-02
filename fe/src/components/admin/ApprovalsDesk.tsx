"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  BadgePercent,
  Check,
  FileWarning,
  Landmark,
  PackageX,
  ReceiptText,
  ScanEye,
  X,
} from "lucide-react";

import {
  ORDER_STATUS_META,
  PAYMENT_STATUS_META,
  formatPaymentMethod,
} from "@/components/chat/OrderCard";
import { Badge } from "@/components/ui/badge";
import { ownerAdmin } from "@/lib/admin";
import { formatVnd } from "@/lib/catalog";
import { resolveApiAssetUrl } from "@/lib/sse";
import type { AdminApprovalItem, DiscountPreviewResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

const KIND_LABELS: Record<string, string> = {
  b2b_discount: "Chiết khấu sỉ B2B > 10%",
  receipt_review: "Đối soát biên lai / Bill nghi vấn",
  refund_exception: "Ngoại lệ đổi trả / Hoàn tiền",
};

const RISK_LABELS: Record<string, { label: string; tone: string }> = {
  duplicate_tx_ref: {
    label: "Cảnh báo: Trùng mã giao dịch (tx_ref)",
    tone: "border-rose-300 bg-rose-50 text-rose-700",
  },
  amount_mismatch: {
    label: "Lệch số tiền chuyển khoản",
    tone: "border-amber-300 bg-amber-50 text-amber-800",
  },
  memo_mismatch: {
    label: "Sai / thiếu mã đơn trong nội dung CK",
    tone: "border-amber-300 bg-amber-50 text-amber-800",
  },
  account_mismatch: {
    label: "Sai tài khoản nhận tiền",
    tone: "border-rose-300 bg-rose-50 text-rose-700",
  },
  tampered: {
    label: "Nghi vấn chỉnh sửa biên lai",
    tone: "border-rose-300 bg-rose-50 text-rose-700",
  },
  failed_transfer: {
    label: "Giao dịch trên ảnh chưa thành công",
    tone: "border-rose-300 bg-rose-50 text-rose-700",
  },
  unreadable: {
    label: "Ảnh mờ hoặc thiếu tx_ref / số tiền",
    tone: "border-amber-300 bg-amber-50 text-amber-800",
  },
  pending_bank: {
    label: "Khớp bill · Đang chờ SePay báo có",
    tone: "border-sky-300 bg-sky-50 text-sky-800",
  },
  refund_needed: {
    label: "Tiền vào đơn đã hủy / hoàn",
    tone: "border-purple-300 bg-purple-50 text-purple-800",
  },
};

const STATUS_BADGE: Record<string, { label: string; className: string }> = {
  pending: { label: "Chờ duyệt", className: "border-amber-300 bg-amber-100 text-amber-900" },
  open: { label: "Chờ duyệt", className: "border-amber-300 bg-amber-100 text-amber-900" },
  approved: { label: "Đã duyệt", className: "border-emerald-200 bg-emerald-50 text-emerald-800" },
  rejected: { label: "Đã từ chối", className: "border-rose-200 bg-rose-50 text-rose-700" },
};

interface ApprovalsDeskProps {
  items: AdminApprovalItem[];
  onRefresh: () => Promise<void> | void;
  statusFilter: string;
  onStatusFilterChange: (next: string) => void;
  compactLayout?: boolean;
  focusOrderCode?: string | null;
  onInspectOrder?: (orderCode: string) => void;
  onInspectTrace?: (keyword: string) => void;
}

interface ApprovalDraft {
  code: string;
  note?: string;
  /** null = Chủ shop đã xóa ô nhập, bắt buộc nhập lại trước khi duyệt. */
  discountPct?: number | null;
  assignOrderCode?: string;
}

export function ApprovalsDesk({
  items,
  onRefresh,
  statusFilter,
  onStatusFilterChange,
  compactLayout = false,
  focusOrderCode,
  onInspectOrder,
  onInspectTrace,
}: ApprovalsDeskProps) {
  const [draft, setDraft] = useState<ApprovalDraft | null>(null);
  const [activeCode, setActiveCode] = useState<string | null>(() => {
    const focused = focusOrderCode ? items.find((it) => it.order_code === focusOrderCode) : null;
    return focused?.code ?? items[0]?.code ?? null;
  });
  const [prevFilter, setPrevFilter] = useState(statusFilter);
  const [prevFocusOrder, setPrevFocusOrder] = useState(focusOrderCode ?? null);
  const decisionLockRef = useRef(false);
  const [preview, setPreview] = useState<DiscountPreviewResponse | null>(null);
  const [busyDecision, setBusyDecision] = useState<"approved" | "rejected" | null>(null);
  const [feedback, setFeedback] = useState<{
    code: string;
    tone: "ok" | "err";
    text: string;
  } | null>(null);

  if (prevFilter !== statusFilter) {
    setPrevFilter(statusFilter);
    setActiveCode(null);
    setDraft(null);
    setFeedback(null);
  }
  if ((focusOrderCode ?? null) !== prevFocusOrder) {
    setPrevFocusOrder(focusOrderCode ?? null);
    if (focusOrderCode) {
      const target = items.find((it) => it.order_code === focusOrderCode);
      if (target) {
        setActiveCode(target.code);
        setDraft(null);
        setFeedback(null);
      }
    }
  }
  if (activeCode === null && items.length > 0 && !draft) {
    const focused = focusOrderCode ? items.find((it) => it.order_code === focusOrderCode) : null;
    setActiveCode(focused?.code ?? items[0].code);
  }

  const effectiveCode = draft?.code ?? activeCode;
  const selected = effectiveCode
    ? (items.find((it) => it.code === effectiveCode) ?? null)
    : (items[0] ?? null);
  const selectedDraft = draft && selected && draft.code === selected.code ? draft : null;
  const note = selectedDraft?.note ?? selected?.reviewer_note ?? "";
  // Không có mức mặc định: chỉ dùng đúng % của chính phiếu đang chọn (khách xin / đã chốt).
  const discountPct: number | null =
    selectedDraft?.discountPct !== undefined
      ? selectedDraft.discountPct
      : (selected?.approved_discount_pct ?? selected?.requested_discount_pct ?? null);
  const discountPctValid =
    discountPct !== null && Number.isInteger(discountPct) && discountPct >= 1 && discountPct <= 50;
  const assignOrderCode = selectedDraft?.assignOrderCode ?? "";

  function selectItem(item: AdminApprovalItem, orderCode?: string) {
    setActiveCode(item.code);
    setDraft({ code: item.code, assignOrderCode: orderCode });
    setFeedback(null);
  }

  function updateDraft(changes: Omit<ApprovalDraft, "code">) {
    if (selected) {
      setDraft((current) => ({
        ...(current?.code === selected.code ? current : null),
        code: selected.code,
        ...changes,
      }));
    }
  }

  const selectedCode = selected?.code ?? null;
  const selectedKind = selected?.approval_kind ?? null;
  const selectedOrderCode = selected?.order_context?.order_code ?? null;
  const selectedPaymentStatus = selected?.order_context?.payment_status ?? null;

  // Nạp bảng tính trước chiết khấu từ Backend (BR-01: không tự tính % ở Frontend).
  useEffect(() => {
    if (
      !selectedCode ||
      selectedKind !== "b2b_discount" ||
      !selectedOrderCode ||
      selectedPaymentStatus !== "pending" ||
      !discountPctValid ||
      discountPct === null
    ) {
      return;
    }
    const controller = new AbortController();
    ownerAdmin
      .previewDiscount(selectedCode, discountPct, controller.signal)
      .then((res) => setPreview(res))
      .catch(() => {
        if (!controller.signal.aborted) {
          setPreview(null);
        }
      });
    return () => controller.abort();
  }, [
    selectedCode,
    selectedKind,
    selectedOrderCode,
    selectedPaymentStatus,
    discountPct,
    discountPctValid,
  ]);

  async function handleDecision(decision: "approved" | "rejected") {
    if (!selected || decisionLockRef.current) return;
    decisionLockRef.current = true;
    const decidedCode = selected.code;
    setBusyDecision(decision);
    setFeedback(null);
    try {
      const payload: {
        reviewer_note?: string | null;
        approved_discount_pct?: number | null;
        assign_order_code?: string | null;
      } = {
        reviewer_note: note.trim() || null,
      };
      if (decision === "approved" && selected.approval_kind === "b2b_discount") {
        if (!discountPctValid || discountPct === null) {
          throw new Error("Nhập mức chiết khấu từ 1% đến 50% trước khi duyệt.");
        }
        payload.approved_discount_pct = discountPct;
      }
      if (decision === "approved" && selected.transfer) {
        payload.assign_order_code = assignOrderCode.trim() || null;
      }
      const res = await ownerAdmin.decideApproval(decidedCode, decision, payload);
      setDraft((current) => (current?.code === decidedCode ? null : current));
      if (statusFilter === "pending") {
        setActiveCode((current) => (current === decidedCode ? null : current));
      }
      setFeedback({
        code: decidedCode,
        tone: "ok",
        text: [
          res.message,
          res.order_updated ? "Đơn hàng & tồn kho đã được cập nhật đồng bộ." : "",
          res.customer_notified_sessions
            ? `Trợ lý AI đã nhắn báo kết quả cho khách (${res.customer_notified_sessions} cuộc chat).`
            : "",
        ]
          .filter(Boolean)
          .join(" "),
      });
      await onRefresh();
    } catch (err) {
      setFeedback({
        code: decidedCode,
        tone: "err",
        text: err instanceof Error ? err.message : "Không thể xử lý yêu cầu phê duyệt.",
      });
    } finally {
      decisionLockRef.current = false;
      setBusyDecision(null);
    }
  }

  const awaiting = selected ? selected.status === "pending" || selected.status === "open" : false;
  const activePct =
    preview && preview.code === selected?.code && preview.discount_pct === discountPct
      ? preview
      : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          className="grid w-full grid-cols-2 gap-1.5 sm:flex sm:w-auto sm:flex-wrap"
          role="group"
          aria-label="Lọc trạng thái phiếu duyệt"
        >
          {[
            { key: "pending", label: "Chờ duyệt" },
            { key: "approved", label: "Đã duyệt" },
            { key: "rejected", label: "Từ chối" },
            { key: "", label: "Tất cả" },
          ].map((opt) => (
            <button
              key={opt.key || "all"}
              type="button"
              aria-pressed={statusFilter === opt.key}
              onClick={() => onStatusFilterChange(opt.key)}
              className={cn(
                "press min-h-10 rounded-full border px-3.5 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:min-h-9",
                statusFilter === opt.key
                  ? "border-[var(--carbon)] bg-[var(--carbon)] text-white"
                  : "border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink-dim)] hover:text-[var(--ink)]"
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <p className="text-xs text-[var(--ink-dim)]">
          Đang hiển thị{" "}
          <span className="font-semibold text-[var(--ink)] tabular-nums">{items.length}</span> phiếu
        </p>
      </div>

      {feedback ? (
        <div
          role={feedback.tone === "err" ? "alert" : "status"}
          className={cn(
            "rounded-2xl border px-4 py-3 text-[13.5px] font-medium",
            feedback.tone === "err"
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-emerald-200 bg-emerald-50 text-emerald-800"
          )}
        >
          {!feedback.text.includes(feedback.code) ? (
            <span translate="no" className="font-mono">{feedback.code}{" "}</span>
          ) : null}
          {feedback.text}
        </div>
      ) : null}

      {items.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-[var(--line-strong)] bg-[var(--surface)] p-10 text-center">
          <p className="font-display text-lg font-bold text-[var(--ink)]">
            Hàng đợi đang trống ở bộ lọc này
          </p>
          <p className="mt-1 text-sm text-[var(--ink-dim)]">
            Khi AI phát hiện ca xin chiết khấu sỉ &gt;10%, bill nghi vấn hoặc ngoại lệ hoàn tiền,
            phiếu <span className="font-mono font-semibold text-[var(--ink)]">AP-xxxx</span> sẽ xuất
            hiện ngay tại đây.
          </p>
        </div>
      ) : (
        <div
          className={cn(
            "grid grid-cols-1 gap-4",
            !compactLayout && "lg:grid-cols-[minmax(0,0.82fr)_minmax(0,1.45fr)] lg:items-start"
          )}
        >
          {/* Danh sách hàng đợi */}
          <div className="space-y-2.5">
            <ul className="space-y-2.5">
              {items.map((item) => {
                const isSelected = selected?.code === item.code;
                const badge = STATUS_BADGE[item.status] ?? {
                  label: item.status,
                  className: "border-[var(--line)] bg-[var(--surface-warm)] text-[var(--ink-dim)]",
                };
                const kindText = KIND_LABELS[item.approval_kind] ?? item.approval_kind;
                return (
                  <li key={item.code}>
                    <button
                      type="button"
                      onClick={() => selectItem(item)}
                      className={cn(
                        "press w-full rounded-2xl border p-3.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-[var(--plum)]",
                        isSelected
                          ? "border-[var(--plum)] bg-[var(--plum-soft)]/70 shadow-xs"
                          : "border-[var(--line)] bg-[var(--surface)] hover:border-[var(--line-strong)]"
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span translate="no" className="font-mono text-sm font-bold text-[var(--ink)]">
                          {item.code}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {item.transfer ? (
                            <Badge variant="outline" className="border-sky-200 bg-sky-50 text-[11px] text-sky-800">
                              SePay chưa khớp
                            </Badge>
                          ) : null}
                          <Badge variant="outline" className={cn("text-[11px]", badge.className)}>
                            {badge.label}
                          </Badge>
                        </div>
                      </div>
                      <p className="mt-1 text-xs font-semibold text-[var(--plum-bright)]">
                        {kindText}
                      </p>
                      <p className="mt-1 line-clamp-2 text-[13px] leading-snug text-[var(--ink-dim)]">
                        {item.summary}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[var(--ink-dim)]">
                        {item.order_code ? (
                          <span translate="no" className="font-mono font-medium text-[var(--ink)]">
                            {item.order_code}
                          </span>
                        ) : null}
                        {item.requested_discount_pct ? (
                          <span className="font-semibold text-[var(--plum-bright)]">
                            Xin giảm {item.requested_discount_pct}%
                          </span>
                        ) : null}
                        {item.order_context ? (
                          <span className="tabular-nums">{formatVnd(item.order_context.total)}</span>
                        ) : null}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
            <p className="hidden px-1 text-xs text-[var(--ink-faint)] lg:block">
              Đã hiển thị {items.length} phiếu khớp bộ lọc.
            </p>
          </div>

          {/* Hồ sơ thẩm định chi tiết */}
          {selected ? (
            <section className="edge-glow rounded-3xl bg-[var(--surface)] p-5 shadow-[var(--lift-shadow)] sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--line)] pb-4">
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 translate="no" className="font-mono text-xl font-bold text-[var(--ink)]">
                      {selected.code}
                    </h3>
                    <Badge
                      variant="secondary"
                      className="bg-[var(--plum-soft)] text-xs font-semibold text-[var(--plum-bright)]"
                    >
                      {KIND_LABELS[selected.approval_kind] ?? selected.approval_kind}
                    </Badge>
                    {selected.priority === "high" || selected.priority === "urgent" ? (
                      <Badge
                        variant="outline"
                        className="border-amber-300 bg-amber-100 text-xs font-semibold text-amber-900"
                      >
                        Ưu tiên cao
                      </Badge>
                    ) : null}
                  </div>
                  <p className="text-sm leading-relaxed text-[var(--ink)]">{selected.summary}</p>
                  {(onInspectTrace || (selected.order_code && onInspectOrder)) ? (
                    <div className="flex flex-wrap gap-2 pt-1">
                      {onInspectTrace ? (
                        <button
                          type="button"
                          onClick={() => onInspectTrace(selected.code)}
                          className="press inline-flex min-h-8 items-center rounded-full border border-[var(--line-strong)] bg-[var(--paper)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum-bright)]"
                        >
                          Soi X-Ray ca này →
                        </button>
                      ) : null}
                      {selected.order_code && onInspectOrder ? (
                        <button
                          type="button"
                          onClick={() => onInspectOrder(selected.order_code!)}
                          className="press inline-flex min-h-8 items-center rounded-full border border-[var(--line-strong)] bg-[var(--paper)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum-bright)]"
                        >
                          Mở sổ đơn {selected.order_code} →
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              </div>

              {/* Trạm Đối soát Chống Bill Giả & Giao dịch SePay */}
              {selected.approval_kind === "receipt_review" ? (
                <div className="mt-4 space-y-3 rounded-2xl border border-[var(--line-strong)] bg-[var(--paper)]/70 p-4">
                  <p className="flex items-center gap-2 text-xs font-semibold text-[var(--ink)]">
                    <ScanEye className="size-4 text-[var(--plum-bright)]" aria-hidden="true" />
                    Trạm Đối soát Chống Bill Giả &amp; Sổ phụ SePay
                  </p>

                  {selected.receipt_context?.receipt_risk ? (
                    <div
                      className={cn(
                        "flex items-start gap-2 rounded-xl border px-3 py-2 text-xs font-semibold",
                        RISK_LABELS[selected.receipt_context.receipt_risk]?.tone ??
                          "border-amber-300 bg-amber-100 text-amber-900"
                      )}
                    >
                      <FileWarning className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                      <div>
                        <p>
                          {RISK_LABELS[selected.receipt_context.receipt_risk]?.label ??
                            selected.receipt_context.receipt_risk}
                        </p>
                        {selected.receipt_context.risk_reason ? (
                          <p className="mt-0.5 font-normal">{selected.receipt_context.risk_reason}</p>
                        ) : null}
                      </div>
                    </div>
                  ) : null}

                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {selected.receipt_context?.image_url ? (
                      <div className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] p-2">
                        <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-[var(--ink-dim)]">
                          <ReceiptText className="size-3.5" aria-hidden="true" />
                          Ảnh biên lai khách gửi
                        </p>
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={resolveApiAssetUrl(selected.receipt_context.image_url)}
                          alt={`Biên lai ${selected.code}`}
                          className="max-h-56 w-full rounded-lg object-contain"
                        />
                      </div>
                    ) : null}

                    {selected.transfer ? (
                      <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-3 text-xs">
                        <p className="flex items-center gap-1.5 font-semibold text-sky-900">
                          <Landmark className="size-3.5" aria-hidden="true" />
                          Giao dịch SePay tiền về chưa khớp mã đơn
                        </p>
                        <dl className="mt-2 space-y-1 text-[var(--ink-dim)]">
                          <div className="flex justify-between gap-2">
                            <dt>Mã GD:</dt>
                            <dd className="font-mono font-semibold text-[var(--ink)]">
                              {selected.transfer.tx_ref}
                            </dd>
                          </div>
                          <div className="flex justify-between gap-2">
                            <dt>Số tiền:</dt>
                            <dd className="font-bold text-[var(--ink)] tabular-nums">
                              {formatVnd(selected.transfer.amount)}
                            </dd>
                          </div>
                          <div>
                            <dt>Nội dung CK:</dt>
                            <dd className="mt-0.5 rounded bg-[var(--surface)] px-2 py-1 font-mono text-[var(--ink)]">
                              {selected.transfer.content || "(trống)"}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    ) : null}

                    {selected.receipt_context?.extracted ? (
                      <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-3 text-xs">
                        <p className="font-semibold text-[var(--ink)]">Dữ liệu Vision OCR trích xuất</p>
                        <dl className="mt-2 space-y-1 text-[var(--ink-dim)]">
                          <div className="flex justify-between gap-2">
                            <dt>Mã giao dịch:</dt>
                            <dd className="font-mono font-semibold text-[var(--ink)]">
                              {String(selected.receipt_context.extracted.tx_ref ?? "—")}
                            </dd>
                          </div>
                          <div className="flex justify-between gap-2">
                            <dt>Số tiền đọc được:</dt>
                            <dd className="font-semibold text-[var(--ink)] tabular-nums">
                              {typeof selected.receipt_context.extracted.amount === "number"
                                ? formatVnd(selected.receipt_context.extracted.amount)
                                : "—"}
                            </dd>
                          </div>
                          <div className="flex justify-between gap-2">
                            <dt>Nội dung:</dt>
                            <dd className="font-mono text-[var(--ink)]">
                              {String(selected.receipt_context.extracted.memo ?? "—")}
                            </dd>
                          </div>
                          <div className="flex justify-between gap-2">
                            <dt>Tài khoản nhận:</dt>
                            <dd className="font-mono text-[var(--ink)]">
                              {String(selected.receipt_context.extracted.receiver_account ?? "—")}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    ) : null}
                  </div>

                  {selected.receipt_context?.ledger_rows.length ? (
                    <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-3 text-xs">
                      <p className="font-semibold text-[var(--ink)]">
                        Đối chiếu sổ phụ giao dịch (khóa chống trùng mã GD)
                      </p>
                      <ul className="mt-2 space-y-1.5">
                        {selected.receipt_context.ledger_rows.map((row) => (
                          <li
                            key={`${row.tx_ref}-${row.order_code}`}
                            className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--surface-warm)] px-2.5 py-1.5"
                          >
                            <span className="font-mono font-semibold text-[var(--ink)]">
                              {row.tx_ref} → {row.order_code}
                            </span>
                            <span className="tabular-nums text-[var(--ink-dim)]">
                              {formatVnd(row.amount)} · {row.risk_status}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {selected.candidate_transfers && selected.candidate_transfers.length > 0 ? (
                    <div className="rounded-xl border border-amber-300 bg-amber-100/70 p-3 text-xs text-amber-900">
                      <p className="flex items-center gap-1.5 font-semibold">
                        <AlertTriangle className="size-3.5" aria-hidden="true" />
                        Đang có giao dịch SePay khớp số tiền chưa gán:
                      </p>
                      <div className="mt-2 flex flex-wrap gap-2">
                        {selected.candidate_transfers.map((cand) => (
                          <button
                            key={cand.approval_code}
                            type="button"
                            onClick={() => {
                              const target = items.find((it) => it.code === cand.approval_code);
                              if (target) {
                                selectItem(target, selected.order_code ?? undefined);
                              }
                            }}
                            className="press inline-flex min-h-10 items-center gap-1.5 rounded-full border border-amber-300 bg-[var(--surface)] px-3 py-1 font-semibold text-[var(--ink)] hover:border-[var(--plum)]"
                          >
                            <ArrowRightLeft className="size-3" aria-hidden="true" />
                            Mở {cand.approval_code} ({cand.tx_ref}) để gán vào {selected.order_code}
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {selected.transfer && awaiting ? (
                    <div className="rounded-xl border border-[var(--plum-border)] bg-[var(--surface)] p-3 text-xs">
                      <label className="block font-semibold text-[var(--ink)]">
                        Gán khoản tiền này vào mã đơn (bắt buộc khi Duyệt)
                      </label>
                      <input
                        type="text"
                        value={assignOrderCode}
                        onChange={(e) =>
                          updateDraft({ assignOrderCode: e.target.value.toUpperCase() })
                        }
                        placeholder="Ví dụ: DH-0005"
                        className="mt-1.5 h-11 w-full rounded-xl border border-[var(--line-strong)] bg-[var(--paper)] px-3 font-mono text-sm text-[var(--ink)] focus-visible:border-[var(--plum)] focus-visible:outline-none"
                      />
                      {selected.candidate_orders && selected.candidate_orders.length > 0 ? (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          <span className="self-center text-[var(--ink-dim)]">
                            Đơn gợi ý cùng số tiền:
                          </span>
                          {selected.candidate_orders.map((ord) => (
                            <button
                              key={ord.order_code}
                              type="button"
                              onClick={() => updateDraft({ assignOrderCode: ord.order_code })}
                              className={cn(
                                "press min-h-9 rounded-full border px-3 py-1 font-mono font-semibold",
                                assignOrderCode === ord.order_code
                                  ? "border-[var(--plum)] bg-[var(--plum)] text-white"
                                  : "border-[var(--line-strong)] bg-[var(--paper)] text-[var(--ink)]"
                              )}
                            >
                              {ord.order_code} ({formatVnd(ord.total)})
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}

              {/* Đơn hàng liên quan & tính trước chiết khấu B2B (100% Backend Decimal) */}
              {selected.order_context ? (
                <div className="mt-4 rounded-2xl border border-[var(--line)] bg-[var(--paper)]/70 p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="font-semibold text-[var(--ink)]">
                      {selected.order_context.order_status === "draft" ? (
                        "Giỏ hàng khách xin duyệt (chờ chốt đơn)"
                      ) : (
                        <>
                          Đơn hàng liên quan:{" "}
                          <span
                            translate="no"
                            className="font-mono font-bold text-[var(--plum-bright)]"
                          >
                            {selected.order_context.order_code}
                          </span>
                        </>
                      )}
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      <Badge
                        variant="outline"
                        className={
                          selected.order_context.order_status === "draft"
                            ? "border-violet-200 bg-violet-50 text-violet-800"
                            : (ORDER_STATUS_META[selected.order_context.order_status]?.className ??
                              "")
                        }
                      >
                        {selected.order_context.order_status === "draft"
                          ? "Giỏ hàng báo giá"
                          : (ORDER_STATUS_META[selected.order_context.order_status]?.label ??
                            selected.order_context.order_status)}
                      </Badge>
                      <Badge
                        variant="outline"
                        className={
                          PAYMENT_STATUS_META[selected.order_context.payment_status]?.className ?? ""
                        }
                      >
                        {PAYMENT_STATUS_META[selected.order_context.payment_status]?.label ??
                          selected.order_context.payment_status}
                      </Badge>
                    </div>
                  </div>
                  <p className="mt-1.5 text-[var(--ink-dim)]">
                    {selected.order_context.customer_name || "Khách hàng"}{" "}
                    {selected.order_context.customer_phone
                      ? `· ${selected.order_context.customer_phone}`
                      : ""}{" "}
                    ·{" "}
                    {formatPaymentMethod(
                      selected.order_context.payment_method,
                      selected.order_context.installment_months
                    )}
                  </p>
                  <ul className="mt-2.5 space-y-2 border-t border-[var(--line)] pt-2.5 text-[var(--ink-dim)]">
                    {selected.order_context.items.map((line, idx) => (
                      <li
                        key={`${line.sku}-${idx}`}
                        className="flex flex-col gap-0.5 sm:flex-row sm:items-center sm:justify-between sm:gap-2"
                      >
                        <span>
                          <span className="font-mono font-semibold text-[var(--ink)]">
                            {line.sku}
                          </span>{" "}
                          {line.name ?? ""} × {line.qty}
                        </span>
                        {typeof line.line_total === "number" ? (
                          <span className="font-medium text-[var(--ink)] tabular-nums sm:shrink-0">
                            {formatVnd(line.line_total)}
                          </span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-2.5">
                    <span className="text-[var(--ink-dim)]">
                      Tạm tính:{" "}
                      <b className="text-[var(--ink)] tabular-nums">
                        {formatVnd(selected.order_context.subtotal)}
                      </b>
                      {selected.order_context.discount > 0 ? (
                        <span className="ml-1.5 text-[var(--success)] tabular-nums">
                          (đã giảm {formatVnd(selected.order_context.discount)})
                        </span>
                      ) : null}
                    </span>
                    <span className="text-sm font-bold text-[var(--ink)] tabular-nums">
                      Tổng hiện tại: {formatVnd(selected.order_context.total)}
                    </span>
                  </div>

                  {selected.approval_kind === "refund_exception" && awaiting ? (
                    <p className="mt-2 flex items-center gap-1.5 font-medium text-[var(--plum-bright)]">
                      <PackageX className="size-3.5 shrink-0" aria-hidden="true" />
                      Duyệt phiếu này sẽ khóa sản phẩm và tự động cộng hoàn tồn kho toàn bộ SKU
                      trên.
                    </p>
                  ) : null}
                </div>
              ) : null}

              {/* Điều chỉnh % chiết khấu sỉ B2B (chỉ hiển thị số tiền từ Backend Decimal) */}
              {selected.approval_kind === "b2b_discount" && awaiting ? (
                <div className="mt-4 rounded-2xl border border-[var(--plum-border)] bg-[var(--plum-soft)]/50 p-4 text-xs">
                  <div className="flex flex-wrap items-center gap-3">
                    <label
                      htmlFor="b2b-discount-pct"
                      className="flex items-center gap-1.5 font-semibold text-[var(--ink)]"
                    >
                      <BadgePercent className="size-4 text-[var(--plum-bright)]" aria-hidden="true" />
                      Mức chiết khấu Chủ shop chốt:
                    </label>
                    <div className="relative inline-flex items-center">
                      <input
                        id="b2b-discount-pct"
                        type="number"
                        min={1}
                        max={50}
                        value={discountPct ?? ""}
                        aria-invalid={!discountPctValid}
                        onChange={(e) =>
                          updateDraft({
                            discountPct: e.target.value === "" ? null : Number(e.target.value),
                          })
                        }
                        className="h-10 w-24 rounded-xl border border-[var(--line-strong)] bg-[var(--surface)] pr-7 pl-3 text-right font-mono text-sm font-bold text-[var(--ink)] tabular-nums focus-visible:border-[var(--plum)] focus-visible:outline-none"
                      />
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute right-2.5 font-mono text-xs font-semibold text-[var(--ink-dim)]"
                      >
                        %
                      </span>
                    </div>
                  </div>
                  {!discountPctValid ? (
                    <p role="alert" className="mt-2 font-medium text-[var(--destructive)]">
                      Nhập mức chiết khấu nguyên từ 1% đến 50% để duyệt.
                    </p>
                  ) : activePct ? (
                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--plum-border)]/50 pt-2.5 text-[var(--ink)]">
                      <span>
                        Tiền giảm mới ({activePct.discount_pct}%):{" "}
                        <b className="tabular-nums text-[var(--plum-bright)]">
                          −{formatVnd(activePct.discount_vnd)}
                        </b>
                      </span>
                      <span className="text-sm font-bold tabular-nums">
                        Tổng sau duyệt: {formatVnd(activePct.total_vnd)}
                      </span>
                    </div>
                  ) : discountPct !== null && discountPct !== selected.requested_discount_pct ? (
                    <p className="mt-2 text-[var(--ink-dim)]">
                      Đang tính tổng sau chiết khấu {discountPct}%…
                    </p>
                  ) : selected.order_context?.preview_total_vnd != null ? (
                    <p className="mt-2 text-[var(--ink-dim)]">
                      Mức đề xuất {selected.requested_discount_pct}% → tổng dự kiến{" "}
                      <b className="text-[var(--ink)] tabular-nums">
                        {formatVnd(selected.order_context.preview_total_vnd)}
                      </b>
                    </p>
                  ) : null}
                </div>
              ) : null}

              {/* Ghi chú & nút Duyệt / Từ chối (khớp 44px minimum touch target mọi viewport) */}
              {awaiting ? (
                <div className="mt-5 space-y-3 border-t border-[var(--line)] pt-4">
                  <div>
                    <label
                      htmlFor="reviewer-note"
                      className="block text-xs font-semibold text-[var(--ink)]"
                    >
                      Ghi chú nội bộ của Chủ shop
                      <span className="ml-1 font-normal text-[var(--ink-dim)]">
                        (chỉ lưu ở phiếu này, không gửi cho khách)
                      </span>
                    </label>
                    <textarea
                      id="reviewer-note"
                      rows={2}
                      value={note}
                      onChange={(e) => updateDraft({ note: e.target.value })}
                      placeholder="Ghi chú cho riêng phiếu này (tùy chọn)"
                      className="mt-1.5 w-full rounded-xl border border-[var(--line-strong)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus-visible:border-[var(--plum)] focus-visible:outline-none"
                    />
                  </div>

                  <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-end">
                    <button
                      type="button"
                      disabled={busyDecision !== null}
                      onClick={() => void handleDecision("rejected")}
                      className="press inline-flex min-h-11 items-center justify-center gap-2 rounded-full border border-rose-300/70 bg-[var(--surface)] px-5 text-sm font-semibold text-[var(--destructive)] hover:border-[var(--destructive)] hover:bg-rose-500/10 focus-visible:outline-2 focus-visible:outline-[var(--destructive)] disabled:opacity-60 sm:order-1"
                    >
                      <X className="size-4" aria-hidden="true" />
                      {busyDecision === "rejected" ? "Đang từ chối…" : "Từ chối"}
                    </button>
                    <button
                      type="button"
                      disabled={
                        busyDecision !== null ||
                        (selected.approval_kind === "b2b_discount" && !discountPctValid) ||
                        (Boolean(selected.transfer) && !assignOrderCode.trim())
                      }
                      onClick={() => void handleDecision("approved")}
                      className="press inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-[var(--plum)] px-6 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] disabled:opacity-60 sm:order-2 sm:min-w-44"
                    >
                      <Check className="size-4" aria-hidden="true" />
                      {busyDecision === "approved" ? "Đang duyệt…" : "Duyệt yêu cầu"}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="mt-4 rounded-xl border border-[var(--line)] bg-[var(--paper)] p-3 text-xs text-[var(--ink-dim)]">
                  <p className="font-semibold text-[var(--ink)]">Kết quả đã chốt</p>
                  {selected.reviewer_note ? (
                    <p className="mt-1">Ghi chú: {selected.reviewer_note}</p>
                  ) : null}
                  {selected.approved_discount_pct ? (
                    <p className="mt-1">Chiết khấu chốt: {selected.approved_discount_pct}%</p>
                  ) : null}
                </div>
              )}
            </section>
          ) : effectiveCode ? (
            <section className="edge-glow flex flex-col items-center justify-center gap-3 rounded-3xl bg-[var(--surface)] p-8 text-center shadow-[var(--lift-shadow)]">
              <p className="font-display text-base font-bold text-[var(--ink)]">
                Phiếu <span className="font-mono">{effectiveCode}</span> không còn trong bộ lọc hiện tại
              </p>
              <p className="max-w-md text-xs leading-relaxed text-[var(--ink-dim)]">
                Phiếu này vừa được cập nhật trạng thái nên hệ thống giữ nguyên màn hình để tránh bấm
                nhầm sang phiếu khác.
              </p>
              <button
                type="button"
                onClick={() => {
                  setDraft(null);
                  setActiveCode(items[0]?.code ?? null);
                }}
                className="press mt-1 inline-flex min-h-10 items-center justify-center rounded-full bg-[var(--plum)] px-5 text-xs font-semibold text-white hover:bg-[var(--plum-hover)]"
              >
                Chọn phiếu kế tiếp
              </button>
            </section>
          ) : null}
        </div>
      )}
    </div>
  );
}
