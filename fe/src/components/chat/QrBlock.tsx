"use client";

import { useEffect, useRef, useState, type MouseEvent } from "react";
import { createPortal } from "react-dom";
import {
  Building2,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Loader2,
  QrCode,
  X,
  Zap,
  ZoomIn,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { QrArtifact } from "@/lib/types";

const BANK_NAMES: Record<string, string> = {
  "970422": "MB Bank",
  "970436": "Vietcombank",
  "970407": "Techcombank",
  "970416": "ACB",
  "970418": "BIDV",
  "970415": "VietinBank",
  "970432": "VPBank",
  "970423": "TPBank",
  "970403": "Sacombank",
  "970405": "Agribank",
  "970448": "OCB",
  "970437": "HDBank",
  "970441": "VIB",
  "970443": "SHB",
};

function isSafeQrUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && parsed.hostname === "img.vietqr.io";
  } catch {
    return false;
  }
}

function parseVietQrMetadata(artifact: QrArtifact) {
  let bankId = artifact.bank_id?.trim() || "";
  let accountNo = artifact.account_no?.trim() || "";
  let accountName = artifact.account_name?.trim() || "";
  let addInfo = artifact.add_info?.trim() || artifact.order_code;

  try {
    const parsed = new URL(artifact.url);
    const match = parsed.pathname.match(/^\/image\/([^-/.]+)-([^-/.]+)-/i);
    if (match) {
      if (!bankId) {
        bankId = decodeURIComponent(match[1]);
      }
      if (!accountNo) {
        accountNo = decodeURIComponent(match[2]);
      }
    }
    if (!accountName) {
      accountName = parsed.searchParams.get("accountName")?.trim() || "";
    }
    const urlAddInfo = parsed.searchParams.get("addInfo")?.trim();
    if (!artifact.add_info && urlAddInfo) {
      addInfo = urlAddInfo;
    }
  } catch {
    // Keep artifact fallback values
  }

  const bankLabel = bankId ? BANK_NAMES[bankId] ?? `Ngân hàng ${bankId}` : null;
  return { bankId, bankLabel, accountNo, accountName, addInfo };
}

type CopyField = "account" | "amount" | "memo";
const TRANSFER_NOTICE = "Thông tin thanh toán. Vui lòng chuyển tiền.";

interface QrBlockProps {
  artifact: QrArtifact;
  onSimulatePayment?: (orderCode: string) => Promise<void>;
}

