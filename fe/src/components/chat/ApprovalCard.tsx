"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ClipboardCheck, Copy, Percent } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { ApprovalArtifact } from "@/lib/types";

const APPROVAL_STATUS_META: Record<string, { label: string; className: string }> = {
  pending: {
    label: "Chờ chủ shop duyệt",
    className: "border-amber-200 bg-amber-50 text-amber-800",
  },
  open: {
    label: "Chờ chủ shop duyệt",
    className: "border-amber-200 bg-amber-50 text-amber-800",
  },
  approved: {
    label: "Chủ shop đã duyệt",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  rejected: {
    label: "Đã từ chối",
    className: "border-rose-200 bg-rose-50 text-rose-700",
  },
};

const APPROVAL_KIND_LABELS: Record<string, string> = {
  b2b_discount: "Giảm giá sỉ B2B > 10%",
  receipt_review: "Rà soát biên lai chuyển khoản",
  refund_exception: "Ngoại lệ đổi trả / hoàn tiền",
};

const APPROVAL_PRIORITY_META: Record<string, { label: string; className: string }> = {
  high: { label: "Ưu tiên cao", className: "border-amber-200 bg-amber-50 text-amber-800" },
  urgent: { label: "Khẩn cấp", className: "border-rose-200 bg-rose-50 text-rose-700" },
};

interface ApprovalCardProps {
  artifact: ApprovalArtifact;
}

export function ApprovalCard({ artifact }: ApprovalCardProps) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  async function handleCopyCode() {
    try {
      await navigator.clipboard.writeText(artifact.code);
      setCopied(true);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Ignore clipboard failure
    }
  }

  const statusMeta = APPROVAL_STATUS_META[artifact.status] ?? {
    label: artifact.status,
    className: "border-[var(--line-strong)] bg-[var(--surface-warm)] text-[var(--ink-dim)]",
  };
  const kindLabel = APPROVAL_KIND_LABELS[artifact.approval_kind] ?? artifact.approval_kind;
  const priorityMeta = APPROVAL_PRIORITY_META[artifact.priority] ?? null;

  return (
    <Card className="w-full max-w-md gap-3 border border-[var(--line-strong)] bg-[var(--surface)] py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
      <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-[var(--line-strong)] px-4 pb-2.5">
        <CardTitle className="flex min-w-0 flex-wrap items-center gap-1.5 text-sm font-semibold text-[var(--ink)]">
          <ClipboardCheck className="size-4 shrink-0 text-[var(--plum)]" />
          <span className="whitespace-nowrap">Phê duyệt</span>
          <span
            translate="no"
            className="shrink-0 rounded bg-[var(--plum-soft)] px-1.5 py-0.5 font-mono text-xs font-bold text-[var(--plum)]"
          >
            {artifact.code}
          </span>
        </CardTitle>
        <Button
          type="button"
          variant="outline"
          size="xs"
          onClick={() => void handleCopyCode()}
          className="shrink-0 gap-1 border-[var(--line-strong)] text-[11px] text-[var(--ink-dim)]"
        >
          {copied ? <Check className="size-3 text-emerald-600" /> : <Copy className="size-3" />}
          <span>{copied ? "Đã chép" : "Chép mã"}</span>
        </Button>
      </CardHeader>

      <CardContent className="flex flex-col gap-2.5 px-4 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="outline" className={cn("font-medium", statusMeta.className)}>
            {statusMeta.label}
          </Badge>
          <Badge
            variant="secondary"
            className="bg-[var(--plum-soft)] text-[11px] font-medium text-[var(--plum)]"
          >
            {kindLabel}
          </Badge>
          {priorityMeta ? (
            <Badge variant="outline" className={cn("font-medium", priorityMeta.className)}>
              {priorityMeta.label}
            </Badge>
          ) : null}
          {artifact.action === "updated" ? (
            <Badge
              variant="outline"
              className="border-[var(--plum-border)] bg-[var(--plum-soft)]/70 text-[11px] font-medium text-[var(--plum)]"
            >
              Đã cập nhật yêu cầu
            </Badge>
          ) : null}
          {artifact.order_code ? (
            <Badge
              variant="outline"
              className="border-[var(--line-strong)] bg-[var(--surface)] font-mono text-[11px] text-[var(--ink-dim)]"
            >
              Đơn {artifact.order_code}
            </Badge>
          ) : null}
          {artifact.status === "approved" && typeof artifact.approved_discount_pct === "number" ? (
            <Badge variant="outline" className={cn("gap-0.5 font-semibold", statusMeta.className)}>
              <Percent className="size-3" />
              <span>Đã duyệt {artifact.approved_discount_pct}%</span>
            </Badge>
          ) : typeof artifact.requested_discount_pct === "number" ? (
            <Badge
              variant="outline"
              className="gap-0.5 border-amber-200 bg-amber-50/70 text-[11px] font-semibold text-amber-800"
            >
              <Percent className="size-3" />
              <span>Đề xuất {artifact.requested_discount_pct}%</span>
            </Badge>
          ) : null}
        </div>

        <p className="rounded-lg border border-[var(--line-strong)] bg-[var(--surface-warm)] px-3 py-2 leading-relaxed text-[var(--ink-dim)]">
          {artifact.summary}
        </p>
        <div role="status" aria-live="polite">
          {artifact.customer_message ? (
            <p className="font-medium leading-relaxed text-[var(--ink)]">
              {artifact.customer_message}
            </p>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
