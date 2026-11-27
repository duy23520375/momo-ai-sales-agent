"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  Bot,
  Camera,
  CheckCircle2,
  HeartHandshake,
  Loader2,
  Magnet,
  RotateCcw,
  ShoppingBag,
} from "lucide-react";
import { animate, motion, useInView } from "motion/react";

import { CATEGORIES, chatHref } from "@/lib/catalog";
import type { CatalogProduct } from "@/lib/types";
import { cn } from "@/lib/utils";

import {
  AuroraBackdrop,
  FlashLayer,
  ParticleField,
  ScrollWordReveal,
  useFlashlight,
  usePauseOffscreen,
} from "./effects";
import { ProductCard, ProductCardSkeleton } from "./ProductCard";
import { Reveal, SectionHeading, useReducedMotionSafe } from "./Reveal";
import { useCatalog } from "./use-catalog";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

/* ───────────────────────────── Băng thông số kỹ thuật ───────────────────────────── */

const MARQUEE_ITEMS: { text: string; brand?: boolean }[] = [
  { text: "KeyFlow", brand: true },
  { text: "Trả góp 0% đơn từ 1.500.000₫ (3 hoặc 6 tháng)" },
  { text: "ErgoGlide", brand: true },
  { text: "Tương thích macOS · Windows · iPadOS" },
  { text: "PortLink", brand: true },
  { text: "Chiết khấu sỉ B2B 5% từ 10 món" },
  { text: "QuietWave", brand: true },
  { text: "Thanh toán VietQR tự động đối soát" },
  { text: "HaloBar", brand: true },
  { text: "Bảo hành chính hãng tới 24 tháng" },
  { text: "DeskCraft", brand: true },
  { text: "Giá & tồn kho lấy thẳng từ kho hàng" },
];

