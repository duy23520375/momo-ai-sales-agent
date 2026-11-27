import { Check, Loader2, ShieldAlert, ShieldCheck, X } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { GuardrailResult, ToolChipState } from "@/lib/types";

export const TOOL_LABELS: Record<string, string> = {
  search_products: "Tra cứu sản phẩm",
  search_faq: "Tra cứu chính sách & FAQ",
  calculate_quote: "Tính báo giá & trả góp",
  save_customer_profile: "Lưu hồ sơ khách hàng",
  create_order_with_qr: "Tạo đơn hàng & VietQR",
  verify_payment_receipt: "Đối soát bill thanh toán",
  verify_and_lookup_order: "Xác thực & tra cứu đơn",
  upsert_support_ticket: "Ghi nhận phiếu bảo hành",
  request_owner_approval: "Trình chủ shop duyệt",
};

interface ToolChipsProps {
  tools?: ToolChipState[];
  guardrail?: GuardrailResult | null;
}

export function ToolChips({ tools, guardrail }: ToolChipsProps) {
  const hasTools = Boolean(tools && tools.length > 0);
  if (!hasTools && !guardrail) {
    return null;
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {tools?.map((tool, idx) => {
        const label = TOOL_LABELS[tool.name] ?? tool.name;
        const isError = tool.status === "error";
        const isRunning = tool.status === "running";
        return (
          <Badge
            key={`${tool.name}-${idx}`}
            variant={isError ? "destructive" : "outline"}
            className={cn(
              "h-auto max-w-full flex-wrap gap-1.5 rounded-full px-2.5 py-1 text-[11.5px] font-medium whitespace-normal",
              !isError &&
                "border-[var(--line-strong)] bg-[var(--surface)]/90 text-[var(--ink-dim)] shadow-[0_1px_2px_rgba(16,24,40,0.03)]"
            )}
          >
            {isRunning ? <Loader2 className="size-3 animate-spin text-[var(--plum)]" /> : null}
            {tool.status === "done" ? <Check className="size-3 text-emerald-600" /> : null}
            {isError ? <X className="size-3" /> : null}
            <span className={cn(!isError && "text-[var(--ink)]")}>{label}</span>
            {tool.summary ? (
              <span className="font-normal text-[var(--ink-dim)]">· {tool.summary}</span>
            ) : null}
          </Badge>
        );
      })}

      {guardrail ? (
        <Badge
          variant={guardrail.passed ? "outline" : "destructive"}
          className={cn(
            "h-auto gap-1.5 rounded-full px-2.5 py-1 text-[11.5px] font-medium",
            guardrail.passed && "border-emerald-200 bg-emerald-50/90 text-emerald-800"
          )}
        >
          {guardrail.passed ? (
            <ShieldCheck className="size-3 text-emerald-600" />
          ) : (
            <ShieldAlert className="size-3" />
          )}
          <span>
            {guardrail.passed
              ? guardrail.retried
                ? "Guardrail · Đã tự hiệu chỉnh & đạt chuẩn"
                : "Đã kiểm chứng báo giá & mã"
              : `Cảnh báo · ${guardrail.violations.join(", ") || "Cần rà soát"}`}
          </span>
        </Badge>
      ) : null}
    </div>
  );
}
