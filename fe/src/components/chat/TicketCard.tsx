"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Copy, LifeBuoy, MessageSquareText } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { TicketArtifact } from "@/lib/types";

const TICKET_STATUS_META: Record<string, { label: string; className: string }> = {
  open: {
    label: "Đang mở",
    className: "border-sky-200 bg-sky-50 text-sky-800",
  },
  in_progress: {
    label: "Đang xử lý",
    className: "border-amber-200 bg-amber-50 text-amber-800",
  },
  resolved: {
    label: "Đã xử lý",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  closed: {
    label: "Đã đóng",
    className: "border-slate-200 bg-slate-100 text-slate-700",
  },
};

const PRIORITY_META: Record<string, { label: string; className: string }> = {
  low: { label: "Ưu tiên thấp", className: "border-slate-200 bg-slate-50 text-slate-600" },
  normal: { label: "Tiêu chuẩn", className: "border-[#E4E7EC] bg-[#F8FAFC] text-[#475467]" },
  high: { label: "Ưu tiên cao", className: "border-amber-200 bg-amber-50 text-amber-800" },
  urgent: { label: "Khẩn cấp", className: "border-rose-200 bg-rose-50 text-rose-700" },
};

interface TicketCardProps {
  artifact: TicketArtifact;
}

export function TicketCard({ artifact }: TicketCardProps) {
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

  const statusMeta = TICKET_STATUS_META[artifact.status] ?? {
    label: artifact.status,
    className: "border-[#E4E7EC] bg-[#F8FAFC] text-[#344054]",
  };
  const priorityMeta = PRIORITY_META[artifact.priority] ?? PRIORITY_META.normal;
  const commentCount = typeof artifact.comment_count === "number" ? artifact.comment_count : 1;
  const latestComment = artifact.latest_comment?.trim() || null;

  return (
    <Card className="w-full max-w-md gap-3 border border-[#E4E7EC] bg-white py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
      <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-[#EAECF0] px-4 pb-2.5">
        <CardTitle className="flex min-w-0 items-center gap-1.5 text-sm font-semibold text-[#101828]">
          <LifeBuoy className="size-4 shrink-0 text-[#A50064]" />
          <span className="truncate">Phiếu bảo hành · {artifact.code}</span>
        </CardTitle>
        <Button
          type="button"
          variant="outline"
          size="xs"
          onClick={() => void handleCopyCode()}
          className="shrink-0 gap-1 border-[#E4E7EC] text-[11px] text-[#344054]"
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
          <Badge variant="outline" className={cn("font-medium", priorityMeta.className)}>
            {priorityMeta.label}
          </Badge>
          {artifact.action === "updated" ? (
            <Badge
              variant="secondary"
              className="bg-[#FDF2F8] text-[11px] font-medium text-[#A50064]"
            >
              Đã gộp phiếu cũ
            </Badge>
          ) : null}
          {artifact.order_code ? (
            <Badge
              variant="outline"
              className="border-[#E4E7EC] bg-white font-mono text-[11px] text-[#344054]"
            >
              Đơn {artifact.order_code}
            </Badge>
          ) : null}
        </div>

        <p className="rounded-lg border border-[#EAECF0] bg-[#F8FAFC] px-3 py-2 leading-relaxed text-[#344054]">
          {artifact.summary}
        </p>

        {latestComment && latestComment !== artifact.summary ? (
          <div className="rounded-lg border border-[#FBCFE8]/70 bg-[#FDF2F8]/50 px-3 py-2 text-[11.5px] text-[#880052]">
            <span className="font-semibold">Cập nhật mới nhất: </span>
            {latestComment}
          </div>
        ) : null}

        <div className="flex items-center gap-1.5 text-[11px] text-[#667085]">
          <MessageSquareText className="size-3.5 shrink-0" />
          <span>{commentCount} lượt ghi nhận sự cố trên phiếu</span>
        </div>
      </CardContent>
    </Card>
  );
}