export function Marquee() {
  const sectionRef = useRef<HTMLElement>(null);
  usePauseOffscreen(sectionRef);
  const row = [...MARQUEE_ITEMS, ...MARQUEE_ITEMS];
  return (
    <section
      ref={sectionRef}
      aria-label="Thương hiệu & tiêu chuẩn dịch vụ"
      className="marquee relative border-y border-[var(--line)] bg-[rgb(var(--tint)/0.02)] py-5"
    >
      <div className="pointer-events-none absolute inset-y-0 left-0 z-10 w-20 bg-gradient-to-r from-[var(--paper)] to-transparent" />
      <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-20 bg-gradient-to-l from-[var(--paper)] to-transparent" />
      <div className="overflow-hidden">
        <ul className="marquee-track">
          {row.map((item, i) => (
            <li
              key={`${item.text}-${i}`}
              aria-hidden={i >= MARQUEE_ITEMS.length ? "true" : undefined}
              translate={item.brand ? "no" : undefined}
              className={cn(
                "flex items-center gap-6 pr-6 text-sm whitespace-nowrap sm:text-[15px]",
                item.brand
                  ? "font-display font-bold tracking-tight text-[var(--ink)]"
                  : "font-medium text-[var(--ink-dim)]"
              )}
            >
              {item.text}
              <span aria-hidden="true" className="size-1.5 rounded-full bg-gradient-to-r from-[#ff2d95] to-[#22d3ee] shadow-[0_0_10px_rgb(255_45_149/0.9)]" />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

/* ───────────────────────────── Danh mục (Bento lưới đều + đèn pin) ───────────────────────────── */

/**
 * Lưới 4 cột: 1 thẻ lớn 2×2 + 8 thẻ 1×1 = đúng 12 ô / 3 hàng, không bao giờ hụt ô.
 * Hàng có chiều cao cố định nên ảnh, tiêu đề và mô tả luôn thẳng hàng.
 */
export function CategoryBento() {
  const { items } = useCatalog();
  const gridRef = useRef<HTMLDivElement>(null);
  useFlashlight(gridRef);
  const counts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const p of items) {
      map[p.category] = (map[p.category] ?? 0) + 1;
    }
    return map;
  }, [items]);

  return (
    <section className="relative mx-auto max-w-7xl px-5 py-20 sm:px-8 sm:py-28">
      <SectionHeading
        index="01"
        eyebrow="Danh mục"
        title={
          <>
            Đủ món cho một góc máy <span className="text-neon">gọn và êm tay.</span>
          </>
        }
        description="Bàn phím gõ êm, chuột đỡ cổ tay, arm nâng màn hình, khay giấu dây — chia theo nhóm để bạn tìm nhanh món còn thiếu."
      />

      <div
        ref={gridRef}
        className="mt-12 grid auto-rows-[200px] grid-cols-2 gap-3 sm:auto-rows-[220px] sm:gap-4 lg:grid-cols-4 lg:auto-rows-[230px]"
      >
        {CATEGORIES.map((cat, i) => {
          const Icon = cat.icon;
          const featured = i === 0;
          return (
            <Reveal
              key={cat.name}
              delay={Math.min(i, 6) * 0.05}
              className={cn("min-w-0", featured && "col-span-2 row-span-2")}
            >
              <Link
                href={`/san-pham?danh-muc=${encodeURIComponent(cat.name)}`}
                style={{ ["--flash" as string]: cat.glow }}
                className="theme-dark flash-card group/cat relative flex size-full flex-col justify-end overflow-hidden rounded-3xl border border-[var(--line)] bg-[var(--surface)] p-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:p-5"
              >
                <Image
                  src={cat.cover}
                  alt=""
                  fill
                  sizes={featured ? "(min-width: 1024px) 50vw, 100vw" : "(min-width: 1024px) 25vw, 50vw"}
                  className="object-cover opacity-70 transition-[transform,opacity] duration-700 ease-[var(--ease-out)] group-hover/cat:scale-[1.07] group-hover/cat:opacity-90"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-[var(--paper)] via-[var(--paper)]/55 via-35% to-transparent" />
                {/* Scrim mép trên: giữ tương phản cho icon & nhãn trên ảnh sáng */}
                <div aria-hidden="true" className="absolute inset-x-0 top-0 h-24 bg-gradient-to-b from-black/45 to-transparent" />
                {/* Quầng màu riêng của từng nhóm */}
                <div
                  aria-hidden="true"
                  className="absolute -top-1/3 -right-1/4 size-2/3 rounded-full opacity-15 blur-3xl transition-opacity duration-500 group-hover/cat:opacity-35"
                  style={{ background: cat.glow }}
                />
                <FlashLayer />

                <div className="absolute top-4 right-4 left-4 flex items-center justify-between sm:top-5 sm:right-5 sm:left-5">
                  <span
                    // Nền màu nhóm + icon trắng: màu glow gốc quá tối, icon màu trên nền đen < 3:1
                    className="flex size-10 items-center justify-center rounded-2xl border border-white/15 text-white backdrop-blur-md transition-transform duration-300 ease-[var(--ease-out)] group-hover/cat:-translate-y-0.5"
                    style={{
                      background: `color-mix(in oklab, ${cat.glow} 78%, black)`,
                      boxShadow: `0 0 24px -6px ${cat.glow}`,
                    }}
                  >
                    <Icon className="size-5" aria-hidden="true" />
                  </span>
                  <span className="flex items-center gap-2">
                    {counts[cat.name] ? (
                      <span className="rounded-full border border-white/10 bg-black/45 px-2.5 py-1 font-mono text-xs font-semibold whitespace-nowrap tabular-nums text-white/85 backdrop-blur-md">
                        {counts[cat.name]} món
                      </span>
                    ) : null}
                    <span className="hidden size-8 sm:flex items-center justify-center rounded-full border border-white/10 bg-black/45 text-white/70 backdrop-blur-md transition-[background-color,color] duration-200 group-hover/cat:bg-white group-hover/cat:text-black">
                      <ArrowUpRight className="size-4" aria-hidden="true" />
                    </span>
                  </span>
                </div>

                <div className="relative min-w-0">
                  <h3
                    className={cn(
                      "font-display font-bold tracking-tight text-[var(--ink)]",
                      featured
                        ? "text-3xl sm:text-4xl"
                        : "line-clamp-2 text-[17px] leading-tight sm:text-lg"
                    )}
                  >
                    {cat.name}
                  </h3>
                  <p
                    className={cn(
                      "mt-1 text-[var(--ink-dim)]",
                      featured ? "max-w-sm text-sm sm:text-[15px]" : "line-clamp-2 text-[12.5px] leading-snug"
                    )}
                  >
                    {cat.tagline}
                  </p>
                </div>
              </Link>
            </Reveal>
          );
        })}
      </div>
    </section>
  );
}

/* ───────────────────────────── Con số kỹ thuật ───────────────────────────── */

function CountUp({ to, suffix = "" }: { to: number; suffix?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true });
  const reduce = useReducedMotionSafe();

  useEffect(() => {
    const node = ref.current;
    if (!inView || !node) {
      return;
    }
    if (reduce) {
      node.textContent = `${to}${suffix}`;
      return;
    }
    // Ghi thẳng vào DOM, không setState mỗi frame (animation-performance)
    const controls = animate(0, to, {
      duration: 1.2,
      ease: EASE_OUT,
      onUpdate: (v) => {
        node.textContent = `${Math.round(v)}${suffix}`;
      },
    });
    return () => controls.stop();
  }, [inView, reduce, to, suffix]);

  return (
    <span ref={ref} className="tabular-nums">
      0{suffix}
    </span>
  );
}

export function Stats() {
  const productCount = useCatalog().items.length;
  const stats = [
    { value: productCount || 50, suffix: "", label: "món đang bán, tồn kho cập nhật liên tục" },
    { value: 9, suffix: "", label: "nhóm thiết bị cho bàn làm việc" },
    { value: 24, suffix: "", label: "tháng bảo hành chính hãng tối đa" },
    { value: 0, suffix: "%", label: "lãi suất trả góp 3 hoặc 6 tháng" },
  ];

  return (
    <section className="mx-auto max-w-7xl px-5 sm:px-8">
      <div className="edge-glow relative grid grid-cols-2 overflow-hidden rounded-3xl bg-[var(--surface)]/70 backdrop-blur-xl md:grid-cols-4">
        <div aria-hidden="true" className="scan-line pointer-events-none absolute inset-y-0 left-0 w-1/4 bg-gradient-to-r from-transparent via-white/[0.06] to-transparent" />
        {stats.map((s, i) => (
          <Reveal
            key={s.label}
            delay={i * 0.05}
            className={cn(
              "p-6 sm:p-8",
              i > 0 && "border-[var(--line)] md:border-l",
              i % 2 === 1 && "border-l",
              i >= 2 && "border-t md:border-t-0"
            )}
          >
            <p className="font-display text-neon text-4xl font-extrabold tracking-tight sm:text-5xl">
              <CountUp to={s.value} suffix={s.suffix} />
            </p>
            <p className="mt-2 text-[13.5px] leading-snug text-[var(--ink-dim)]">{s.label}</p>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

/* ───────────────────────────── Sản phẩm nổi bật ───────────────────────────── */

function pickFeatured(items: CatalogProduct[], n: number): CatalogProduct[] {
  const seen = new Set<string>();
  const first: CatalogProduct[] = [];
  const rest: CatalogProduct[] = [];
  for (const p of items) {
    if (p.stock > 0 && !seen.has(p.category)) {
      seen.add(p.category);
      first.push(p);
    } else if (p.stock > 0) {
      rest.push(p);
    }
  }
  return [...first, ...rest].slice(0, n);
}

export function FeaturedProducts() {
  const catalog = useCatalog();
  const featured = useMemo(() => pickFeatured(catalog.items, 8), [catalog.items]);

  return (
    <section className="mx-auto max-w-7xl px-5 pt-6 pb-20 sm:px-8 sm:pt-10 sm:pb-24">
      <div className="flex flex-wrap items-end justify-between gap-6">
        <SectionHeading
          index="02"
          eyebrow="Bán chạy"
          title="Thiết bị được hỏi mua nhiều nhất"
          description="Bấm + để gom món vào danh sách, xong nhờ trợ lý lập báo giá trọn bộ — có cả giá sỉ và trả góp."
        />
        <Reveal>
          <Link
            href="/san-pham"
            className="press group inline-flex items-center gap-2 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-5 py-2.5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
          >
            Xem toàn bộ {catalog.items.length || 50} món
            <ArrowRight
              className="size-4 transition-transform duration-200 ease-[var(--ease-out)] group-hover:translate-x-1"
              aria-hidden="true"
            />
          </Link>
        </Reveal>
      </div>

      <div className="mt-10 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        {catalog.status === "loading"
          ? Array.from({ length: 8 }, (_, i) => <ProductCardSkeleton key={i} />)
          : null}
        {catalog.status === "ready"
          ? featured.map((p, i) => (
              <Reveal key={p.sku} delay={(i % 4) * 0.04}>
                <ProductCard product={p} />
              </Reveal>
            ))
          : null}
      </div>
      {catalog.status === "error" ? (
        <CatalogError message={catalog.error} onRetry={catalog.retry} />
      ) : null}
    </section>
  );
}

export function CatalogError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="mt-6 flex flex-col items-center gap-4 rounded-3xl border border-[var(--line)] bg-[var(--surface)] p-10 text-center"
    >
      <p className="max-w-md text-sm text-[var(--ink-dim)]">{message}</p>
      <div className="flex flex-wrap justify-center gap-3">
        <button
          type="button"
          onClick={onRetry}
          className="press inline-flex items-center gap-2 rounded-full bg-[var(--carbon)] px-5 py-2.5 text-sm font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
        >
          <RotateCcw className="size-4" aria-hidden="true" /> Thử tải lại
        </button>
        <Link
          href="/chat"
          className="press inline-flex items-center gap-2 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-5 py-2.5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
        >
          <Bot className="size-4" aria-hidden="true" /> Mở trợ lý AI
        </Link>
      </div>
    </div>
  );
}

/* ───────────── Khối nhấn tối duy nhất: Kiến trúc AI Sales Concierge (#tro-ly-ai) ───────────── */

const JOURNEY = [
  {
    icon: Magnet,
    stage: "Trước khi mua",
    share: 20,
    title: "Khơi gợi & hiểu đúng cấu hình",
    body: "Hỏi gọn thiết bị đang dùng, không gian bàn và ngân sách; nhận diện nhu cầu mua lẻ hoặc mua sỉ doanh nghiệp.",
    tone: "#34D399",
  },
  {
    icon: ShoppingBag,
    stage: "Khi chốt đơn",
    share: 60,
    title: "Tư vấn tương thích, báo giá & VietQR",
    body: "Gợi ý món tương thích, báo giá kèm chiết khấu sỉ hoặc trả góp 0%, rồi tạo mã VietQR để thanh toán ngay.",
    tone: "#F43F8E",
  },
  {
    icon: HeartHandshake,
    stage: "Sau khi mua",
    share: 20,
    title: "Hậu mãi, bảo hành & duyệt ngoại lệ",
    body: "Xác thực SĐT tra cứu đơn, hướng dẫn khắc phục lỗi kỹ thuật, mở phiếu bảo hành hoặc chuyển chủ shop phê duyệt.",
    tone: "#FBBF24",
  },
];

type DemoStep = 0 | 1 | 2 | 3 | 4 | 5;

const DEMO_TOOLS = [
  { name: "search_products", label: "Tìm món hợp với MacBook" },
  { name: "calculate_quote", label: "Tính giá & trả góp 0%" },
];

function ChatDemo() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "100000px 0px -120px 0px" });
  const reduce = useReducedMotionSafe();
  const [step, setStep] = useState<DemoStep>(0);
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (!inView) {
      return;
    }
    const timings = reduce ? [0, 0, 0, 0, 0] : [250, 1150, 2100, 2950, 3850];
    const timers = timings.map((t, i) => setTimeout(() => setStep((i + 1) as DemoStep), t));
    return () => timers.forEach(clearTimeout);
  }, [inView, run, reduce]);

  function replay() {
    setStep(0);
    setRun((n) => n + 1);
  }

  const bubble = {
    initial: { opacity: 0, y: 10, scale: 0.98 },
    animate: { opacity: 1, y: 0, scale: 1 },
    transition: { duration: 0.32, ease: EASE_OUT },
  };

  return (
    <div ref={ref} className="beam-border relative overflow-hidden rounded-[1.75rem] border border-white/12 bg-[var(--panel)] shadow-[0_40px_100px_-30px_rgb(124_92_255/0.55)]">
      <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <span className="relative flex size-8 items-center justify-center rounded-xl bg-[var(--plum)] text-white">
            <Bot className="size-4" aria-hidden="true" />
            <span className="absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full border-2 border-[var(--panel)] bg-emerald-400" />
          </span>
          <div>
            <p className="text-sm font-semibold text-white">Trợ lý TechDesk</p>
            <p className="text-xs text-emerald-300">Thường trả lời trong vài giây</p>
          </div>
        </div>
        <span className="hidden shrink-0 rounded-full border border-white/10 bg-white/5 px-2.5 py-1 font-mono text-xs font-medium whitespace-nowrap text-white/65 uppercase sm:inline-flex">
          Ví dụ
        </span>
      </div>

      <div className="flex min-h-[370px] flex-col gap-3 p-5" aria-live="polite">
        {step >= 1 ? (
          <motion.div
            {...bubble}
            className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-[var(--plum)] px-4 py-2.5 text-sm leading-relaxed text-white"
          >
            Mình dùng MacBook Air M2, cần setup gọn để code cả ngày. Gợi ý giúp mình với!
          </motion.div>
        ) : null}

        {step >= 2 ? (
          <motion.div {...bubble} className="flex flex-wrap gap-2">
            {DEMO_TOOLS.map((tool, i) => {
              const done = step >= 3 + i;
              const visible = step >= 2 + i;
              if (!visible) {
                return null;
              }
              return (
                <motion.span
                  key={tool.name}
                  initial={{ opacity: 0, scale: 0.95 }}
                  animate={{ opacity: 1, scale: 1 }}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs transition-colors duration-200",
                    done
                      ? "border-emerald-400/30 bg-emerald-400/10 text-[#a7f3d0]"
                      : "border-white/12 bg-white/5 text-white/75"
                  )}
                >
                  {done ? (
                    <CheckCircle2 className="size-3.5" aria-hidden="true" />
                  ) : (
                    <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                  )}
                  <span className="font-sans">{tool.label}</span>
                </motion.span>
              );
            })}
          </motion.div>
        ) : null}

        {step >= 2 && step < 5 ? (
          <div className="flex items-center gap-1.5 px-1">
            <span className="sr-only">Trợ lý đang soạn câu trả lời</span>
            <span className="typing-dot" aria-hidden="true" />
            <span className="typing-dot" style={{ animationDelay: "0.15s" }} aria-hidden="true" />
            <span className="typing-dot" style={{ animationDelay: "0.3s" }} aria-hidden="true" />
          </div>
        ) : null}

        {step >= 5 ? (
          <motion.div
            {...bubble}
            className="max-w-[92%] space-y-3 rounded-2xl rounded-bl-sm border border-white/10 bg-[rgb(var(--tint)/0.05)] px-4 py-3.5 text-sm leading-relaxed text-white/90"
          >
            <p>
              Với MacBook Air M2, mình gợi ý bộ 3 món đồng bộ: phím cơ không dây{" "}
              <span translate="no" className="font-mono whitespace-nowrap text-[#FF7AB8]">
                KB-001
              </span>{" "}
              có sẵn hàng phím Mac, chuột công thái học{" "}
              <span translate="no" className="font-mono whitespace-nowrap text-[#FF7AB8]">
                MS-001
              </span>{" "}
              và hub{" "}
              <span translate="no" className="font-mono whitespace-nowrap text-[#FF7AB8]">
                HUB-001
              </span>{" "}
              xuất HDMI 4K60 kèm sạc PD 100W.
            </p>
            <div className="grid grid-cols-3 gap-2">
              {["/products/KB-001.webp", "/products/MS-001.webp", "/products/HUB-001.webp"].map(
                (src, i) => (
                  <motion.div
                    key={src}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3, delay: 0.06 + i * 0.05, ease: EASE_OUT }}
                    className="overflow-hidden rounded-xl border border-white/10 bg-[var(--surface-warm)]"
                  >
                    <Image
                      src={src}
                      alt=""
                      width={240}
                      height={180}
                      className="aspect-[4/3] w-full object-cover"
                    />
                  </motion.div>
                )
              )}
            </div>
            <p className="text-xs text-white/65">
              Bạn muốn mình lập bảng báo giá chi tiết và kiểm tra kỳ trả góp 0% (3 hoặc 6 tháng) ngay nhé?
            </p>
          </motion.div>
        ) : null}
      </div>

      <div className="flex items-center gap-2 border-t border-white/10 bg-black/20 p-3">
        <Link
          href={chatHref(
            "Mình dùng MacBook Air M2, cần setup gọn để code cả ngày. Gợi ý giúp mình với!"
          )}
          className="press flex h-11 min-w-0 flex-1 items-center justify-between gap-2 rounded-full border border-white/12 bg-[rgb(var(--tint)/0.06)] pr-1.5 pl-4 text-sm text-white/80 hover:bg-[rgb(var(--tint)/0.12)] hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#F43F8E]"
        >
          <span className="min-w-0 truncate">Mở thật câu hỏi này trong phòng chat…</span>
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-[var(--plum)] text-white">
            <ArrowRight className="size-4" aria-hidden="true" />
          </span>
        </Link>
        <button
          type="button"
          onClick={replay}
          aria-label="Phát lại hội thoại minh họa"
          className="press flex size-11 items-center justify-center rounded-full border border-white/12 bg-[rgb(var(--tint)/0.06)] text-white/75 hover:bg-[rgb(var(--tint)/0.12)] hover:text-white focus-visible:outline-2 focus-visible:outline-[#F43F8E]"
        >
          <RotateCcw className="size-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

