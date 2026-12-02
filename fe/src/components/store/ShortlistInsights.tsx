"use client";

import Link from "next/link";
import { useMemo } from "react";
import {
  BadgePercent,
  Cable,
  Check,
  Headphones,
  Keyboard,
  Lamp,
  MonitorUp,
  Mouse,
  Plus,
  Sparkles,
} from "lucide-react";
import { motion } from "motion/react";

import { chatHref } from "@/lib/catalog";
import { cn } from "@/lib/utils";

import { coShopping } from "./co-shopping";
import { shortlist, type ShortlistItem } from "./shortlist";
import { isWideDesktopViewport } from "./store-autopilot";
import { useCatalog } from "./use-catalog";
import { useReducedMotionSafe } from "./Reveal";

/** 6 mảnh ghép của một góc làm việc, mỗi mảnh gồm 1–2 nhóm hàng trong danh mục. */
const DESK_SLOTS = [
  { key: "keyboard", label: "Bàn phím", categories: ["Bàn phím cơ"], icon: Keyboard },
  { key: "mouse", label: "Chuột", categories: ["Chuột máy tính"], icon: Mouse },
  { key: "connect", label: "Hub & nguồn", categories: ["Hub & Cáp chuyển", "Sạc & Nguồn"], icon: Cable },
  { key: "stand", label: "Nâng màn hình", categories: ["Giá đỡ & Arm màn hình"], icon: MonitorUp },
  {
    key: "light",
    label: "Đèn & gọn dây",
    categories: ["Phụ kiện bàn làm việc", "Tổ chức & Vệ sinh"],
    icon: Lamp,
  },
  { key: "meet", label: "Họp & âm thanh", categories: ["Tai nghe", "Webcam & Micro"], icon: Headphones },
] as const;

const DEFAULT_MIN_QTY = 10;
const DEFAULT_PCT = 5;

/**
 * Sơ đồ góc bàn + thanh mở khóa giá sỉ trong ngăn kéo báo giá.
 * Chỉ ĐẾM số món; ngưỡng & % lấy từ API sản phẩm, tiền vẫn do Backend tính (`BR-01`).
 */
function useShortlistInsights(items: ShortlistItem[]) {
  const catalog = useCatalog();
  const bySku = useMemo(
    () => new Map(catalog.items.map((product) => [product.sku, product])),
    [catalog.items]
  );
  const filled = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const item of items) {
      const category = bySku.get(item.sku)?.category;
      const slot = DESK_SLOTS.find((s) => (s.categories as readonly string[]).includes(category ?? ""));
      if (slot) {
        map.set(slot.key, [...(map.get(slot.key) ?? []), item.sku]);
      }
    }
    return map;
  }, [items, bySku]);
  const totalQty = items.reduce((n, item) => n + item.qty, 0);
  const products = items.map((item) => bySku.get(item.sku)).filter((p) => p !== undefined);
  // Cùng luật với pricing_core: ngưỡng & % nhỏ nhất trong các món của đơn.
  const minQty = products.length
    ? Math.min(...products.map((p) => p.wholesale_min_qty ?? DEFAULT_MIN_QTY))
    : DEFAULT_MIN_QTY;
  const pct = products.length
    ? Math.min(...products.map((p) => p.wholesale_discount_pct ?? DEFAULT_PCT))
    : DEFAULT_PCT;
  return { filled, totalQty, minQty, pct };
}

/** Thanh mở khóa giá sỉ: chỉ ĐẾM số món, ngưỡng & % lấy từ API (`BR-01`). */
export function WholesaleProgress({ items }: { items: ShortlistItem[] }) {
  const reduce = useReducedMotionSafe();
  const { totalQty, minQty, pct } = useShortlistInsights(items);
  const reached = totalQty >= minQty;
  const progress = Math.min(1, totalQty / Math.max(1, minQty));

  return (
    <section
      aria-label="Tiến độ mở khóa chiết khấu sỉ"
      className="rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-3.5"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="flex items-center gap-2 text-[13px] font-semibold text-[var(--ink)]">
          <BadgePercent className="size-4 text-[var(--plum)]" aria-hidden="true" />
          {reached ? `Đã đủ điều kiện giá sỉ ${pct}%` : `Mở khóa giá sỉ ${pct}%`}
        </p>
        <span className="font-mono text-xs font-semibold tabular-nums text-[var(--ink-dim)]">
          {Math.min(totalQty, minQty)}/{minQty} món
        </span>
      </div>
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={minQty}
        aria-valuenow={Math.min(totalQty, minQty)}
        aria-label="Số món đã gom so với ngưỡng giá sỉ"
        className="mt-2.5 h-2 overflow-hidden rounded-full bg-[rgb(var(--tint)/0.08)]"
      >
        <motion.div
          className={cn(
            "h-full origin-left rounded-full",
            reached
              ? "bg-[var(--success)]"
              : "bg-gradient-to-r from-[var(--neon-pink)] to-[var(--neon-violet)]"
          )}
          initial={false}
          animate={{ scaleX: progress }}
          transition={reduce ? { duration: 0 } : { duration: 0.45, ease: [0.23, 1, 0.32, 1] }}
        />
      </div>
      <p className="mt-2 text-xs leading-relaxed text-[var(--ink-dim)]">
        {reached
          ? "Máy chủ sẽ tự áp chiết khấu sỉ khi bạn gửi danh sách cho trợ lý báo giá."
          : `Thêm ${minQty - totalQty} món nữa (tính cả số lượng) để mua theo giá doanh nghiệp.`}
      </p>
    </section>
  );
}

