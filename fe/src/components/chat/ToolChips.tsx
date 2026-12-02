import { Check, Loader2, ShieldAlert, ShieldCheck, X } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { GuardrailResult, ToolChipState } from "@/lib/types";
import { cn } from "@/lib/utils";

export const TOOL_LABELS: Record<string, string> = {
  search_products: "Tra cứu sản phẩm",
  search_faq: "Tra cứu chính sách & FAQ",
  calculate_quote: "Tính báo giá & trả góp",
  save_customer_profile: "Lưu hồ sơ khách hàng",
  create_order_with_qr: "Tạo đơn hàng",
  verify_payment_receipt: "Đối soát bill thanh toán",
  verify_and_lookup_order: "Xác thực & tra cứu đơn",
  upsert_support_ticket: "Ghi nhận phiếu bảo hành",
  request_owner_approval: "Trình chủ shop duyệt",
};

const CUSTOMER_RUNNING_LABELS: Record<string, string> = {
  search_products: "Đang tìm sản phẩm phù hợp",
  search_faq: "Đang xem chính sách & bảo hành",
  calculate_quote: "Đang tính báo giá & ưu đãi",
  create_order_with_qr: "Đang tạo đơn hàng",
  verify_payment_receipt: "Đang kiểm tra biên lai",
  verify_and_lookup_order: "Đang kiểm tra đơn hàng",
  upsert_support_ticket: "Đang tạo phiếu bảo hành",
  request_owner_approval: "Đang gửi yêu cầu ưu đãi",
};

const CUSTOMER_DONE_LABELS: Record<string, string> = {
  search_products: "Đã tìm trong kho sản phẩm",
  search_faq: "Đã tra chính sách cửa hàng",
  calculate_quote: "Đã tính giá & trả góp",
  create_order_with_qr: "Đã tạo đơn & mã thanh toán",
  verify_payment_receipt: "Đã đối chiếu biên lai",
  verify_and_lookup_order: "Đã tra cứu đơn hàng",
  upsert_support_ticket: "Đã ghi nhận phiếu bảo hành",
  request_owner_approval: "Đã gửi chủ shop xem xét",
};

const VIOLATION_LABELS: Record<string, string> = {
  ungrounded_amount: "Số tiền chưa khớp dữ liệu kho",
  unknown_sku: "Mã sản phẩm ngoài danh mục",
  fabricated_action: "Tuyên bố thao tác chưa xác thực",
  replay_receipt: "Biên lai cần kiểm tra lại",
  ungrounded_phone: "Số điện thoại chưa xác thực",
};

const ERROR_SUMMARY_LABELS: Record<string, string> = {
  INVALID_INPUT: "Thông tin chưa hợp lệ",
  MISSING_PHONE: "Thiếu số điện thoại",
  INVALID_PHONE: "Số điện thoại chưa đúng",
  INVALID_EMAIL: "Email chưa hợp lệ",
  INVALID_BUDGET: "Ngân sách chưa hợp lệ",
  INVALID_CUSTOMER_TYPE: "Nhóm khách chưa hợp lệ",
  ACCOUNT_PROTECTED: "Cần đăng nhập đúng tài khoản",
  ORDER_NOT_FOUND: "Không tìm thấy mã đơn",
  INVALID_ORDER_CODE: "Mã đơn chưa đúng định dạng",
  VERIFICATION_FAILED: "Cần xác thực SĐT chủ đơn",
  TICKET_NOT_FOUND: "Không tìm thấy phiếu bảo hành",
  CONFIRMATION_REQUIRED: "Chờ khách xác nhận tóm tắt đơn",
  INSUFFICIENT_STOCK: "Tồn kho không đủ",
  QUOTE_CHANGED: "Giá / chiết khấu vừa cập nhật",
  QUOTE_REQUIRED: "Cần lập báo giá trước",
  ORDER_NOT_DISCOUNTABLE: "Đơn đã chốt không đổi chiết khấu",
  INVALID_APPROVAL_KIND: "Loại yêu cầu duyệt chưa hợp lệ",
  MISSING_DISCOUNT_PCT: "Thiếu mức chiết khấu đề xuất",
  INVALID_DISCOUNT_PCT: "Mức chiết khấu ngoài khung 11–50%",
  MISSING_ORDER_CODE: "Thiếu mã đơn hàng liên quan",
  MISSING_SUMMARY: "Thiếu nội dung tóm tắt",
  IMAGE_NOT_FOUND: "Không tìm thấy ảnh đính kèm",
  NOT_A_RECEIPT: "Ảnh không phải biên lai CK",
  SAMPLE_RECEIPT_DISABLED: "Không dùng biên lai mẫu trên bản thật",
  RECEIPT_VERIFY_ERROR: "Tạm gián đoạn đối soát biên lai",
  DB_ERROR: "Tạm gián đoạn truy vấn dữ liệu",
};

function formatToolSummary(summary?: string): string | undefined {
  if (!summary) {
    return undefined;
  }
  const trimmed = summary.trim();
  if (!trimmed) {
    return undefined;
  }
  return ERROR_SUMMARY_LABELS[trimmed] ?? (/^[A-Z0-9_]{4,}$/.test(trimmed) ? "Cần bổ sung thông tin" : trimmed);
}

function formatViolations(violations: string[]): string {
  if (!violations.length) {
    return "Cần rà soát";
  }
  return violations.map((code) => VIOLATION_LABELS[code] ?? "Cần rà soát nội dung").join(", ");
}

interface ToolChipsProps {
  tools?: ToolChipState[];
  guardrail?: GuardrailResult | null;
  technical?: boolean;
}

export function ToolChips({ tools, guardrail, technical = false }: ToolChipsProps) {
  const visibleTools = technical
    ? (tools ?? [])
    : (tools ?? []).filter((tool) => tool.name !== "save_customer_profile" && tool.status !== "error");
  const showGuardrail = Boolean(technical && guardrail);
  if (visibleTools.length === 0 && !showGuardrail) {
    return null;
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {visibleTools.map((tool, idx) => {
        const isError = tool.status === "error";
        const isRunning = tool.status === "running";
        const label = technical
          ? (TOOL_LABELS[tool.name] ?? "Tác vụ hỗ trợ")
          : isRunning
            ? (CUSTOMER_RUNNING_LABELS[tool.name] ?? TOOL_LABELS[tool.name] ?? "Đang hỗ trợ")
            : (CUSTOMER_DONE_LABELS[tool.name] ?? TOOL_LABELS[tool.name] ?? "Đã xử lý");
        const localizedSummary = formatToolSummary(tool.summary);
        const showSummary = technical
          ? Boolean(localizedSummary)
          : Boolean(
              tool.status === "done" && localizedSummary && localizedSummary !== "Hoàn tất"
            );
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
            {showSummary ? (
              <span className="font-normal text-[var(--ink-dim)]">· {localizedSummary}</span>
            ) : null}
          </Badge>
        );
      })}

      {showGuardrail && guardrail ? (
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
                ? "Kiểm duyệt · Đã tự hiệu chỉnh & đạt chuẩn"
                : "Đã kiểm chứng báo giá & mã"
              : `Cảnh báo · ${formatViolations(guardrail.violations)}`}
          </span>
        </Badge>
      ) : null}
    </div>
  );
}