export function AiShowcase() {
  const sectionRef = useRef<HTMLElement>(null);
  usePauseOffscreen(sectionRef);
  const reduce = useReducedMotionSafe();
  return (
    <section ref={sectionRef} id="tro-ly-ai" className="mx-auto max-w-7xl scroll-mt-24 px-5 py-6 sm:px-8">
      <div className="theme-dark edge-glow relative isolate overflow-hidden rounded-[2rem] bg-[var(--panel)] px-5 py-16 text-[var(--ink)] sm:rounded-[2.5rem] sm:px-12 sm:py-22">
        <AuroraBackdrop />
        <ParticleField density={0.7} />
        <div className="grid grid-cols-[minmax(0,1fr)] items-center gap-12 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:gap-14">
          <div>
            <SectionHeading
              index="04"
              eyebrow="Trợ lý TechDesk"
              title={
                <>
                  Hỏi như hỏi người bán quen,{" "}
                  <span className="text-[#FF7AB8]">giá tính đúng từng đồng.</span>
                </>
              }
              description="Nói máy bạn đang dùng và ngân sách, trợ lý gợi ý món hợp, báo giá và tạo mã thanh toán ngay trong khung chat. Con số nào cũng lấy từ hệ thống cửa hàng, không đoán."
            />

            {/* Thanh tỷ trọng 20 – 60 – 20 */}
            <Reveal delay={0.08} className="mt-8">
              <div className="flex h-2.5 w-full gap-1.5 overflow-hidden rounded-full bg-white/10 p-0.5">
                {JOURNEY.map((j, i) => (
                  <motion.div
                    key={j.stage}
                    className="h-full origin-left rounded-full"
                    style={{ width: `${j.share}%`, background: j.tone }}
                    initial={{ scaleX: reduce ? 1 : 0 }}
                    whileInView={{ scaleX: 1 }}
                    viewport={{ once: true }}
                    transition={{
                      duration: 0.7,
                      delay: reduce ? 0 : 0.15 + i * 0.18,
                      ease: EASE_OUT,
                    }}
                  />
                ))}
              </div>
            </Reveal>

            <div className="mt-6 space-y-3">
              {JOURNEY.map((j, i) => {
                const Icon = j.icon;
                return (
                  <Reveal key={j.stage} delay={0.1 + i * 0.06}>
                    <div className="flex gap-4 rounded-2xl border border-white/10 bg-[rgb(var(--tint)/0.04)] p-4">
                      <span
                        className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-[rgb(var(--tint)/0.05)]"
                        style={{ color: j.tone }}
                      >
                        <Icon className="size-5" aria-hidden="true" />
                      </span>
                      <div>
                        <p className="flex flex-wrap items-baseline gap-2 font-semibold text-white">
                          {j.title}
                          <span
                            className="font-mono text-xs font-semibold"
                            style={{ color: j.tone }}
                          >
                            {j.stage}
                          </span>
                        </p>
                        <p className="mt-1 text-[13.5px] leading-relaxed text-white/70">{j.body}</p>
                      </div>
                    </div>
                  </Reveal>
                );
              })}
            </div>
          </div>

          <Reveal delay={0.08}>
            <ChatDemo />
          </Reveal>
        </div>
      </div>
    </section>
  );
}

