"use client";

import { Moon, Sun } from "lucide-react";

import { setTheme, useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

/** Nút đổi giao diện sáng/tối: biểu tượng xoay-chéo mờ dần, chủ đề mới lan tròn từ nút. */
export function ThemeToggle({ className }: { className?: string }) {
  const theme = useTheme();
  const dark = theme === "dark";

  return (
    <button
      type="button"
      onClick={(e) => {
        const rect = e.currentTarget.getBoundingClientRect();
        setTheme(dark ? "light" : "dark", {
          x: rect.left + rect.width / 2,
          y: rect.top + rect.height / 2,
        });
      }}
      aria-label={dark ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
      title={dark ? "Giao diện sáng" : "Giao diện tối"}
      className={cn(
        "press tap-target relative flex size-9 items-center justify-center overflow-visible rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:size-10",
        className
      )}
    >
      <Sun
        aria-hidden="true"
        className={cn(
          "absolute size-[17px] transition-[transform,opacity] duration-300 ease-[var(--ease-out)] motion-reduce:transition-none",
          dark ? "scale-100 rotate-0 opacity-100" : "scale-50 -rotate-90 opacity-0"
        )}
      />
      <Moon
        aria-hidden="true"
        className={cn(
          "absolute size-[17px] transition-[transform,opacity] duration-300 ease-[var(--ease-out)] motion-reduce:transition-none",
          dark ? "scale-50 rotate-90 opacity-0" : "scale-100 rotate-0 opacity-100"
        )}
      />
    </button>
  );
}
