import { AlertTriangle, CreditCard, ReceiptText } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { QuoteArtifact } from "@/lib/types";

interface QuoteTableProps {
  artifact: QuoteArtifact;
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

export function QuoteTable({ artifact }: QuoteTableProps) {
  const lines = Array.isArray(artifact.lines) ? artifact.lines : [];
  const warnings = Array.isArray(artifact.warnings) ? artifact.warnings : [];
  const subtotal = typeof artifact.subtotal === "number" ? artifact.subtotal : 0;
  const discount = typeof artifact.discount === "number" ? artifact.discount : 0;
  const total = typeof artifact.total === "number" ? artifact.total : 0;

  return (
    <Card className="gap-3 border border-[var(--line-strong)] bg-[var(--surface)] py-4 ring-0 shadow-[0_1px_2px_rgba(16,24,40,0.04)]">
      <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-[var(--line-strong)] px-4 pb-3">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold text-[var(--ink)]">
          <ReceiptText className="size-4 text-[var(--plum)]" />
          <span>Bảng báo giá tạm tính</span>
        </CardTitle>
        <Badge variant="secondary" className="bg-[var(--plum-soft)] text-[11px] font-medium text-[var(--plum)]">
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
      </CardContent>
    </Card>
  );
}
