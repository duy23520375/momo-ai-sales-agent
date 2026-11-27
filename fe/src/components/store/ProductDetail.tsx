"use client";

import Image from "next/image";
import Link from "next/link";
import { use, useEffect, useMemo, useRef, useState, type MouseEvent, type PointerEvent } from "react";
import {
  BadgePercent,
  Bot,
  Check,
  ChevronRight,
  PackageCheck,
  Plus,
  ShieldCheck,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import {
  chatHref,
  formatVnd,
  productImage,
  specLabel,
  specValue,
} from "@/lib/catalog";
import { cn } from "@/lib/utils";

import { CatalogError } from "./HomeSections";
import { ProductCard } from "./ProductCard";
import { Reveal, useReducedMotionSafe } from "./Reveal";
import { flyToShortlist } from "./fly-to-shortlist";
import { shortlist } from "./shortlist";
import { AuroraBackdrop } from "./effects";
import { useCatalog } from "./use-catalog";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;
const LIST_SPECS = new Set(["in_the_box", "use_cases"]);

function ZoomImage({ src, alt, dim }: { src: string; alt: string; dim: boolean }) {
  const imgRef = useRef<HTMLImageElement>(null);
  const reduce = useReducedMotionSafe();

  function handleMove(e: PointerEvent<HTMLDivElement>) {
    const img = imgRef.current;
    if (!img || reduce || e.pointerType !== "mouse") {
      return;
    }
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * 100;
    const y = ((e.clientY - rect.top) / rect.height) * 100;
    img.style.transformOrigin = `${x}% ${y}%`;
    img.style.transform = "scale(1.65)";
  }

  function handleLeave() {
    const img = imgRef.current;
    if (img) {
      img.style.transform = "scale(1)";
    }
  }

  return (
    <div
      onPointerMove={handleMove}
      onPointerLeave={handleLeave}
      className="relative aspect-[4/3] cursor-zoom-in overflow-hidden rounded-3xl border border-[var(--line)] bg-[var(--surface-warm)]"
    >
      <Image
        ref={imgRef}
        src={src}
        alt={alt}
        fill
        priority
        sizes="(min-width: 1024px) 50vw, 100vw"
        unoptimized={!src.startsWith("/")}
        className={cn(
          "object-cover transition-transform duration-250 ease-[var(--ease-out)]",
          dim && "opacity-55 grayscale"
        )}
      />
    </div>
  );
}

function StockMeter({ stock }: { stock: number }) {
  const reduce = useReducedMotionSafe();
  const ratio = Math.min(1, stock / 30);
  const tone = stock <= 0 ? "#8A877F" : stock <= 5 ? "#FBBF24" : "#34D399";
  return (
    <div className="rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-4">
      <div className="flex items-center justify-between text-sm">
        <span className="flex items-center gap-2 font-semibold text-[var(--ink)]">
          <PackageCheck className="size-4" style={{ color: tone }} aria-hidden="true" />
          {stock <= 0
            ? "Tạm hết hàng"
            : stock <= 5
              ? `Sắp hết — chỉ còn ${stock} sản phẩm`
              : `Sẵn kho (${stock} sản phẩm)`}
        </span>
      </div>
      <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-[var(--surface-warm)]">
        <motion.div
          className="h-full origin-left rounded-full"
          style={{ background: tone, width: `${Math.max(ratio, stock > 0 ? 0.05 : 0) * 100}%` }}
          initial={{ scaleX: reduce ? 1 : 0 }}
          animate={{ scaleX: 1 }}
          transition={{ duration: 0.65, delay: 0.15, ease: EASE_OUT }}
        />
      </div>
    </div>
  );
}

function safeDecodeSku(raw: string): string {
  try {
    return decodeURIComponent(raw).toUpperCase();
  } catch {
    return raw.toUpperCase();
  }
}

export function ProductDetail({ params }: { params: Promise<{ sku: string }> }) {
  const { sku: rawSku } = use(params);
  const sku = safeDecodeSku(rawSku);
  const reduce = useReducedMotionSafe();
  const catalog = useCatalog();
  const [added, setAdded] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
    };
  }, []);

  const product = catalog.items.find((p) => p.sku === sku);
  const related = useMemo(
    () =>
      product
        ? catalog.items
            .filter((p) => p.category === product.category && p.sku !== product.sku)
            .slice(0, 4)
        : [],
    [catalog.items, product]
  );

  if (catalog.status === "loading") {
    return <ProductDetailSkeleton />;
  }
  if (catalog.status === "error") {
    return (
      <div className="mx-auto max-w-7xl px-5 pt-32 sm:px-8">
        <CatalogError message={catalog.error} onRetry={catalog.retry} />
      </div>
    );
  }
  if (!product) {
    return (
      <div className="mx-auto flex max-w-xl flex-col items-center px-5 pt-36 text-center">
        <p translate="no" className="font-mono text-sm font-semibold text-[var(--plum)]">
          {sku}
        </p>
        <h1 className="font-display mt-3 text-4xl font-extrabold text-[var(--ink)]">
          Không tìm thấy sản phẩm
        </h1>
        <p className="mt-3 text-[var(--ink-dim)]">
          Mã sản phẩm không tồn tại hoặc đã ngừng kinh doanh tại TechDesk.
        </p>
        <Link
          href="/san-pham"
          className="press mt-8 rounded-full bg-[var(--carbon)] px-6 py-3 text-sm font-semibold text-white"
        >
          Xem tất cả sản phẩm
        </Link>
      </div>
    );
  }

  const outOfStock = product.stock <= 0;
  const specs = Object.entries(product.specs ?? {});
  const tableSpecs = specs.filter(([k]) => !LIST_SPECS.has(k));
  const useCases = (product.specs?.use_cases as unknown[] | undefined) ?? [];
  const inBox = (product.specs?.in_the_box as unknown[] | undefined) ?? [];

  const enter = (delay: number) => ({
    initial: { opacity: 0, y: reduce ? 0 : 12 },
    animate: { opacity: 1, y: 0 },
    transition: { duration: 0.4, delay: reduce ? 0 : delay, ease: EASE_OUT },
  });

  function handleAdd(e: MouseEvent<HTMLButtonElement>) {
    if (!product) {
      return;
    }
    shortlist.add(product);
    flyToShortlist(e.currentTarget, productImage(product));
    setAdded(true);
    if (timerRef.current) {
      clearTimeout(timerRef.current);
    }
    timerRef.current = setTimeout(() => setAdded(false), 1400);
  }

  return (
    <div className="relative isolate mx-auto max-w-7xl px-5 pt-26 sm:px-8 sm:pt-30">
      <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[560px] w-screen -translate-x-1/2" />
      <nav
        aria-label="Đường dẫn"
        className="flex flex-wrap items-center gap-1.5 text-sm text-[var(--ink-dim)]"
      >
        <Link href="/" className="hover:text-[var(--ink)]">
          Trang chủ
        </Link>
        <ChevronRight className="size-3.5 text-[var(--ink-faint)]" aria-hidden="true" />
        <Link
          href={`/san-pham?danh-muc=${encodeURIComponent(product.category)}`}
          className="hover:text-[var(--ink)]"
        >
          {product.category}
        </Link>
        <ChevronRight className="size-3.5 text-[var(--ink-faint)]" aria-hidden="true" />
        <span translate="no" className="font-mono font-medium text-[var(--ink)]">
          {product.sku}
        </span>
      </nav>

      <div className="mt-6 grid gap-10 lg:grid-cols-2 lg:gap-14">
        <motion.div
          initial={{ opacity: 0, scale: reduce ? 1 : 0.98 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.45, ease: EASE_OUT }}
          className="lg:sticky lg:top-26 lg:self-start"
        >
          <ZoomImage src={productImage(product)} alt={product.name} dim={outOfStock} />
          <p className="mt-2.5 hidden text-center text-xs text-[var(--ink-faint)] lg:block">
            Rê chuột trên ảnh để soi chi tiết hoàn thiện bề mặt
          </p>
        </motion.div>

        <div>
          <motion.p
            {...enter(0.04)}
            className="text-[13px] font-semibold text-[var(--plum)]"
          >
            <span translate="no">{product.brand}</span> · {product.category}
          </motion.p>
          <motion.h1
            {...enter(0.08)}
            className="font-display mt-2.5 text-3xl leading-[1.1] font-extrabold tracking-[-0.025em] text-balance text-[var(--ink)] sm:text-[2.5rem]"
          >
            {product.name}
          </motion.h1>
          <motion.div {...enter(0.12)} className="mt-5 flex flex-wrap items-end gap-x-4 gap-y-2">
            <p className="font-display text-4xl font-extrabold tabular-nums text-[var(--ink)]">
              {formatVnd(product.price)}
            </p>
            <p className="flex items-center gap-1.5 pb-1 text-sm text-[var(--ink-dim)]">
              <ShieldCheck className="size-4 text-[var(--success)]" aria-hidden="true" />
              Bảo hành chính hãng {product.warranty_months} tháng
            </p>
          </motion.div>

          <motion.div {...enter(0.16)} className="mt-5">
            <StockMeter stock={product.stock} />
          </motion.div>

          <motion.p {...enter(0.2)} className="mt-5 leading-relaxed text-pretty text-[var(--ink-dim)]">
            {product.description}
          </motion.p>

          <motion.div {...enter(0.24)} className="mt-7 flex flex-col gap-3 sm:flex-row">
            <button
              type="button"
              onClick={handleAdd}
              disabled={outOfStock}
              className={cn(
                "press relative inline-flex h-12 items-center sm:flex-1 justify-center gap-2 overflow-hidden rounded-full px-6 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]",
                added
                  ? "bg-[#047857]"
                  : "bg-[var(--plum)] shadow-[0_12px_28px_-12px_rgb(165_0_100/0.6)] hover:bg-[var(--plum-hover)]"
              )}
            >
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.span
                  key={added ? "ok" : "add"}
                  initial={{ opacity: 0, y: 8, filter: "blur(2px)" }}
                  animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                  exit={{ opacity: 0, y: -8, filter: "blur(2px)" }}
                  transition={{ duration: 0.2, ease: EASE_OUT }}
                  className="flex items-center gap-2"
                >
                  {added ? (
                    <Check className="size-4" aria-hidden="true" />
                  ) : (
                    <Plus className="size-4" aria-hidden="true" />
                  )}
                  {outOfStock
                    ? "Tạm hết hàng"
                    : added
                      ? "Đã thêm vào danh sách báo giá"
                      : "Thêm vào danh sách báo giá"}
                </motion.span>
              </AnimatePresence>
            </button>
            <Link
              href={chatHref(
                outOfStock
                  ? `Mẫu ${product.sku} (${product.name}) đang tạm hết hàng, gợi ý giúp mình mẫu tương đương sẵn kho nhé.`
                  : `Tư vấn giúp mình sản phẩm ${product.sku} - ${product.name}. Có tương thích với máy của mình không?`
              )}
              className="press inline-flex h-12 items-center justify-center gap-2 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-6 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)]"
            >
              <Bot className="size-4 text-[var(--plum)]" aria-hidden="true" />
              {outOfStock ? "Nhờ AI tìm mẫu thay thế" : "Hỏi AI tương thích"}
            </Link>
          </motion.div>

          <motion.div {...enter(0.28)}>
            <Link
              href={chatHref(`Báo giá trả góp 0% và ưu đãi mua kèm cho 1 x ${product.sku}`)}
              className="group mt-3 flex items-center justify-between rounded-2xl border border-[var(--plum-border)] bg-[var(--plum-soft)] px-4 py-3 text-sm font-medium text-[var(--plum)] transition-colors hover:bg-[#FCE7F3]"
            >
              <span className="flex items-center gap-2">
                <BadgePercent className="size-4 shrink-0" aria-hidden="true" />
                Nhờ AI tính phương án trả góp 0% hoặc chiết khấu mua sỉ cho mã này
              </span>
              <ChevronRight
                className="size-4 shrink-0 transition-transform duration-200 group-hover:translate-x-0.5"
                aria-hidden="true"
              />
            </Link>
          </motion.div>

          {useCases.length > 0 ? (
            <motion.div {...enter(0.32)} className="mt-8">
              <p className="text-[13px] font-semibold text-[var(--ink)]">
                Nhu cầu phù hợp
              </p>
              <div className="mt-2.5 flex flex-wrap gap-2">
                {useCases.map((u) => (
                  <span
                    key={String(u)}
                    className="rounded-full border border-[var(--line)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--ink)]"
                  >
                    {String(u)}
                  </span>
                ))}
              </div>
            </motion.div>
          ) : null}

          {tableSpecs.length > 0 ? (
            <Reveal className="mt-8">
              <p className="text-[13px] font-semibold text-[var(--ink)]">
                Thông số kỹ thuật
              </p>
              <dl className="mt-2.5 divide-y divide-[var(--line)] overflow-hidden rounded-2xl border border-[var(--line)] bg-[var(--surface)]">
                {tableSpecs.map(([k, v]) => (
                  <div
                    key={k}
                    className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-4 px-4 py-3 text-sm"
                  >
                    <dt className="text-[var(--ink-dim)]">{specLabel(k)}</dt>
                    <dd className="break-words font-medium text-[var(--ink)]">{specValue(v)}</dd>
                  </div>
                ))}
              </dl>
            </Reveal>
          ) : null}

          {inBox.length > 0 ? (
            <Reveal className="mt-8">
              <p className="text-[13px] font-semibold text-[var(--ink)]">
                Phụ kiện trong hộp
              </p>
              <ul className="mt-2.5 grid gap-2 sm:grid-cols-2">
                {inBox.map((it) => (
                  <li key={String(it)} className="flex items-center gap-2 text-sm text-[var(--ink)]">
                    <Check className="size-4 shrink-0 text-[var(--success)]" aria-hidden="true" />
                    {String(it)}
                  </li>
                ))}
              </ul>
            </Reveal>
          ) : null}
        </div>
      </div>

      {related.length > 0 ? (
        <section className="mt-20">
          <Reveal>
            <h2 className="font-display text-2xl font-bold tracking-tight text-[var(--ink)] sm:text-3xl">
              Cùng danh mục {product.category.toLowerCase()}
            </h2>
          </Reveal>
          <div className="mt-7 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {related.map((p, i) => (
              <Reveal key={p.sku} delay={i * 0.04}>
                <ProductCard product={p} />
              </Reveal>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}

export function ProductDetailSkeleton() {
  return (
    <div className="mx-auto grid max-w-7xl gap-10 px-5 pt-30 sm:px-8 lg:grid-cols-2">
      <div className="shimmer aspect-[4/3] rounded-3xl bg-[var(--surface-warm)]" />
      <div className="space-y-4 pt-2">
        <div className="h-3 w-40 rounded-full bg-[var(--surface-warm)]" />
        <div className="h-10 w-4/5 rounded-2xl bg-[var(--surface-warm)]" />
        <div className="h-10 w-1/3 rounded-2xl bg-[var(--surface-warm)]" />
        <div className="h-20 w-full rounded-2xl bg-[var(--surface-warm)]" />
        <div className="h-12 w-full rounded-full bg-[var(--surface-warm)]" />
      </div>
    </div>
  );
}
