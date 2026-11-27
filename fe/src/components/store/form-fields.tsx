"use client";

import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { AlertCircle, CheckCircle2, Eye, EyeOff, LoaderCircle } from "lucide-react";

import { cn } from "@/lib/utils";

const INPUT_CLASS =
  "h-12 w-full min-w-0 rounded-xl border border-[var(--line-strong)] bg-[var(--surface)] px-3.5 text-[15px] text-[var(--ink)] transition-[border-color,box-shadow] duration-150 ease-[var(--ease-out)] placeholder:text-[var(--ink-faint)] hover:border-[rgb(var(--tint)/0.28)] focus-visible:border-[var(--plum)] focus-visible:shadow-[0_0_0_3px_var(--plum-soft)] focus-visible:outline-none aria-invalid:border-[var(--destructive)] disabled:cursor-not-allowed disabled:opacity-60";

interface TextFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "className"> {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  optional?: boolean;
  trailing?: ReactNode;
}

export function TextField({ label, hint, error, optional, trailing, id, ...props }: TextFieldProps) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const hintId = `${inputId}-hint`;
  const errorId = `${inputId}-error`;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ");

  return (
    <div className="min-w-0">
      <label
        htmlFor={inputId}
        className="mb-1.5 flex items-baseline justify-between gap-2 text-[13.5px] font-semibold text-[var(--ink)]"
      >
        {label}
        {optional ? (
          <span className="text-xs font-medium text-[var(--ink-faint)]">Không bắt buộc</span>
        ) : null}
      </label>
      <div className="relative">
        <input
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy || undefined}
          className={cn(INPUT_CLASS, trailing ? "pr-12" : null)}
          {...props}
        />
        {trailing ? (
          <div className="absolute inset-y-0 right-1 flex items-center">{trailing}</div>
        ) : null}
      </div>
      {error ? (
        <p id={errorId} className="mt-1.5 text-[13px] text-[var(--destructive)]">
          {error}
        </p>
      ) : hint ? (
        <p id={hintId} className="mt-1.5 text-[13px] text-[var(--ink-faint)]">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function PasswordField(props: Omit<TextFieldProps, "type" | "trailing">) {
  const [visible, setVisible] = useState(false);
  return (
    <TextField
      {...props}
      type={visible ? "text" : "password"}
      trailing={
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
          aria-pressed={visible}
          className="press flex size-10 items-center justify-center rounded-lg text-[var(--ink-faint)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
        >
          {visible ? (
            <EyeOff className="size-[18px]" aria-hidden="true" />
          ) : (
            <Eye className="size-[18px]" aria-hidden="true" />
          )}
        </button>
      }
    />
  );
}

export function FormAlert({
  tone,
  children,
}: {
  tone: "error" | "success";
  children: ReactNode;
}) {
  const Icon = tone === "error" ? AlertCircle : CheckCircle2;
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cn(
        "flex items-start gap-2.5 rounded-xl border px-3.5 py-3 text-[13.5px] leading-snug",
        tone === "error"
          ? "border-rose-200 bg-rose-50 text-rose-700"
          : "border-emerald-200 bg-emerald-50 text-emerald-800"
      )}
    >
      <Icon className="mt-px size-4 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </div>
  );
}

export function SubmitButton({
  pending,
  children,
  className,
}: {
  pending: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <button
      type="submit"
      disabled={pending}
      aria-busy={pending || undefined}
      className={cn(
        "press inline-flex h-12 items-center justify-center gap-2 rounded-full bg-[var(--plum)] px-6 text-[15px] font-semibold text-white shadow-[0_12px_28px_-12px_rgb(165_0_100/0.65)] hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] disabled:cursor-not-allowed disabled:opacity-70",
        className
      )}
    >
      {pending ? <LoaderCircle className="size-4 animate-spin" aria-hidden="true" /> : null}
      {children}
    </button>
  );
}
