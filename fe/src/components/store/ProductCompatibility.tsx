"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Laptop, MinusCircle, XCircle } from "lucide-react";

import { formatVnd } from "@/lib/catalog";
import { fetchProductCompatibility, formatFriendlyNetworkError } from "@/lib/sse";
import type { CompatStatus, ProductCompatibilityResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

import { LENS_DEVICES, deviceLens, useDeviceLens } from "./device-lens";

const STATUS_META: Record<CompatStatus, { icon: typeof CheckCircle2; className: string; label: string }> = {
  ok: { icon: CheckCircle2, className: "text-[var(--success)]", label: "Dùng tốt" },
  warn: { icon: AlertTriangle, className: "text-[var(--warning)]", label: "Dùng được, cần lưu ý" },
  no: { icon: XCircle, className: "text-[var(--destructive)]", label: "Chưa dùng được" },
  neutral: { icon: MinusCircle, className: "text-[var(--ink-faint)]", label: "Không phụ thuộc loại máy" },
};

const REL_LABEL: Record<string, string> = {
  ACCESSORY_OF: "Phụ kiện đi kèm",
  COMPATIBLE_WITH: "Tương thích",
  RELATED: "Hay mua cùng",
};

type LoadState =
  | { status: "loading"; data: null; error: null }
  | { status: "ready"; data: ProductCompatibilityResponse; error: null }
  | { status: "error"; data: null; error: string };

/** Khối "Dùng với máy của bạn" trên trang chi tiết: chọn máy → nhãn tương thích do Backend tính + phụ kiện từ kb_edges. */
export function ProductCompatibility({ sku }: { sku: string }) {
  const lens = useDeviceLens();
  const [state, setState] = useState<LoadState>({ status: "loading", data: null, error: null });
  const [choice, setChoice] = useState<string | null>(null);
  const selectedKey = choice ?? lens.deviceKey ?? LENS_DEVICES[0].key;

  useEffect(() => {
    const controller = new AbortController();
    fetchProductCompatibility(sku, controller.signal).then(
      (data) => setState({ status: "ready", data, error: null }),
      (err: unknown) => {
        if (!controller.signal.aborted) {
          setState({ status: "error", data: null, error: formatFriendlyNetworkError(err) });
        }
      }
    );
    return () => controller.abort();
  }, [sku]);

  const verdict = state.data?.devices.find((d) => d.key === selectedKey);
  const meta = verdict ? STATUS_META[verdict.status] : null;
  const Icon = meta?.icon;

  return (
    <section aria-labelledby="compat-heading" className="mt-8 min-w-0">
      <p id="compat-heading" className="flex items-center gap-2 text-[13px] font-semibold text-[var(--ink)]">
        <Laptop className="size-4 text-[var(--plum)]" aria-hidden="true" />
        Dùng với máy của bạn
      </p>
      <div
        role="radiogroup"
        aria-label="Máy bạn đang dùng"
        className="mt-2.5 flex gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {LENS_DEVICES.map((device) => {
          const selected = selectedKey === device.key;
          return (
            <button
              key={device.key}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => {
                setChoice(device.key);
                deviceLens.select(device.key);
              }}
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
      </div>

      <div
        aria-live="polite"
        className="mt-3 rounded-2xl border border-[var(--line)] bg-[var(--surface)] px-4 py-3 text-sm"
      >
        {state.status === "loading" ? (
          <p className="shimmer h-5 w-2/3 rounded" aria-label="Đang kiểm tra độ tương thích" />
        ) : state.status === "error" ? (
          <p className="text-[var(--destructive)]">{state.error}</p>
        ) : verdict && meta && Icon ? (
          <div className="flex items-start gap-2.5">
            <Icon className={cn("mt-0.5 size-4.5 shrink-0", meta.className)} aria-hidden="true" />
            <div>
              <p className="font-semibold text-[var(--ink)]">
                {meta.label} <span className="font-normal text-[var(--ink-dim)]">· {verdict.label}</span>
              </p>
              <p className="mt-0.5 text-[var(--ink-dim)]">
                {verdict.reason}
                {verdict.suggest_sku ? (
                  <>
                    {" · Gợi ý thêm "}
                    <Link
                      href={`/san-pham/${encodeURIComponent(verdict.suggest_sku)}`}
                      translate="no"
                      className="font-mono font-semibold text-[var(--plum)] hover:underline focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                    >
                      {verdict.suggest_sku}
                    </Link>
                  </>
                ) : null}
              </p>
            </div>
          </div>
        ) : (
          <p className="text-[var(--ink-dim)]">Chưa có thông tin tương thích cho loại máy này.</p>
        )}
      </div>

      {state.status === "ready" && state.data.related.length > 0 ? (
        <div className="mt-3">
          <p className="text-xs text-[var(--ink-dim)]">Gợi ý đi kèm từ đồ thị sản phẩm</p>
          <ul className="mt-2 flex flex-wrap gap-2">
            {state.data.related.map((r) => (
              <li key={r.sku} className="max-w-full">
                <Link
                  href={`/san-pham/${encodeURIComponent(r.sku)}`}
                  className="press inline-flex min-h-9 max-w-full items-center gap-2 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3 py-1 text-[13px] text-[var(--ink)] hover:border-[var(--plum-border)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                >
                  <span className="shrink-0 font-mono text-[11px] text-[var(--ink-faint)]" translate="no">
                    {r.sku}
                  </span>
                  <span className="min-w-0 truncate sm:max-w-[16rem]">{r.name}</span>
                  <span className="shrink-0 text-[var(--ink-dim)]">{formatVnd(r.price)}</span>
                  <span className="sr-only">({REL_LABEL[r.rel] ?? r.rel})</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
