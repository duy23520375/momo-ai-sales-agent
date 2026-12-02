"use client";

import { useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, CreditCard, ReceiptText } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth";
import type { QuoteArtifact } from "@/lib/types";

interface QuoteTableProps {
  artifact: QuoteArtifact;
  onActionPrompt?: (prompt: string) => void;
  disabled?: boolean;
}

const VN_PHONE_RE = /^(?:\+?84|0)[35789]\d{8}$/;

function cleanPhone(raw: string): string {
  return raw.replace(/[\s.\-()]/g, "");
}

function formatQuoteWarning(warning: string): string {
  const parts = warning.split(":");
  const code = parts[0];
  const target = parts[1] ?? "";

  if (code === "OUT_OF_STOCK") {
    return `Sản phẩm ${target} hiện tạm hết hàng.`;
  }
  if (code === "INSUFFICIENT_STOCK") {
    const availPart = parts.find((p) => p.startsWith("available="));
    const avail = availPart ? availPart.slice("available=".length) : "0";
    return `Mã ${target} hiện chỉ còn ${avail} sản phẩm trong kho.`;
  }
  if (code === "UNKNOWN_SKU") {
    return `Không tìm thấy mã sản phẩm ${target} trong hệ thống.`;
  }
  if (code === "INVALID_ITEM") {
    return `Thông tin số lượng hoặc mã ${target || "sản phẩm"} chưa hợp lệ.`;
  }
  if (code === "INSTALLMENT_NOT_ELIGIBLE") {
    const minPart = parts.find((p) => p.startsWith("min_total="));
    if (minPart) {
      const minTotal = Number(minPart.slice("min_total=".length));
      const formatted = Number.isFinite(minTotal) ? minTotal.toLocaleString("vi-VN") : "1.500.000";
      return `Trả góp 0% áp dụng cho đơn từ ${formatted}₫ trở lên.`;
    }
    const monthsPart = parts.find((p) => p.startsWith("months="));
    const months = monthsPart ? monthsPart.slice("months=".length) : "";
    return months
      ? `Trả góp 0% chỉ hỗ trợ kỳ hạn 3 hoặc 6 tháng (chưa hỗ trợ ${months} tháng).`
      : "Đơn hàng chưa đủ điều kiện trả góp 0%.";
  }
  return warning;
}

