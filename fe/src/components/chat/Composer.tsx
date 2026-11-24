"use client";

import type { FormEvent, KeyboardEvent } from "react";
import { useRef } from "react";
import { SendHorizontal } from "lucide-react";

import { Button } from "@/components/ui/button";

const QUICK_CHIPS = [
  {
    label: "Tư vấn phím Mac",
    prompt: "Mình dùng MacBook, cần bàn phím cơ không dây dưới 2 triệu",
  },
  {
    label: "Báo giá + Trả góp 0%",
    prompt: "Báo giá 2 hub USB-C HUB-001 và 1 sạc GaN CHG-001, trả góp 6 tháng",
  },
  {
    label: "Đơn sỉ B2B (12 bộ)",
    prompt: "Báo giá sỉ 12 bàn phím KB-001 và 12 chuột MS-002 cho văn phòng",
  },
  {
    label: "Kiểm tra bảo hành",
    prompt: "Kiểm tra đơn DH-0001 số 0901234567, bàn phím mất kết nối Bluetooth",
  },
];

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onQuickSend?: (prompt: string) => void;
  showQuickChips?: boolean;
  disabled: boolean;
}

export function Composer({
  value,
  onChange,
  onSubmit,
  onQuickSend,
  showQuickChips = false,
  disabled,
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  function syncHeight(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    if (!disabled && value.trim()) {
      onSubmit();
      if (textareaRef.current) {
        textareaRef.current.style.height = "auto";
      }
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (!disabled && value.trim()) {
        onSubmit();
        if (textareaRef.current) {
          textareaRef.current.style.height = "auto";
        }
      }
    }
  }

  return (
    <div className="w-full border-t border-[#E4E7EC]/90 bg-white/85 px-3 py-3 backdrop-blur-md sm:px-6">
      <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-col gap-2">
        {showQuickChips ? (
          <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {QUICK_CHIPS.map((chip) => (
              <button
                key={chip.label}
                type="button"
                disabled={disabled}
                onClick={() => (onQuickSend ? onQuickSend(chip.prompt) : onChange(chip.prompt))}
                className="shrink-0 rounded-full border border-[#E4E7EC] bg-[#F8FAFC] px-3 py-1 text-xs font-medium text-[#475467] transition-colors hover:border-[#A50064]/45 hover:bg-[#FDF2F8] hover:text-[#A50064] disabled:opacity-50"
              >
                {chip.label}
              </button>
            ))}
          </div>
        ) : null}

        <form
          onSubmit={handleFormSubmit}
          className="flex w-full min-w-0 items-end gap-2 rounded-2xl border border-[#D0D5DD] bg-white px-3.5 py-2 shadow-xs transition focus-within:border-[#A50064]/70 focus-within:ring-3 focus-within:ring-[#A50064]/12"
        >
          <textarea
            ref={textareaRef}
            rows={1}
            value={value}
            onChange={(e) => {
              onChange(e.target.value);
              syncHeight(e.target);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Nhắn nhu cầu setup góc làm việc, mã SKU cần báo giá hoặc tra cứu đơn..."
            disabled={disabled}
            className="max-h-36 min-h-[24px] min-w-0 flex-1 resize-none bg-transparent py-1 text-[14.5px] leading-relaxed text-[#101828] placeholder:text-[#98A2B3] focus:outline-none disabled:opacity-60"
          />

          <Button
            type="submit"
            size="sm"
            disabled={disabled || !value.trim()}
            className="h-9 shrink-0 gap-1.5 rounded-xl bg-[#A50064] px-3.5 text-white hover:bg-[#880052]"
          >
            <SendHorizontal className="size-4" />
            <span className="hidden sm:inline">Gửi</span>
          </Button>
        </form>

        <div className="hidden items-center justify-between px-1 text-[11px] text-[#98A2B3] sm:flex">
          <span>Nhấn Enter để gửi · Shift + Enter để xuống dòng</span>
          <span>Giá VND &amp; tồn kho xác thực trực tiếp từ máy chủ</span>
        </div>
      </div>
    </div>
  );
}
