"use client";

import { useEffect, useRef, useState } from "react";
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
  const isPaid = artifact.payment_status === "paid";
  const isReviewRequired = artifact.payment_status === "review_required";
  const isCancelled =
    artifact.order_status === "refund_approved" || artifact.order_status === "cancelled";
  const activeZoom = zoomed && !isPaid && !isCancelled;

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
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
      triggerEl?.focus();
    };
  }, [activeZoom]);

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

  if (!safeUrl) {
    return null;
  }

  const meta = parseVietQrMetadata(artifact);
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
            className="shrink-0 border-emerald-300 bg-white text-[11px] font-semibold text-emerald-700"
          >
            {formattedAmount}
          </Badge>
        </CardHeader>
        <CardContent className="px-4 text-xs leading-relaxed text-emerald-800">
          Hệ thống đã ghi nhận đủ tiền chuyển khoản tự động. Đơn{" "}
          <strong className="font-semibold text-emerald-950">{artifact.order_code}</strong> đã
          chuyển sang trạng thái{" "}
          <strong className="font-semibold text-emerald-950">
            Đã xác nhận — chuẩn bị đóng gói &amp; gửi hàng
          </strong>
          .
        </CardContent>
      </Card>
    );
  }

  if (isCancelled) {
    return null;
  }

  return (
    <>
      <Card className="w-full max-w-md gap-3 border border-[#E4E7EC] bg-white py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
        <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-[#EAECF0] px-4 pb-2.5">
          <CardTitle className="flex min-w-0 items-center gap-1.5 text-sm font-semibold text-[#101828]">
            <QrCode className="size-4 shrink-0 text-[#A50064]" />
            <span className="truncate">VietQR · {artifact.order_code}</span>
          </CardTitle>
          <Button
            ref={triggerBtnRef}
            type="button"
            variant="ghost"
            size="xs"
            onClick={() => setZoomed(true)}
            className="shrink-0 gap-1 text-[11px] text-[#475467] hover:text-[#A50064]"
            aria-label="Phóng to mã VietQR"
          >
            <ZoomIn className="size-3" />
            <span>Phóng to</span>
          </Button>
        </CardHeader>

        <CardContent className="flex flex-col gap-3 px-4 sm:flex-row sm:items-start">
          <div className="flex flex-col items-center gap-2 sm:shrink-0">
            <button
              type="button"
              onClick={() => setZoomed(true)}
              className="group relative block overflow-hidden rounded-xl border border-[#EAECF0] bg-white p-1.5 focus:outline-none focus:ring-2 focus:ring-[#A50064]/40"
              title="Bấm để phóng to mã VietQR"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={safeUrl}
                alt={`VietQR ${artifact.order_code}`}
                className="size-40 object-contain transition group-hover:scale-[1.02]"
              />
              <span className="pointer-events-none absolute right-1.5 bottom-1.5 rounded bg-[#101828]/75 px-1.5 py-0.5 text-[10px] font-medium text-white opacity-0 transition group-hover:opacity-100">
                Phóng to
              </span>
            </button>

            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[#E4E7EC] bg-[#F9FAFB] px-2.5 text-[11px] font-medium text-[#344054] transition hover:border-[#A50064]/40 hover:bg-[#FDF2F8] hover:text-[#A50064]"
            >
              <ExternalLink className="size-3" />
              <span>Mở ảnh QR</span>
            </a>
          </div>

          <div className="flex min-w-0 flex-1 flex-col gap-2 text-xs">
            {meta.bankLabel || meta.accountName ? (
              <div className="flex items-start gap-2 rounded-lg border border-[#EAECF0] bg-[#F8FAFC] px-2.5 py-2">
                <Building2 className="mt-0.5 size-3.5 shrink-0 text-[#667085]" />
                <div className="min-w-0">
                  {meta.bankLabel ? (
                    <div className="font-semibold text-[#101828]">{meta.bankLabel}</div>
                  ) : null}
                  {meta.accountName ? (
                    <div className="truncate text-[11px] text-[#667085]">{meta.accountName}</div>
                  ) : null}
                </div>
              </div>
            ) : null}

            {meta.accountNo ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-[#EAECF0] bg-white px-2.5 py-1.5">
                <div className="min-w-0">
                  <div className="text-[10.5px] text-[#667085]">Số tài khoản</div>
                  <div className="truncate font-mono text-xs font-semibold text-[#101828]">
                    {meta.accountNo}
                  </div>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => void handleCopy("account", meta.accountNo)}
                  className="shrink-0 gap-1 border-[#E4E7EC] text-[11px] text-[#344054]"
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

            <div className="flex items-center justify-between gap-2 rounded-lg border border-[#FBCFE8] bg-[#FDF2F8]/60 px-2.5 py-1.5">
              <div className="min-w-0">
                <div className="text-[10.5px] text-[#880052]">Số tiền chuyển khoản</div>
                <div className="truncate text-sm font-bold text-[#A50064] tabular-nums">
                  {formattedAmount}
                </div>
              </div>
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() => void handleCopy("amount", String(safeAmount))}
                className="shrink-0 gap-1 border-[#FBCFE8] bg-white text-[11px] text-[#A50064] hover:bg-[#FDF2F8]"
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

            <div className="flex items-center justify-between gap-2 rounded-lg border border-[#EAECF0] bg-white px-2.5 py-1.5">
              <div className="min-w-0">
                <div className="text-[10.5px] text-[#667085]">Nội dung CK</div>
                <div className="truncate font-mono text-xs font-semibold text-[#101828]">
                  {meta.addInfo}
                </div>
              </div>
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() => void handleCopy("memo", meta.addInfo)}
                className="shrink-0 gap-1 border-[#E4E7EC] text-[11px] text-[#344054]"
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

        <div className="mx-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#EAECF0] pt-2.5 text-[11px]">
          <div className="flex min-w-0 items-center gap-1.5 text-[#475467]">
            <span
              className={`size-2 shrink-0 rounded-full ${
                isReviewRequired ? "bg-amber-500" : "animate-pulse bg-emerald-500"
              }`}
            />
            <span className="truncate">
              {isReviewRequired
                ? "Đang chờ chủ shop đối soát khoản chuyển lệch"
                : "Tự động xác nhận ngay khi tiền vào tài khoản"}
            </span>
          </div>

          {artifact.allow_simulation ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              disabled={simulating}
              onClick={() => void handleSimulatePayment()}
              className="shrink-0 gap-1 border-[#FBCFE8] bg-[#FDF2F8]/70 text-[11px] font-medium text-[#A50064] hover:bg-[#FDF2F8]"
            >
              {simulating ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Zap className="size-3" />
              )}
              <span>{simulating ? "Đang báo có..." : "Giả lập tiền về"}</span>
            </Button>
          ) : null}
        </div>
        {simError ? (
          <div className="px-4 text-[11px] font-medium text-rose-600">{simError}</div>
        ) : null}
      </Card>

      {activeZoom ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Mã VietQR đơn ${artifact.order_code}`}
          onClick={() => setZoomed(false)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/70 p-4 backdrop-blur-[1px]"
        >
          <div
            ref={dialogRef}
            onClick={(e) => e.stopPropagation()}
            className="relative w-full max-w-md rounded-2xl border border-[#E4E7EC] bg-white p-5 shadow-xl"
          >
            <div className="flex items-center justify-between gap-2 pb-3">
              <div className="flex min-w-0 items-center gap-2">
                <QrCode className="size-5 shrink-0 text-[#A50064]" />
                <div className="min-w-0">
                  <div className="truncate text-sm font-bold text-[#101828]">
                    Quét mã VietQR · {artifact.order_code}
                  </div>
                  <div className="truncate text-xs text-[#667085]">
                    {meta.bankLabel ? `${meta.bankLabel} · ` : ""}
                    {meta.accountNo ? `STK ${meta.accountNo} · ` : ""}
                    ND: <strong className="text-[#101828]">{meta.addInfo}</strong>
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
                className="size-8 shrink-0 p-0 text-[#475467]"
              >
                <X className="size-4" />
              </Button>
            </div>

            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={safeUrl}
              alt={`VietQR ${artifact.order_code}`}
              className="mx-auto max-h-[60vh] w-full rounded-lg border border-[#EAECF0] object-contain p-1"
            />

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <span className="text-lg font-bold text-[#A50064] tabular-nums">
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
                  className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#A50064] px-3 text-xs font-medium text-white transition hover:bg-[#8A0053]"
                >
                  <ExternalLink className="size-3.5" />
                  <span>Mở tab mới</span>
                </a>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
