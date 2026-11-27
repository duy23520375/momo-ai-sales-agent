"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent } from "react";
import { Check, MessageCircleMore, Plus, ShieldCheck } from "lucide-react";
import {
  AnimatePresence,
  motion,
  useMotionTemplate,
  useMotionValue,
  useSpring,
  useTransform,
} from "motion/react";

import { chatHref, formatVnd, productImage } from "@/lib/catalog";
import type { CatalogProduct, CompatItem } from "@/lib/types";
import { cn } from "@/lib/utils";

import { CompatBadge } from "./DeviceLens";
import { flyToShortlist } from "./fly-to-shortlist";
import { shortlist } from "./shortlist";
import { useReducedMotionSafe } from "./Reveal";

const TILT_SPRING = { stiffness: 220, damping: 22, mass: 0.6 };

export function ProductCard({
  product,
  priority = false,
  aiMatch = null,
  compat = null,
}: {
  product: CatalogProduct;
  priority?: boolean;
  aiMatch?: "primary" | "related" | null;
  /** Nhãn của Ống kính tương thích khi khách đã chọn máy. */
  compat?: CompatItem | null;
}) {
  const reduce = useReducedMotionSafe();
  const [added, setAdded] = useState(false);
  // Toạ độ con trỏ chuẩn hoá [-0.5, 0.5] -> nghiêng 3D + vệt sáng phản chiếu (chỉ chuột thật)
  const px = useMotionValue(0);
  const py = useMotionValue(0);
  const rotateX = useSpring(useTransform(py, [-0.5, 0.5], [6, -6]), TILT_SPRING);
  const rotateY = useSpring(useTransform(px, [-0.5, 0.5], [-8, 8]), TILT_SPRING);
  const gx = useTransform(px, [-0.5, 0.5], [0, 100]);
  const gy = useTransform(py, [-0.5, 0.5], [0, 100]);
  const glare = useMotionTemplate`radial-gradient(380px circle at ${gx}% ${gy}%, rgb(255 255 255 / 0.13), transparent 50%)`;

  function handlePointerMove(e: PointerEvent<HTMLElement>) {
    if (reduce || e.pointerType !== "mouse") {
      return;
    }
    const rect = e.currentTarget.getBoundingClientRect();
    px.set((e.clientX - rect.left) / rect.width - 0.5);
    py.set((e.clientY - rect.top) / rect.height - 0.5);
  }

  function handlePointerLeave() {
    px.set(0);
    py.set(0);
  }
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const outOfStock = product.stock <= 0;
  const lowStock = !outOfStock && product.stock <= 5;
  const src = productImage(product);

  useEffect(() => {
    return () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
    };
  }, []);

  function handleAdd(e: MouseEvent<HTMLButtonElement>) {
    shortlist.add(product);
    flyToShortlist(e.currentTarget, productImage(product));
    setAdded(true);
    if (timerRef.current) {
      clearTimeout(timerRef.current);
    }
    timerRef.current = setTimeout(() => setAdded(false), 1300);
  }

  return (
    <motion.article
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      style={reduce ? undefined : { rotateX, rotateY, transformPerspective: 900 }}
      className={cn(
        "edge-glow group/media @container relative flex h-full flex-col overflow-hidden rounded-2xl bg-[var(--surface)] shadow-[0_20px_40px_-28px_rgb(0_0_0/0.9)] transition-shadow duration-300 hover:shadow-[0_28px_60px_-24px_rgb(124_92_255/0.45)]",
        aiMatch === "primary" &&
          "ring-2 ring-[#ff2d95]/80 shadow-[0_26px_64px_-22px_rgb(255_45_149/0.55)]",
        aiMatch === "related" &&
          "ring-1 ring-cyan-400/65 shadow-[0_22px_50px_-24px_rgb(34_211_238/0.4)]"
      )}
    >
      <motion.div
        aria-hidden="true"
        style={{ background: glare }}
        className="pointer-events-none absolute inset-0 z-10 opacity-0 transition-opacity duration-300 group-hover/media:opacity-100"
      />
      <Link
        href={`/san-pham/${encodeURIComponent(product.sku)}`}
        tabIndex={-1}
        aria-hidden="true"
        className="relative block aspect-[4/3] overflow-hidden bg-[var(--surface-warm)]"
      >
        <Image
          src={src}
          alt={product.name}
          fill
          sizes="(min-width: 1280px) 22vw, (min-width: 768px) 30vw, 92vw"
          priority={priority}
          unoptimized={!src.startsWith("/")}
          className={cn(
            "media-zoom object-cover",
            outOfStock && "opacity-55 grayscale"
          )}
        />
        <span className="absolute top-2.5 left-2.5 flex flex-wrap items-center gap-1.5 @min-[16rem]:top-3 @min-[16rem]:left-3">
          <span
            translate="no"
            className="rounded-full border border-white/10 bg-black/55 px-2.5 py-0.5 font-mono text-xs font-semibold tracking-wide text-white backdrop-blur-sm"
          >
            {product.sku}
          </span>
          {aiMatch === "primary" ? (
            <span className="rounded-full bg-gradient-to-r from-[#ff2d95] to-[#7c5cff] px-2.5 py-0.5 text-xs font-semibold text-white shadow-sm">
              ✦ AI chọn
            </span>
          ) : aiMatch === "related" ? (
            <span className="rounded-full border border-cyan-300/40 bg-black/65 px-2.5 py-0.5 text-xs font-semibold text-cyan-200 backdrop-blur-sm">
              ⇄ Chuẩn cổng
            </span>
          ) : null}
        </span>
        <span
          className={cn(
            // Thẻ hẹp: nhãn tồn kho xuống góc dưới để không đè lên mã SKU
            "absolute right-2.5 bottom-2.5 inline-flex @min-[16rem]:top-3 @min-[16rem]:right-3 @min-[16rem]:bottom-auto",
            " items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold backdrop-blur-sm",
            outOfStock
              ? "border-white/10 bg-black/60 text-white/70"
              : lowStock
                ? "border-amber-300/40 bg-black/60 text-[#fde68a]"
                : "border-emerald-300/30 bg-black/60 text-emerald-300"
          )}
        >
          <span
            aria-hidden="true"
            className={cn(
              "size-1.5 rounded-full",
              outOfStock
                ? "bg-[var(--ink-faint)]"
                : lowStock
                  ? "stock-pulse-rare bg-amber-400"
                  : "bg-emerald-400 shadow-[0_0_8px_rgb(52_211_153/0.9)]"
            )}
          />
          {outOfStock ? "Tạm hết" : lowStock ? `Còn ${product.stock}` : "Sẵn kho"}
        </span>
      </Link>

      {/* Container query: thẻ hẹp (lưới 2 cột mobile) thu padding & cho giá/nút xuống dòng */}
      <div className="flex flex-1 flex-col gap-3 p-3.5 @min-[16rem]:p-5">
        <div className="min-w-0">
          <p
            translate="no"
            className="font-mono text-xs font-semibold tracking-[0.12em] text-[var(--ink-faint)] uppercase"
          >
            {product.brand}
          </p>
          <Link
            href={`/san-pham/${encodeURIComponent(product.sku)}`}
            className="mt-1 line-clamp-2 rounded text-[14px] leading-snug @min-[16rem]:text-[15px] font-semibold text-pretty text-[var(--ink)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
          >
            {product.name}
          </Link>
          <CompatBadge verdict={compat} />
        </div>

        <div className="mt-auto flex flex-wrap items-end justify-between gap-x-3 gap-y-2.5 pt-1">
          <div>
            <p className="font-display text-[17px] font-bold tabular-nums text-[var(--ink)] @min-[16rem]:text-[19px]">
              {formatVnd(product.price)}
            </p>
            <p className="mt-0.5 flex items-center gap-1 text-xs text-[var(--ink-dim)]">
              <ShieldCheck className="size-3.5 text-[var(--success)]" aria-hidden="true" />
              Bảo hành {product.warranty_months} tháng
              <span className="sr-only">
                {" "}
                ·{" "}
                {outOfStock
                  ? "Tạm hết hàng"
                  : lowStock
                    ? `Sắp hết, còn ${product.stock} sản phẩm`
                    : "Sẵn kho"}
              </span>
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <Link
              href={chatHref(`Tư vấn giúp mình sản phẩm ${product.sku} - ${product.name}`)}
              aria-label={`Hỏi trợ lý AI về ${product.name}`}
              className="press flex size-11 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--paper)] sm:size-9 text-[var(--ink-dim)] hover:border-[var(--plum-border)] hover:bg-[var(--plum-soft)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <MessageCircleMore className="size-4" aria-hidden="true" />
            </Link>
            <button
              type="button"
              onClick={handleAdd}
              disabled={outOfStock}
              aria-label={
                outOfStock
                  ? `${product.name} đang tạm hết hàng`
                  : `Thêm ${product.name} vào danh sách báo giá`
              }
              className={cn(
                "press relative flex size-11 items-center justify-center overflow-hidden rounded-full text-white sm:size-9 disabled:cursor-not-allowed disabled:opacity-35 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]",
                added
                  ? "bg-emerald-600"
                  : "bg-gradient-to-br from-[#ff2d95] to-[#7c5cff] shadow-[0_8px_22px_-8px_rgb(255_45_149/0.8)]"
              )}
            >
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.span
                  key={added ? "ok" : "add"}
                  initial={{ opacity: 0, scale: 0.9, filter: "blur(2px)" }}
                  animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
                  exit={{ opacity: 0, scale: 0.9, filter: "blur(2px)" }}
                  transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
                  className="flex"
                >
                  {added ? (
                    <Check className="size-4" aria-hidden="true" />
                  ) : (
                    <Plus className="size-4" aria-hidden="true" />
                  )}
                </motion.span>
              </AnimatePresence>
            </button>
          </div>
        </div>
      </div>

      <span className="sr-only" aria-live="polite">
        {added ? `Đã thêm ${product.name} vào danh sách báo giá` : ""}
      </span>
    </motion.article>
  );
}

export function ProductCardSkeleton() {
  return (
    <div className="shimmer flex flex-col overflow-hidden rounded-2xl border border-[var(--line)] bg-[var(--surface)]">
      <div className="aspect-[4/3] bg-[var(--surface-warm)]" />
      <div className="space-y-3 p-5">
        <div className="h-3 w-16 rounded-full bg-[var(--surface-warm)]" />
        <div className="h-4 w-4/5 rounded-full bg-[var(--surface-warm)]" />
        <div className="h-4 w-1/2 rounded-full bg-[var(--surface-warm)]" />
        <div className="flex items-center justify-between pt-2">
          <div className="h-6 w-28 rounded-full bg-[var(--surface-warm)]" />
          <div className="size-9 rounded-full bg-[var(--surface-warm)]" />
        </div>
      </div>
    </div>
  );
}
