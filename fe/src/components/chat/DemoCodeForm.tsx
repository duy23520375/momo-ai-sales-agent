"use client";

import { useId, useRef } from "react";

import { Button } from "@/components/ui/button";

/** Ô nhập mã truy cập demo, hiện khi backend yêu cầu mã (NEXT_PUBLIC_DEMO_ACCESS_REQUIRED hoặc 401). */
export function DemoCodeForm({
  error,
  onSubmit,
  className,
}: {
  error: string | null;
  onSubmit: (code: string) => void;
  className?: string;
}) {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);

  return (
    <form
      className={className}
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(inputRef.current?.value ?? "");
      }}
    >
      <label htmlFor={inputId} className="mb-1 block text-sm font-medium text-[var(--ink)]">
        Mã truy cập demo
      </label>
      <div className="flex gap-2">
        <input
          id={inputId}
          ref={inputRef}
          type="password"
          autoComplete="off"
          required
          pattern="[!-~]{1,128}"
          maxLength={128}
          placeholder="Mã được gửi cùng đường dẫn demo"
          className="h-10 min-w-0 flex-1 rounded-xl border border-[var(--line-strong)] bg-[var(--surface)] px-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
        />
        <Button type="submit" className="h-10 rounded-xl">
          Tiếp tục
        </Button>
      </div>
      {error ? (
        <p role="alert" className="mt-1 text-sm text-[var(--destructive)]">
          {error}
        </p>
      ) : null}
    </form>
  );
}
