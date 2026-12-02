"use client";

import Link from "next/link";
import { useEffect, useMemo } from "react";
import { AlertTriangle, CheckCircle2, Laptop, Loader2, XCircle } from "lucide-react";

import { useAuth } from "@/lib/auth";
import type { CompatItem } from "@/lib/types";
import { cn } from "@/lib/utils";

import { LENS_DEVICES, deviceLens, useDeviceLens } from "./device-lens";

const STATUS_META = {
  ok: { icon: CheckCircle2, className: "text-[var(--success)]" },
  warn: { icon: AlertTriangle, className: "text-[var(--warning)]" },
  no: { icon: XCircle, className: "text-[var(--destructive)]" },
} as const;

/** Thanh chọn máy trên đầu kệ hàng `/san-pham`. */
export function DeviceLensBar({ skus }: { skus: string[] }) {
  const lens = useDeviceLens();
  const session = useAuth();
  const profileDevice = session.status === "authed" ? session.customer.device : null;

  useEffect(() => {
    deviceLens.restore();
  }, []);

  useEffect(() => {
    if (session.status === "loading") {
      return;
    }
    deviceLens.syncProfileDevice(profileDevice);
  }, [session.status, profileDevice]);

  const counts = useMemo(() => {
    const out = { ok: 0, warn: 0, no: 0 };
    for (const sku of skus) {
      const status = lens.verdicts[sku]?.status;
      if (status === "ok" || status === "warn" || status === "no") {
        out[status] += 1;
      }
    }
    return out;
  }, [lens.verdicts, skus]);

  const active = lens.deviceKey !== null;

  return (
    <section
      aria-label="Ống kính tương thích theo máy"
      className="edge-glow relative mt-4 rounded-2xl bg-[var(--surface)] p-3.5 sm:p-4"
    >
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-[var(--plum-soft)] text-[var(--plum)]">
            <Laptop className="size-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-semibold text-[var(--ink)]">Ống kính tương thích</p>
            <p className="mt-0.5 text-[13px] leading-snug text-[var(--ink-dim)]">
              {active && lens.source === "chat"
                ? `Đang tự động soi theo máy vừa hỏi trong chat: ${lens.deviceLabel}.`
                : active && lens.fromProfile
                  ? `Đang soi theo máy trong hồ sơ: ${lens.deviceLabel}.`
                  : "Chọn máy bạn đang dùng, mỗi thẻ sẽ báo cắm thẳng được hay cần thêm phụ kiện."}
            </p>
          </div>
        </div>

        <div
          role="radiogroup"
          aria-label="Máy bạn đang dùng"
          className="flex gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {LENS_DEVICES.map((device) => {
            const selected = lens.deviceKey === device.key;
            return (
              <button
                key={device.key}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => deviceLens.select(selected ? null : device.key)}
                className={cn(
                  "press tap-target shrink-0 rounded-full border px-3.5 py-1.5 text-[13px] font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]",
                  selected
                    ? "border-[var(--plum)] bg-[var(--plum)] text-white"
                    : "border-[var(--line-strong)] bg-[var(--paper)] text-[var(--ink-dim)] hover:border-[var(--plum-border)] hover:text-[var(--ink)]"
                )}
              >
                {device.short}
              </button>
            );
          })}
          {active ? (
            <button
              type="button"
              onClick={() => deviceLens.select(null)}
              className="press tap-target shrink-0 rounded-full px-3 py-1.5 text-[13px] font-medium whitespace-nowrap text-[var(--ink-faint)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              Tắt
            </button>
          ) : null}
        </div>
      </div>

      {active ? (
        <div
          className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-[var(--line)] pt-3 text-[13px]"
          aria-live="polite"
        >
          {lens.status === "loading" ? (
            <span className="inline-flex items-center gap-2 text-[var(--ink-dim)]">
              <Loader2 className="size-4 animate-spin text-[var(--plum)]" aria-hidden="true" />
              Đang đối chiếu thông số kết nối…
            </span>
          ) : lens.status === "error" ? (
            <span className="inline-flex items-center gap-2 text-[var(--destructive)]">
              {lens.error}
              <button
                type="button"
                onClick={() => deviceLens.retry()}
                className="font-semibold underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
              >
                Thử lại
              </button>
            </span>
          ) : (
            <span className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[var(--ink-dim)]">
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="size-4 text-[var(--success)]" aria-hidden="true" />
                <b className="font-semibold text-[var(--ink)] tabular-nums">{counts.ok}</b> cắm thẳng
              </span>
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle className="size-4 text-[var(--warning)]" aria-hidden="true" />
                <b className="font-semibold text-[var(--ink)] tabular-nums">{counts.warn}</b> cần thêm
              </span>
              <span className="inline-flex items-center gap-1.5">
                <XCircle className="size-4 text-[var(--destructive)]" aria-hidden="true" />
                <b className="font-semibold text-[var(--ink)] tabular-nums">{counts.no}</b> không hợp
              </span>
            </span>
          )}
          <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-[var(--ink-dim)] select-none sm:min-h-0">
            <input
              type="checkbox"
              checked={lens.hideIncompatible}
              onChange={(e) => deviceLens.setHideIncompatible(e.target.checked)}
              className="size-4 accent-[var(--plum)]"
            />
            Ẩn món không hợp
          </label>
        </div>
      ) : null}
    </section>
  );
}

/** Nhãn tương thích nhỏ trên thẻ sản phẩm (bỏ qua nhãn trung tính để thẻ đỡ rối). */
export function CompatBadge({ verdict }: { verdict: CompatItem | null | undefined }) {
  if (!verdict || verdict.status === "neutral") {
    return null;
  }
  const meta = STATUS_META[verdict.status];
  const Icon = meta.icon;
  return (
    <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-snug text-[var(--ink-dim)]">
      <Icon className={cn("mt-px size-3.5 shrink-0", meta.className)} aria-hidden="true" />
      <span>
        {verdict.reason}
        {verdict.suggest_sku ? (
          <>
            {" · "}
            <Link
              href={`/san-pham/${encodeURIComponent(verdict.suggest_sku)}`}
              translate="no"
              className="font-mono font-semibold whitespace-nowrap text-[var(--plum)] hover:underline focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              {verdict.suggest_sku}
            </Link>
          </>
        ) : null}
      </span>
    </p>
  );
}