/** Sơ đồ 6 mảnh ghép góc bàn: món nào đã có, mảnh nào còn thiếu. */
export function DeskMap({
  items,
  onAskMissing,
}: {
  items: ShortlistItem[];
  /** Có giá trị khi đang ở trang /chat: gửi thẳng vào phiên hiện tại. */
  onAskMissing?: (prompt: string) => void;
}) {
  const { filled } = useShortlistInsights(items);
  const missing = DESK_SLOTS.filter((slot) => !filled.has(slot.key));
  const askPrompt = `Mình đã gom ${items.map((it) => `${it.qty} x ${it.sku}`).join(", ")}. Gợi ý giúp mình món ${missing
    .map((slot) => slot.label.toLowerCase())
    .join(", ")} tương thích với bộ này nhé.`;

  return (
    <section
      aria-label="Sơ đồ góc làm việc"
      className="rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-3.5"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="text-[13px] font-semibold text-[var(--ink)]">Sơ đồ góc bàn</p>
        <span className="text-xs text-[var(--ink-dim)] tabular-nums">
          {DESK_SLOTS.length - missing.length}/{DESK_SLOTS.length} mảnh ghép
        </span>
      </div>
      <ul className="mt-2.5 grid grid-cols-3 gap-1.5">
        {DESK_SLOTS.map((slot) => {
          const Icon = slot.icon;
          const skus = filled.get(slot.key);
          return (
            <li key={slot.key}>
              {skus ? (
                <div className="flex h-full flex-col items-start gap-1 rounded-xl border border-[var(--plum-border)] bg-[var(--plum-soft)] p-2">
                  <span className="flex w-full items-center justify-between">
                    <Icon className="size-4 text-[var(--plum)]" aria-hidden="true" />
                    <Check className="size-3.5 text-[var(--success)]" aria-label="Đã có" />
                  </span>
                  <span className="text-xs leading-tight font-semibold text-[var(--ink)]">{slot.label}</span>
                  <span translate="no" className="w-full truncate font-mono text-xs text-[var(--ink-dim)]">
                    {skus.join(", ")}
                  </span>
                </div>
              ) : (
                <Link
                  href={`/san-pham?danh-muc=${encodeURIComponent(slot.categories[0])}`}
                  onClick={() => {
                    coShopping.setFilterActive(false);
                    if (!isWideDesktopViewport()) {
                      shortlist.setOpen(false);
                    }
                  }}
                  className="press flex h-full min-h-[4.5rem] flex-col items-start gap-1 rounded-xl border border-dashed border-[var(--line-strong)] p-2 text-[var(--ink-faint)] hover:border-[var(--plum-border)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                >
                  <span className="flex w-full items-center justify-between">
                    <Icon className="size-4" aria-hidden="true" />
                    <Plus className="size-3.5" aria-hidden="true" />
                  </span>
                  <span className="text-xs leading-tight font-semibold">{slot.label}</span>
                  <span className="text-xs">Còn thiếu</span>
                </Link>
              )}
            </li>
          );
        })}
      </ul>
      {missing.length > 0 && items.length > 0 ? (
        onAskMissing ? (
          <button
            type="button"
            onClick={() => {
              shortlist.setOpen(false);
              onAskMissing(askPrompt);
            }}
            className="press mt-2.5 inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-full border border-[var(--plum-border)] px-3 text-[13px] font-semibold text-[var(--plum)] hover:bg-[var(--plum-soft)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:min-h-9"
          >
            <Sparkles className="size-3.5" aria-hidden="true" />
            Nhờ AI gợi ý món còn thiếu
          </button>
        ) : (
          <Link
            href={chatHref(askPrompt)}
            onClick={() => {
              if (!isWideDesktopViewport()) {
                shortlist.setOpen(false);
              }
            }}
            className="press mt-2.5 inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-full border border-[var(--plum-border)] px-3 text-[13px] font-semibold text-[var(--plum)] hover:bg-[var(--plum-soft)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:min-h-9"
          >
            <Sparkles className="size-3.5" aria-hidden="true" />
            Nhờ AI gợi ý món còn thiếu
          </Link>
        )
      ) : null}
    </section>
  );
}
