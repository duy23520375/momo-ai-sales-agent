"use client";

import type { FormEvent } from "react";
import { SendHorizontal } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const QUICK_SCENARIOS = [
  "Mình dùng MacBook, cần bàn phím cơ không dây dưới 2 triệu",
  "Báo giá 2 hub USB-C và 1 sạc GaN 65W, trả góp 6 tháng",
  "Bàn phím mình mua bị mất kết nối Bluetooth",
];

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  disabled: boolean;
}

export function Composer({ value, onChange, onSubmit, disabled }: ComposerProps) {
  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    if (!disabled && value.trim()) {
      onSubmit();
    }
  }

  return (
    <div className="border-t border-slate-200 bg-white px-4 py-3">
      <div className="mx-auto max-w-3xl space-y-2.5">
        <div className="flex flex-wrap gap-1.5">
          {QUICK_SCENARIOS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={disabled}
              onClick={() => onChange(prompt)}
              className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700 transition hover:border-[#A50064]/50 hover:bg-pink-50 hover:text-[#A50064] disabled:opacity-50"
            >
              {prompt}
            </button>
          ))}
        </div>

        <form onSubmit={handleFormSubmit} className="flex items-center gap-2">
          <Input
            value={value}
            onChange={(e) => onChange(e.target.value)}
            placeholder="Nhập câu hỏi tư vấn, mã SKU cần báo giá hoặc lỗi sản phẩm..."
            disabled={disabled}
            className="flex-1 bg-white"
          />
          <Button
            type="submit"
            disabled={disabled || !value.trim()}
            className="bg-[#A50064] text-white hover:bg-[#8A0053]"
          >
            <SendHorizontal className="size-4" />
            <span>Gửi</span>
          </Button>
        </form>
      </div>
    </div>
  );
}