export function QrBlock({ artifact, onSimulatePayment }: QrBlockProps) {
  const [copiedField, setCopiedField] = useState<CopyField | null>(null);
  const [zoomed, setZoomed] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [simError, setSimError] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const triggerBtnRef = useRef<HTMLButtonElement | null>(null);
  const safeUrl = isSafeQrUrl(artifact.url) ? artifact.url : null;
  const meta = parseVietQrMetadata(artifact);
  const isDemo = artifact.is_demo === true;
  const hasTransferDetails = Boolean(safeUrl && (isDemo || (
    meta.accountNo && !/^0+$/.test(meta.accountNo) && meta.accountName.toLowerCase() !== "techdesk demo"
  )));
  const isPaid = artifact.payment_status === "paid";
  const isReviewRequired = artifact.payment_status === "review_required";
  const isCancelled =
    artifact.order_status === "refund_approved" || artifact.order_status === "cancelled";
  const activeZoom = zoomed && hasTransferDetails && !isPaid && !isCancelled;

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!activeZoom) {
      return;
    }
    const triggerEl = triggerBtnRef.current;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopImmediatePropagation();
        setZoomed(false);
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusable = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
          )
        );
        if (focusable.length === 0) {
          e.preventDefault();
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown, true);
      triggerEl?.focus();
    };
  }, [activeZoom]);

  function openZoom(event: MouseEvent<HTMLButtonElement>) {
    triggerBtnRef.current = event.currentTarget;
    setZoomed(true);
  }

  async function handleSimulatePayment() {
    if (simulating || isPaid || !onSimulatePayment) {
      return;
    }
    setSimulating(true);
    setSimError(null);
    try {
      await onSimulatePayment(artifact.order_code);
    } catch (err) {
      setSimError(err instanceof Error ? err.message : "Không thể giả lập thanh toán.");
    } finally {
      setSimulating(false);
    }
  }

  async function handleCopy(field: CopyField, value: string) {
    if (!value) {
      return;
    }
    try {
      await navigator.clipboard.writeText(value);
      setCopiedField(field);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => setCopiedField(null), 1600);
    } catch {
      // Clipboard may be unavailable outside secure contexts
    }
  }

  const safeAmount = typeof artifact.amount === "number" ? artifact.amount : 0;
  const formattedAmount = `${safeAmount.toLocaleString("vi-VN")}₫`;

  if (isPaid) {
    return (
      <Card className="w-full max-w-md gap-2.5 border border-emerald-200 bg-emerald-50/60 py-3.5 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
        <CardHeader className="flex flex-row items-center justify-between gap-2 px-4 pb-1">
          <CardTitle className="flex min-w-0 items-center gap-2 text-sm font-semibold text-emerald-900">
            <CheckCircle2 className="size-4 shrink-0 text-emerald-600" />
            <span className="truncate">Đã nhận thanh toán · {artifact.order_code}</span>
          </CardTitle>
          <Badge
            variant="outline"
            className="shrink-0 border-emerald-300 bg-[var(--surface)] text-[11px] font-semibold text-emerald-700"
          >
            {formattedAmount}
          </Badge>
        </CardHeader>
        <CardContent className="px-4 text-xs leading-relaxed text-emerald-800">
          Shop đã ghi nhận thanh toán cho đơn hàng này.
        </CardContent>
      </Card>
    );
  }

  if (isCancelled) {
    return null;
  }

  const simulationButton = artifact.allow_simulation && onSimulatePayment ? (
    <Button
      type="button"
      variant="outline"
      size="xs"
      disabled={simulating}
      onClick={() => void handleSimulatePayment()}
      className="w-fit shrink-0 gap-1 border-[var(--plum-border)] bg-[var(--plum-soft)]/70 text-[11px] font-medium text-[var(--plum)] hover:bg-[var(--plum-soft)]"
    >
      {simulating ? <Loader2 className="size-3 animate-spin" /> : <Zap className="size-3" />}
      <span>{simulating ? "Đang báo có..." : "Giả lập tiền về"}</span>
    </Button>
  ) : null;

  if (!hasTransferDetails || !safeUrl) {
    return (
      <Card className="w-full max-w-md gap-2.5 border border-[var(--line-strong)] bg-[var(--surface)] py-3.5 ring-0">
        <CardHeader className="px-4">
          <CardTitle className="text-sm font-semibold text-[var(--ink)]">
            {isReviewRequired ? "Đang đối soát giao dịch" : "Chờ thông tin thanh toán"} · {artifact.order_code}
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2 px-4 text-sm leading-relaxed text-[var(--ink-dim)]">
          <p>{isReviewRequired
            ? "Shop đang kiểm tra giao dịch. Vui lòng chờ kết quả đối soát."
            : "Thông tin chuyển khoản đang được cập nhật. Vui lòng chờ shop thông báo trước khi thanh toán."}</p>
          {simulationButton}
          {simError ? <p role="alert">{simError}</p> : null}
        </CardContent>
      </Card>
    );
  }

  return (
    <>
      <Card className="w-full max-w-md gap-3 border border-[var(--line-strong)] bg-[var(--surface)] py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
        <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-[var(--line-strong)] px-4 pb-2.5">
          <CardTitle className="flex min-w-0 items-center gap-1.5 text-sm font-semibold text-[var(--ink)]">
            <QrCode className="size-4 shrink-0 text-[var(--plum)]" />
            <span>VietQR · {artifact.order_code}</span>
          </CardTitle>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={openZoom}
            className="shrink-0 gap-1 text-[11px] text-[var(--ink-dim)] hover:text-[var(--plum)]"
            aria-label="Phóng to mã VietQR"
          >
            <ZoomIn className="size-3" />
            <span>Phóng to</span>
          </Button>
        </CardHeader>

        {isDemo ? (
          <p className="mx-4 text-sm font-medium text-[var(--ink)]">
            {TRANSFER_NOTICE}
          </p>
        ) : null}
        <CardContent className="flex flex-col gap-3 px-4 @lg:flex-row @lg:items-start">
          <div className="flex flex-col items-center gap-2 @lg:shrink-0">
            <button
              type="button"
              onClick={openZoom}
              className="group relative block overflow-hidden rounded-xl border border-[var(--line-strong)] bg-white p-1.5 focus:outline-none focus:ring-2 focus:ring-[var(--plum)]/40"
              title="Bấm để phóng to mã VietQR"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={safeUrl}
                alt={`VietQR ${artifact.order_code}`}
                className="size-40 object-contain transition group-hover:scale-[1.02]"
              />
              <span className="pointer-events-none absolute right-1.5 bottom-1.5 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-white opacity-0 transition group-hover:opacity-100">
                Phóng to
              </span>
            </button>

            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[var(--line-strong)] bg-[var(--surface-warm)] px-2.5 text-[11px] font-medium text-[var(--ink-dim)] transition hover:border-[var(--plum)]/40 hover:bg-[var(--plum-soft)] hover:text-[var(--plum)]"
            >
              <ExternalLink className="size-3" />
              <span>Mở ảnh QR</span>
            </a>
          </div>

          <div className="flex min-w-0 flex-1 flex-col gap-2 text-xs">
            {meta.bankLabel || meta.accountName ? (
              <div className="flex items-start gap-2 rounded-lg border border-[var(--line-strong)] bg-[var(--surface-warm)] px-2.5 py-2">
                <Building2 className="mt-0.5 size-3.5 shrink-0 text-[var(--ink-dim)]" />
                <div className="min-w-0">
                  {meta.bankLabel ? (
                    <div className="font-semibold text-[var(--ink)]">{meta.bankLabel}</div>
                  ) : null}
                  {meta.accountName ? (
                    <div className="truncate text-[11px] text-[var(--ink-dim)]">{meta.accountName}</div>
                  ) : null}
                </div>
              </div>
            ) : null}

            {meta.accountNo ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 py-1.5">
                <div className="min-w-0">
                  <div className="text-[10.5px] text-[var(--ink-dim)]">Số tài khoản</div>
                  <div className="truncate font-mono text-xs font-semibold text-[var(--ink)]">
                    {meta.accountNo}
                  </div>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => void handleCopy("account", meta.accountNo)}
                  className="shrink-0 gap-1 border-[var(--line-strong)] text-[11px] text-[var(--ink-dim)]"
                  aria-label="Sao chép số tài khoản"
                >
                  {copiedField === "account" ? (
                    <Check className="size-3 text-emerald-600" />
                  ) : (
                    <Copy className="size-3" />
                  )}
                  <span>{copiedField === "account" ? "Đã chép" : "Chép"}</span>
                </Button>
              </div>
            ) : null}

            <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--plum-border)] bg-[var(--plum-soft)]/60 px-2.5 py-1.5">
              <div className="min-w-0">
                <div className="text-[10.5px] text-[var(--plum-hover)]">Số tiền chuyển khoản</div>
                <div className="truncate text-sm font-bold text-[var(--plum)] tabular-nums">
                  {formattedAmount}
                </div>
              </div>
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() => void handleCopy("amount", String(safeAmount))}
                className="shrink-0 gap-1 border-[var(--plum-border)] bg-[var(--surface)] text-[11px] text-[var(--plum)] hover:bg-[var(--plum-soft)]"
                aria-label="Sao chép số tiền"
              >
                {copiedField === "amount" ? (
                  <Check className="size-3 text-emerald-600" />
                ) : (
                  <Copy className="size-3" />
                )}
                <span>{copiedField === "amount" ? "Đã chép" : "Chép"}</span>
              </Button>
            </div>

            <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 py-1.5">
              <div className="min-w-0">
                <div className="text-[10.5px] text-[var(--ink-dim)]">Nội dung CK</div>
                <div className="truncate font-mono text-xs font-semibold text-[var(--ink)]">
                  {meta.addInfo}
                </div>
              </div>
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() => void handleCopy("memo", meta.addInfo)}
                className="shrink-0 gap-1 border-[var(--line-strong)] text-[11px] text-[var(--ink-dim)]"
                aria-label="Sao chép nội dung chuyển khoản"
              >
                {copiedField === "memo" ? (
                  <Check className="size-3 text-emerald-600" />
                ) : (
                  <Copy className="size-3" />
                )}
                <span>{copiedField === "memo" ? "Đã chép" : "Chép"}</span>
              </Button>
            </div>
          </div>
        </CardContent>

        <div className="mx-4 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line-strong)] pt-2.5 text-xs">
          <span className="text-[var(--ink-dim)]">
            {isReviewRequired
              ? "Shop đang đối soát giao dịch. Vui lòng chờ kết quả."
              : isDemo ? null : "Shop sẽ đối chiếu giao dịch trước khi xử lý đơn."}
          </span>
          {simulationButton}
        </div>
        {simError ? (
          <div className="px-4 text-[11px] font-medium text-rose-600">{simError}</div>
        ) : null}
      </Card>

      {activeZoom ? createPortal(
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Mã VietQR đơn ${artifact.order_code}`}
          onClick={() => setZoomed(false)}
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 backdrop-blur-[1px]"
        >
          <div
            ref={dialogRef}
            onClick={(e) => e.stopPropagation()}
            className="relative max-h-full w-full max-w-md overflow-y-auto rounded-2xl border border-[var(--line-strong)] bg-[var(--surface)] p-5 text-[var(--ink)] shadow-xl"
          >
            <div className="flex items-center justify-between gap-2 pb-3">
              <div className="flex min-w-0 items-center gap-2">
                <QrCode className="size-5 shrink-0 text-[var(--plum)]" />
                <div className="min-w-0">
                  <div className="truncate text-sm font-bold text-[var(--ink)]">
                    VietQR · {artifact.order_code}
                  </div>
                  <div className="truncate text-xs text-[var(--ink-dim)]">
                    {meta.bankLabel ? `${meta.bankLabel} · ` : ""}
                    {meta.accountNo ? `STK ${meta.accountNo} · ` : ""}
                    ND: <strong className="text-[var(--ink)]">{meta.addInfo}</strong>
                  </div>
                </div>
              </div>
              <Button
                ref={closeBtnRef}
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setZoomed(false)}
                aria-label="Đóng"
                className="size-8 shrink-0 p-0 text-[var(--ink-dim)]"
              >
                <X className="size-4" />
              </Button>
            </div>
            {isDemo ? <p className="mb-2 text-sm">{TRANSFER_NOTICE}</p> : null}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={safeUrl}
              alt={`VietQR ${artifact.order_code}`}
              className="mx-auto max-h-[60vh] w-full rounded-lg border border-[var(--line-strong)] object-contain p-1"
            />

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <span className="text-lg font-bold text-[var(--plum)] tabular-nums">
                {formattedAmount}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void handleCopy("memo", meta.addInfo)}
                  className="gap-1.5 text-xs"
                >
                  {copiedField === "memo" ? (
                    <Check className="size-3.5 text-emerald-600" />
                  ) : (
                    <Copy className="size-3.5" />
                  )}
                  <span>{copiedField === "memo" ? "Đã chép mã" : "Chép nội dung CK"}</span>
                </Button>
                <a
                  href={safeUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[var(--plum)] px-3 text-xs font-medium text-white transition hover:bg-[var(--plum-hover)]"
                >
                  <ExternalLink className="size-3.5" />
                  <span>Mở tab mới</span>
                </a>
              </div>
            </div>
          </div>
        </div>,
        document.body,
      ) : null}
    </>
  );
}