/* ───────────────────────────── Kêu gọi hành động cuối trang ───────────────────────────── */

export function CtaBand() {
  const sectionRef = useRef<HTMLElement>(null);
  usePauseOffscreen(sectionRef);
  return (
    <section ref={sectionRef} className="mx-auto max-w-7xl px-5 pt-20 sm:px-8">
      <Reveal>
        <div className="beam-border relative isolate overflow-hidden rounded-[2rem] bg-[var(--panel)] px-6 py-16 text-center sm:rounded-[2.5rem] sm:px-12 sm:py-20">
          <AuroraBackdrop dense />
          <ParticleField density={1.2} />
                    <div className="relative">
            <span className="mx-auto inline-flex size-12 items-center justify-center rounded-2xl border border-[var(--plum-border)] bg-[var(--plum-soft)] text-[var(--plum)]">
              <Camera className="size-5" aria-hidden="true" />
            </span>
            <h2 className="font-display mx-auto mt-4 max-w-3xl text-3xl leading-tight font-extrabold tracking-[-0.025em] text-balance text-[var(--ink)] sm:text-5xl">
              Chụp ảnh góc bàn hiện tại, <span className="text-neon">AI gợi ý mảnh ghép còn thiếu.</span>
            </h2>
            <p className="mx-auto mt-4 max-w-xl text-[15px] leading-relaxed text-pretty text-[var(--ink-dim)]">
              Gửi ảnh bàn làm việc, danh sách mua sỉ viết tay hay biên lai chuyển khoản — trợ lý đọc ảnh, báo giá và tạo mã VietQR trong cùng một cuộc trò chuyện.
            </p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <Link
                href="/chat"
                className="press inline-flex h-12 w-full items-center justify-center gap-2 rounded-full bg-[var(--plum)] px-7 sm:w-auto text-sm font-semibold text-white shadow-[0_12px_28px_-12px_rgb(165_0_100/0.65)] hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
              >
                <Bot className="size-4" aria-hidden="true" />
                Hỏi trợ lý ngay
              </Link>
              <Link
                href={chatHref("Công ty mình cần setup 15 góc làm việc mới, báo giá sỉ giúp mình")}
                className="press inline-flex h-12 w-full items-center justify-center gap-2 rounded-full border border-[var(--line-strong)] bg-[var(--paper)] px-7 sm:w-auto text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
              >
                Nhận báo giá doanh nghiệp
              </Link>
            </div>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

/* ───────────────────────────── Tuyên ngôn cuộn-hiện-chữ ───────────────────────────── */

export function Manifesto() {
  return (
    <section className="relative isolate mx-auto max-w-5xl overflow-hidden px-5 py-20 sm:px-8 sm:py-28">
      <ParticleField density={0.5} />
      <p className="mb-6 flex items-center justify-center gap-3 text-[13px] font-medium text-[var(--ink-dim)]">
        <span aria-hidden="true" className="h-px w-10 bg-gradient-to-r from-transparent to-[var(--neon-pink)]" />
        Vì sao chọn TechDesk
        <span aria-hidden="true" className="h-px w-10 bg-gradient-to-l from-transparent to-[var(--neon-violet)]" />
      </p>
      <ScrollWordReveal
        className="font-display text-center text-3xl leading-[1.2] font-bold tracking-[-0.02em] text-balance text-[var(--ink)] sm:text-5xl"
        accent={["AI", "từng", "con", "số", "chính", "xác."]}
        text="Không còn đoán mò cổng kết nối hay ngồi cộng giá. AI hiểu máy bạn đang dùng, chọn đúng món tương thích, và từng con số trong báo giá đều do hệ thống tính chính xác."
      />
    </section>
  );
}
