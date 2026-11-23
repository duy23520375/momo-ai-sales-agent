import { AlertTriangle, CreditCard } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { QuoteArtifact } from "@/lib/types";

interface QuoteTableProps {
  artifact: QuoteArtifact;
}

export function QuoteTable({ artifact }: QuoteTableProps) {
  return (
    <Card className="mt-3 gap-2 border-slate-200 bg-white py-3 shadow-xs">
      <CardHeader className="px-3.5 pb-1">
        <CardTitle className="text-sm font-semibold text-slate-900">
          Bảng báo giá chi tiết
        </CardTitle>
      </CardHeader>
      <CardContent className="px-3.5 text-xs">
        {artifact.lines.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-1.5 pr-2 font-medium">Sản phẩm</th>
                  <th className="py-1.5 px-2 text-right font-medium">SL</th>
                  <th className="py-1.5 px-2 text-right font-medium">Đơn giá</th>
                  <th className="py-1.5 pl-2 text-right font-medium">Thành tiền</th>
                </tr>
              </thead>
              <tbody>
                {artifact.lines.map((line) => (
                  <tr key={line.sku} className="border-b border-slate-100 last:border-0">
                    <td className="py-1.5 pr-2">
                      <div className="font-medium text-slate-900">{line.name}</div>
                      <div className="font-mono text-[10px] text-slate-500">{line.sku}</div>
                    </td>
                    <td className="py-1.5 px-2 text-right">{line.qty}</td>
                    <td className="py-1.5 px-2 text-right">
                      {line.unit_price.toLocaleString("vi-VN")}₫
                    </td>
                    <td className="py-1.5 pl-2 text-right font-semibold text-slate-900">
                      {line.line_total.toLocaleString("vi-VN")}₫
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        <div className="mt-2.5 space-y-1 border-t border-slate-200 pt-2">
          <div className="flex justify-between text-slate-600">
            <span>Tạm tính</span>
            <span>{artifact.subtotal.toLocaleString("vi-VN")}₫</span>
          </div>
          {artifact.discount > 0 ? (
            <div className="flex justify-between text-emerald-700">
              <span>Chiết khấu sỉ</span>
              <span>-{artifact.discount.toLocaleString("vi-VN")}₫</span>
            </div>
          ) : null}
          <div className="flex justify-between text-sm font-bold text-[#A50064]">
            <span>Tổng thanh toán</span>
            <span>{artifact.total.toLocaleString("vi-VN")}₫</span>
          </div>
          {artifact.installment ? (
            <div className="mt-1.5 flex items-center gap-1.5 rounded-md bg-pink-50 px-2.5 py-1.5 text-xs font-medium text-[#A50064]">
              <CreditCard className="size-3.5 shrink-0" />
              <span>
                Trả góp 0% ({artifact.installment.months} tháng):{" "}
                <strong>{artifact.installment.monthly.toLocaleString("vi-VN")}₫/tháng</strong>
              </span>
            </div>
          ) : null}
        </div>

        {artifact.warnings.length > 0 ? (
          <div className="mt-2 flex items-start gap-1.5 rounded-md bg-amber-50 px-2.5 py-1.5 text-xs text-amber-800">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            <span>Lưu ý: {artifact.warnings.join(", ")}</span>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