export function QuoteTable({ artifact, onActionPrompt, disabled = false }: QuoteTableProps) {
  const session = useAuth();
  const [showOrderForm, setShowOrderForm] = useState(false);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [address, setAddress] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const lines = Array.isArray(artifact.lines) ? artifact.lines : [];
  const warnings = Array.isArray(artifact.warnings) ? artifact.warnings : [];
  const subtotal = typeof artifact.subtotal === "number" ? artifact.subtotal : 0;
  const discount = typeof artifact.discount === "number" ? artifact.discount : 0;
  const total = typeof artifact.total === "number" ? artifact.total : 0;

  const hasHardWarning = warnings.some(
    (w) => w.startsWith("OUT_OF_STOCK") || w.startsWith("UNKNOWN_SKU") || w.startsWith("INSUFFICIENT_STOCK")
  );
  const canAct = Boolean(onActionPrompt && lines.length > 0 && !hasHardWarning);
  const itemSummary = lines.map((l) => `${l.qty} × ${l.sku}`).join(", ");
  const paymentPlanText = artifact.installment
    ? `trả góp 0% ${artifact.installment.months} tháng`
    : "chuyển khoản VietQR";
  const authedAddress = session.status === "authed" ? session.customer.address?.trim() ?? "" : "";

  function handleCheckoutClick() {
    if (!onActionPrompt || disabled) {
      return;
    }
    if (session.status === "authed" && authedAddress) {
      onActionPrompt(
        `Mình đồng ý chốt đơn theo báo giá (${itemSummary}), hình thức ${paymentPlanText}, giao về địa chỉ đã lưu (${authedAddress}). Nhờ shop lên tóm tắt đơn để mình xác nhận nhé.`
      );
      return;
    }
    if (!showOrderForm && session.status === "authed") {
      if (!name) {
        setName(session.customer.name);
      }
      if (!phone) {
        setPhone(session.customer.phone);
      }
    }
    setFormError(null);
    setShowOrderForm((prev) => !prev);
  }

  function handleQuickFormSubmit(e: FormEvent) {
    e.preventDefault();
    if (!onActionPrompt || disabled) {
      return;
    }
    const cleanN = name.trim();
    const cleanP = cleanPhone(phone);
    const cleanA = address.trim();
    if (!cleanN) {
      setFormError("Vui lòng nhập họ tên người nhận.");
      return;
    }
    if (!VN_PHONE_RE.test(cleanP)) {
      setFormError("Số điện thoại cần đủ 10 số Việt Nam (vd 0901234567).");
      return;
    }
    if (cleanA.length < 5) {
      setFormError("Vui lòng nhập địa chỉ giao hàng cụ thể.");
      return;
    }
    setFormError(null);
    setShowOrderForm(false);
    onActionPrompt(
      `Chốt đơn theo báo giá (${itemSummary}), ${paymentPlanText}. Người nhận: ${cleanN}, SĐT ${cleanP}, giao tại ${cleanA}. Nhờ shop gửi tóm tắt để mình xác nhận đặt hàng nhé.`
    );
  }

  function handleInstallmentAction() {
    if (!onActionPrompt || disabled) {
      return;
    }
    if (artifact.installment) {
      const nextMonths = artifact.installment.months === 6 ? 3 : 6;
      onActionPrompt(
        `Tính lại phương án trả góp 0% kỳ hạn ${nextMonths} tháng cho báo giá gồm ${itemSummary} giúp mình.`
      );
      return;
    }
    onActionPrompt(
      `Tính phương án trả góp 0% kỳ hạn 6 tháng cho báo giá gồm ${itemSummary} giúp mình.`
    );
  }

  return (
    <Card className="gap-3 border border-[var(--line-strong)] bg-[var(--surface)] py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-x-2 gap-y-1.5 border-b border-[var(--line-strong)] px-4 pb-3">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold text-[var(--ink)]">
          <ReceiptText className="size-4 shrink-0 text-[var(--plum)]" />
          <span className="whitespace-nowrap">Bảng báo giá tạm tính</span>
        </CardTitle>
        <Badge variant="secondary" className="shrink-0 bg-[var(--plum-soft)] text-[11px] font-medium text-[var(--plum)]">
          Tính chuẩn từ hệ thống
        </Badge>
      </CardHeader>

      <CardContent className="flex flex-col gap-3 px-4 text-xs">
        {lines.length > 0 ? (
          <div className="overflow-x-auto rounded-lg border border-[var(--line-strong)]">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-[var(--line-strong)] bg-[var(--surface-warm)] text-[11.5px] text-[var(--ink-dim)]">
                  <th className="px-3 py-2 font-semibold">Sản phẩm</th>
                  <th className="hidden px-2.5 py-2 text-right font-semibold @lg:table-cell">SL</th>
                  <th className="hidden px-2.5 py-2 text-right font-semibold @lg:table-cell">Đơn giá</th>
                  <th className="px-3 py-2 text-right font-semibold">Thành tiền</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((line) => (
                  <tr
                    key={line.sku}
                    className="border-b border-[var(--surface-warm)] transition-colors last:border-0 hover:bg-[var(--surface-warm)]"
                  >
                    <td className="px-3 py-2.5">
                      <div className="font-medium text-[var(--ink)]">{line.name}</div>
                      <div className="mt-0.5 font-mono text-[10.5px] text-[var(--ink-dim)]">
                        {line.sku}
                      </div>
                      {/* Khung hẹp (khung chat nổi): gộp SL × đơn giá xuống dưới tên thay cho 2 cột */}
                      <div className="mt-1 text-[11.5px] text-[var(--ink-dim)] tabular-nums @lg:hidden">
                        {line.qty} ×{" "}
                        {(typeof line.unit_price === "number" ? line.unit_price : 0).toLocaleString(
                          "vi-VN"
                        )}
                        ₫
                      </div>
                    </td>
                    <td className="hidden px-2.5 py-2.5 text-right font-medium text-[var(--ink-dim)] tabular-nums @lg:table-cell">
                      {line.qty}
                    </td>
                    <td className="hidden px-2.5 py-2.5 text-right text-[var(--ink-dim)] tabular-nums @lg:table-cell">
                      {(typeof line.unit_price === "number" ? line.unit_price : 0).toLocaleString(
                        "vi-VN"
                      )}
                      ₫
                    </td>
                    <td className="px-3 py-2.5 text-right align-top font-semibold whitespace-nowrap text-[var(--ink)] tabular-nums">
                      {(typeof line.line_total === "number" ? line.line_total : 0).toLocaleString(
                        "vi-VN"
                      )}
                      ₫
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        <div className="flex flex-col gap-1.5 rounded-xl border border-[var(--line-strong)] bg-[var(--surface-warm)] p-3">
          <div className="flex items-center justify-between text-[var(--ink-dim)]">
            <span>Tạm tính</span>
            <span className="font-medium tabular-nums">
              {subtotal.toLocaleString("vi-VN")}₫
            </span>
          </div>

          {discount > 0 ? (
            <div className="flex items-center justify-between text-emerald-700">
              <span>
                {artifact.approval_code
                  ? `Chiết khấu${
                      typeof artifact.approved_discount_pct === "number"
                        ? ` ${artifact.approved_discount_pct}%`
                        : ""
                    } đã duyệt · ${artifact.approval_code}`
                  : "Chiết khấu đơn sỉ"}
              </span>
              <span className="font-semibold tabular-nums">
                -{discount.toLocaleString("vi-VN")}₫
              </span>
            </div>
          ) : null}

          <div className="mt-1 flex items-center justify-between border-t border-[var(--line-strong)] pt-2 text-[15px] font-bold text-[var(--plum)]">
            <span>Tổng thanh toán</span>
            <span className="tabular-nums">{total.toLocaleString("vi-VN")}₫</span>
          </div>

          {artifact.installment ? (
            <div className="mt-1.5 flex items-center gap-2 rounded-lg border border-[var(--plum-border)] bg-[var(--plum-soft)] px-3 py-2 text-xs font-medium text-[var(--plum-hover)]">
              <CreditCard className="size-4 shrink-0 text-[var(--plum)]" />
              <span>
                Trả góp 0% ({artifact.installment.months} tháng):{" "}
                {artifact.installment.final_monthly === undefined ? "khoảng " : null}
                <strong className="tabular-nums">
                  {(typeof artifact.installment.monthly === "number"
                    ? artifact.installment.monthly
                    : 0
                  ).toLocaleString("vi-VN")}
                  ₫/tháng
                </strong>
                {typeof artifact.installment.final_monthly === "number" &&
                artifact.installment.final_monthly !== artifact.installment.monthly ? (
                  <>
                    {" "}cho {artifact.installment.months - 1} kỳ đầu, kỳ cuối{" "}
                    <strong className="tabular-nums">
                      {artifact.installment.final_monthly.toLocaleString("vi-VN")}₫
                    </strong>
                  </>
                ) : null}
              </span>
            </div>
          ) : null}
        </div>

        {warnings.length > 0 ? (
          <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50/90 px-3 py-2 text-xs text-amber-900">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />
            <span>{warnings.map(formatQuoteWarning).join(" ")}</span>
          </div>
        ) : null}

        {canAct ? (
          <div className="flex flex-col gap-2 border-t border-[var(--line)] pt-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                disabled={disabled}
                onClick={handleCheckoutClick}
                className="h-8 rounded-full bg-[var(--plum)] px-3.5 text-xs font-semibold text-white hover:bg-[var(--plum-hover)]"
              >
                <CheckCircle2 className="size-3.5" aria-hidden="true" />
                Chốt đơn báo giá này
              </Button>
              {total >= 1_500_000 || artifact.installment ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={disabled}
                  onClick={handleInstallmentAction}
                  className="h-8 rounded-full border-[var(--plum-border)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--plum)] hover:bg-[var(--plum-soft)]"
                >
                  <CreditCard className="size-3.5" aria-hidden="true" />
                  {artifact.installment
                    ? `Đổi kỳ ${artifact.installment.months === 6 ? 3 : 6} tháng`
                    : "Tính trả góp 0% (6 tháng)"}
                </Button>
              ) : null}
            </div>

            {showOrderForm ? (
              <form
                onSubmit={handleQuickFormSubmit}
                className="flex flex-col gap-2 rounded-xl border border-[var(--line-strong)] bg-[var(--surface-warm)] p-2.5"
              >
                <p className="text-[11.5px] font-medium text-[var(--ink-dim)]">
                  Điền nhanh thông tin nhận hàng để trợ lý lên tóm tắt xác nhận:
                </p>
                {formError ? (
                  <p className="text-[11px] font-medium text-rose-600">{formError}</p>
                ) : null}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Họ và tên người nhận"
                    maxLength={120}
                    className="h-8 rounded-lg border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 text-xs text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus:border-[var(--plum)] focus:outline-none"
                  />
                  <input
                    type="tel"
                    inputMode="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="SĐT 10 số (vd 0901234567)"
                    maxLength={20}
                    className="h-8 rounded-lg border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 text-xs text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus:border-[var(--plum)] focus:outline-none"
                  />
                </div>
                <input
                  type="text"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  placeholder="Địa chỉ nhận hàng (số nhà, đường, quận/tỉnh)"
                  maxLength={300}
                  className="h-8 rounded-lg border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 text-xs text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus:border-[var(--plum)] focus:outline-none"
                />
                <div className="flex items-center justify-end gap-1.5">
                  <Button
                    type="button"
                    size="xs"
                    variant="ghost"
                    onClick={() => setShowOrderForm(false)}
                    className="h-7 text-[11px] text-[var(--ink-dim)]"
                  >
                    Đóng
                  </Button>
                  <Button
                    type="submit"
                    size="xs"
                    disabled={disabled}
                    className="h-7 rounded-full bg-[var(--plum)] px-3 text-[11px] font-semibold text-white hover:bg-[var(--plum-hover)]"
                  >
                    Gửi thông tin lên đơn
                  </Button>
                </div>
              </form>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
