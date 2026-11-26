"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Copy, PackageCheck, ShieldCheck, ShieldOff } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { OrderArtifact } from "@/lib/types";

const ORDER_STATUS_META: Record<string, { label: string; className: string }> = {
  created: {
    label: "Đã tạo đơn",
    className: "border-sky-200 bg-sky-50 text-sky-800",
  },
  confirmed: {
    label: "Đã xác nhận",
    className: "border-indigo-200 bg-indigo-50 text-indigo-800",
  },
  shipping: {
    label: "Đang giao hàng",
    className: "border-amber-200 bg-amber-50 text-amber-800",
  },
  delivered: {
    label: "Đã giao thành công",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  refund_approved: {
    label: "Đã duyệt đổi/hoàn",
    className: "border-purple-200 bg-purple-50 text-purple-800",
  },
  cancelled: {
    label: "Đã hủy",
    className: "border-rose-200 bg-rose-50 text-rose-800",
  },
};

const PAYMENT_STATUS_META: Record<string, { label: string; className: string }> = {
  pending: {
    label: "Chờ thanh toán",
    className: "border-amber-200 bg-amber-50 text-amber-800",
  },
  review_required: {
    label: "Chờ rà soát biên lai",
    className: "border-orange-200 bg-orange-50 text-orange-800",
  },
  paid: {
    label: "Đã thanh toán",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  refunded: {
    label: "Đã hoàn tiền",
    className: "border-slate-200 bg-slate-100 text-slate-700",
  },
  failed: {
    label: "Thanh toán thất bại",
    className: "border-rose-200 bg-rose-50 text-rose-700",
  },
  rejected: {
    label: "Biên lai bị từ chối",
    className: "border-rose-200 bg-rose-50 text-rose-700",
  },
};

function formatPaymentMethod(method: string, installmentMonths?: number | null): string {
  if (method === "installment") {
    return installmentMonths ? `Trả góp 0% (${installmentMonths} tháng)` : "Trả góp 0%";
  }
  if (method === "cod") {
    return "Thanh toán khi nhận hàng (COD)";
  }
  return "Chuyển khoản VietQR";
}

interface OrderCardProps {
  artifact: OrderArtifact;
}

export function OrderCard({ artifact }: OrderCardProps) {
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
      await navigator.clipboard.writeText(artifact.order_code);
      setCopied(true);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Ignore clipboard failure
    }
  }

  const orderStatus = ORDER_STATUS_META[artifact.order_status] ?? {
    label: artifact.order_status,
    className: "border-[#E4E7EC] bg-[#F8FAFC] text-[#344054]",
  };
  const paymentStatus = PAYMENT_STATUS_META[artifact.payment_status] ?? {
    label: artifact.payment_status,
    className: "border-[#E4E7EC] bg-[#F8FAFC] text-[#344054]",
  };

  return (
    <Card className="w-full max-w-md gap-3 border border-[#E4E7EC] bg-white py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
      <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-[#EAECF0] px-4 pb-2.5">
        <CardTitle className="flex min-w-0 items-center gap-1.5 text-sm font-semibold text-[#101828]">
          <PackageCheck className="size-4 shrink-0 text-[#A50064]" />
          <span className="truncate">Đơn hàng · {artifact.order_code}</span>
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

      <CardContent className="flex flex-col gap-3 px-4 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="outline" className={cn("font-medium", orderStatus.className)}>
            {orderStatus.label}
          </Badge>
          <Badge variant="outline" className={cn("font-medium", paymentStatus.className)}>
            {paymentStatus.label}
          </Badge>
        </div>

        <div className="flex flex-col gap-1 rounded-xl border border-[#EAECF0] bg-[#F9FAFB] p-3">
          <div className="flex items-center justify-between gap-2 text-[#475467]">
            <span>Phương thức</span>
            <span className="text-right font-medium text-[#101828]">
              {formatPaymentMethod(artifact.payment_method, artifact.installment_months)}
            </span>
          </div>
          {typeof artifact.subtotal === "number" &&
          typeof artifact.discount === "number" &&
          artifact.discount > 0 ? (
            <div className="flex items-center justify-between gap-2 text-[#475467]">
              <span>Tạm tính</span>
              <span className="font-medium tabular-nums">
                {artifact.subtotal.toLocaleString("vi-VN")}₫
              </span>
            </div>
          ) : null}
          {typeof artifact.discount === "number" && artifact.discount > 0 ? (
            <div className="flex items-center justify-between gap-2 text-emerald-700">
              <span>Chiết khấu</span>
              <span className="font-semibold tabular-nums">
                -{artifact.discount.toLocaleString("vi-VN")}₫
              </span>
            </div>
          ) : null}
          <div className="mt-0.5 flex items-center justify-between gap-2 border-t border-[#E4E7EC] pt-1.5 text-sm font-bold text-[#A50064]">
            <span>Tổng đơn hàng</span>
            <span className="tabular-nums">
              {(typeof artifact.total === "number" ? artifact.total : 0).toLocaleString("vi-VN")}₫
            </span>
          </div>
        </div>

        {artifact.items_warranty && artifact.items_warranty.length > 0 ? (
          <div className="flex flex-col gap-1.5">
            <div className="text-[11px] font-semibold text-[#475467]">
              Trạng thái bảo hành theo sản phẩm
            </div>
            {artifact.items_warranty.map((item, idx) => (
              <div
                key={`${item.sku}-${idx}`}
                className="flex flex-col gap-1 rounded-lg border border-[#EAECF0] bg-white px-3 py-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-medium text-[#101828]">{item.name}</div>
                    <div className="font-mono text-[10.5px] text-[#667085]">
                      {item.sku} · SL {item.qty}
                    </div>
                  </div>
                  <Badge
                    variant="outline"
                    className={cn(
                      "shrink-0 gap-1 text-[10.5px]",
                      item.in_warranty
                        ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                        : "border-slate-200 bg-slate-100 text-slate-600"
                    )}
                  >
                    {item.in_warranty ? (
                      <ShieldCheck className="size-3" />
                    ) : (
                      <ShieldOff className="size-3" />
                    )}
                    <span>
                      {item.in_warranty
                        ? `Còn BH${typeof item.warranty_remaining_days === "number" ? ` (${item.warranty_remaining_days} ngày)` : ""}`
                        : "Hết bảo hành"}
                    </span>
                  </Badge>
                </div>
                {item.exchange_1to1_eligible ? (
                  <span className="text-[11px] font-medium text-[#A50064]">
                    Đủ điều kiện đổi mới 1-1 trong 7 ngày đầu
                  </span>
                ) : null}
              </div>
            ))}
          </div>
        ) : artifact.items && artifact.items.length > 0 ? (
          <div className="flex flex-col gap-1 rounded-lg border border-[#EAECF0] bg-white px-3 py-2">
            {artifact.items.map((line, idx) => {
              const lineTotal = typeof line.line_total === "number" ? line.line_total : 0;
              return (
                <div
                  key={`${line.sku}-${idx}`}
                  className="flex items-center justify-between gap-2 border-b border-[#F2F4F7] py-1 last:border-0"
                >
                  <span className="min-w-0 truncate text-[#344054]">
                    {line.qty}x {line.name}{" "}
                    <span className="font-mono text-[10.5px] text-[#667085]">({line.sku})</span>
                  </span>
                  <span className="shrink-0 font-semibold text-[#101828] tabular-nums">
                    {lineTotal.toLocaleString("vi-VN")}₫
                  </span>
                </div>
              );
            })}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
