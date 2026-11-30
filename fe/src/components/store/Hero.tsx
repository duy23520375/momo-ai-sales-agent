"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import {
  ArrowRight,
  BadgePercent,
  Bot,
  Building2,
  Check,
  Plus,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  AnimatePresence,
  motion,
  useMotionTemplate,
  useMotionValue,
  useSpring,
  useTransform,
  type MotionValue,
} from "motion/react";

import { chatHref, formatVnd, productImage } from "@/lib/catalog";
import type { CatalogProduct } from "@/lib/types";
import { cn } from "@/lib/utils";

import { AuroraBackdrop, ParticleField, usePauseOffscreen } from "./effects";
import { useChatWidget } from "./chat-widget";
import { flyToShortlist } from "./fly-to-shortlist";
import { shortlist } from "./shortlist";
import { useCatalog } from "./use-catalog";
import { useReducedMotionSafe } from "./Reveal";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

const PROMPTS = [
  "Mình dùng MacBook Air M2, cần bàn phím cơ gõ êm + hub xuất màn 4K…",
  "Văn phòng 12 người cần combo phím chuột & webcam họp online, tính chiết khấu sỉ…",
  "Tư vấn góc làm việc ban đêm chống mỏi mắt, có trả góp 0%…",
  "Kiểm tra đơn hàng DH-0001 của số 0901000111 và hỗ trợ bảo hành…",
];

interface DeskPreset {
  id: string;
  shortTab: string;
  tab: string;
  code: string;
  title: string;
  subtitle: string;
  skus: string[];
  aiPrompt: string;
}

const DESK_PRESETS: DeskPreset[] = [
  {
    id: "mac-dev",
    shortTab: "Dev Mac",
    tab: "Góc Dev MacBook",
    code: "Bộ 1",
    title: "Gõ êm cả ngày · Một sợi USB-C ra màn 4K",
    subtitle: "Cấu hình gọn dây cho lập trình viên dùng macOS & Windows đa thiết bị.",
    skus: ["KB-001", "MS-001", "HUB-001"],
    aiPrompt:
      "Báo giá giúp mình bộ Góc Dev MacBook gồm 1 KB-001, 1 MS-001 và 1 HUB-001, kiểm tra trả góp 0% luôn nhé.",
  },
  {
    id: "deep-work",
    shortTab: "Deep Work",
    tab: "Deep Work & Đêm",
    code: "Bộ 2",
    title: "Chống ồn chủ động · Ánh sáng chuẩn CRI dịu mắt",
    subtitle: "Tập trung sâu trong không gian mở và làm việc tối không chói màn hình.",
    skus: ["HP-001", "LMP-001", "ST-001"],
    aiPrompt:
      "Báo giá giúp mình bộ Deep Work gồm 1 HP-001, 1 LMP-001 và 1 ST-001, tư vấn tương thích laptop 14 inch và trả góp 0%.",
  },
  {
    id: "b2b-team",
    shortTab: "Sỉ B2B",
    tab: "Đồng bộ B2B",
    code: "Bộ 3",
    title: "Chuẩn hóa thiết bị văn phòng · Chiết khấu sỉ từ 10 món",
    subtitle: "Combo bền bỉ cho doanh nghiệp onboarding nhân sự mới và phòng họp trực tuyến.",
    skus: ["KB-002", "MS-002", "CAM-001"],
    aiPrompt:
      "Công ty mình cần mua sỉ 10 bộ gồm KB-002, MS-002 và CAM-001 cho nhân sự mới, tính chiết khấu B2B giúp mình.",
  },
];

function Headline() {
  const reduce = useReducedMotionSafe();
  const lines: { words: string[]; accentFrom?: number }[] = [
    { words: ["Góc", "làm", "việc", "chuẩn", "gu,"] },
    { words: ["AI", "chọn", "đúng", "từng", "món."], accentFrom: 0 },
  ];
  let index = 0;

  return (
    <h1 className="font-display text-[2.35rem] leading-[1.06] font-extrabold tracking-[-0.032em] text-[var(--ink)] sm:text-6xl lg:text-[clamp(3.1rem,4.6vw,4.35rem)]">
      {lines.map((line, li) => (
        <span key={li} className="block">
          {line.words.map((word, wi) => {
            const i = index++;
            const delay = reduce ? 0 : 0.06 + i * 0.045;
            const isAccent = line.accentFrom !== undefined && wi < 3;
            return (
              <motion.span
                key={`${li}-${word}`}
                className={cn(
                  "mr-[0.22em] inline-block",
                  isAccent && "text-neon pb-[0.06em]"
                )}
                initial={{
                  opacity: 0,
                  y: reduce ? 0 : "0.28em",
                }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.44, delay, ease: EASE_OUT }}
              >
                {word}
              </motion.span>
            );
          })}
        </span>
      ))}
    </h1>
  );
}

function PromptCycler() {
  const reduce = useReducedMotionSafe();
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (reduce || paused) {
      return;
    }
    const id = setInterval(() => setI((n) => (n + 1) % PROMPTS.length), 4500);
    return () => clearInterval(id);
  }, [reduce, paused]);

  const prompt = PROMPTS[i];
  return (
    <Link
      href={chatHref(prompt.replace(/…$/, ""))}
      onPointerEnter={() => setPaused(true)}
      onPointerLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className="press edge-glow group mt-7 flex w-full max-w-xl items-center gap-3 rounded-2xl bg-[var(--surface)]/70 px-3.5 py-3 backdrop-blur-xl shadow-[0_18px_40px_-20px_rgb(124_92_255/0.55)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--plum)]"
    >
      <span className="flex size-8 shrink-0 items-center justify-center rounded-xl bg-[var(--plum-soft)] text-[var(--plum)]">
        <Sparkles className="size-4" aria-hidden="true" />
      </span>
      <span className="relative h-5 min-w-0 flex-1 overflow-hidden text-left text-[13.5px] text-[var(--ink-dim)]">
        <AnimatePresence mode="popLayout" initial={false}>
          <motion.span
            key={prompt}
            className="absolute inset-0 block truncate"
            initial={{ opacity: 0, y: reduce ? 0 : 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: reduce ? 0 : -12 }}
            transition={{ duration: 0.26, ease: EASE_OUT }}
          >
            {prompt}
          </motion.span>
        </AnimatePresence>
      </span>
      <span className="flex shrink-0 items-center gap-1 rounded-full bg-[var(--paper)] px-2.5 py-1 text-xs font-semibold text-[var(--ink)] transition-colors group-hover:bg-[var(--plum)] group-hover:text-white">
        Thử hỏi
        <ArrowRight
          className="size-3.5 transition-transform duration-200 ease-[var(--ease-out)] group-hover:translate-x-0.5"
          aria-hidden="true"
        />
      </span>
    </Link>
  );
}

function PresetTabLabel({ preset }: { preset: DeskPreset }) {
  return (
    <>
      <span className="block truncate sm:hidden">{preset.shortTab}</span>
      <span className="hidden truncate sm:block">{preset.tab}</span>
    </>
  );
}

/**
 * Kỹ thuật nhân đôi dải tab + cắt clip-path chuẩn Emil Kowalski:
 * chạy hoàn toàn trên compositor, không lệch layout khi đổi tab nhanh.
 */
function ClipPathPresetTabs({
  activeIdx,
  onSelect,
}: {
  activeIdx: number;
  onSelect: (nextIdx: number) => void;
}) {
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const count = DESK_PRESETS.length;
  const leftPct = (activeIdx / count) * 100;
  const rightPct = 100 - ((activeIdx + 1) / count) * 100;

  function handleKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    let next = activeIdx;
    if (e.key === "ArrowRight") {
      next = (activeIdx + 1) % count;
    } else if (e.key === "ArrowLeft") {
      next = (activeIdx - 1 + count) % count;
    } else if (e.key === "Home") {
      next = 0;
    } else if (e.key === "End") {
      next = count - 1;
    } else {
      return;
    }
    e.preventDefault();
    onSelect(next);
    tabRefs.current[next]?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label="Chọn cấu hình góc làm việc mẫu"
      onKeyDown={handleKeyDown}
      className="relative grid grid-cols-3 rounded-full border border-[var(--line)] bg-[var(--paper)] p-1"
    >
      {DESK_PRESETS.map((preset, idx) => (
        <button
          key={preset.id}
          ref={(el) => {
            tabRefs.current[idx] = el;
          }}
          id={`preset-tab-${preset.id}`}
          type="button"
          role="tab"
          tabIndex={idx === activeIdx ? 0 : -1}
          aria-selected={idx === activeIdx}
          aria-controls={`preset-panel-${preset.id}`}
          onClick={() => onSelect(idx)}
          className="tap-target relative z-10 min-w-0 rounded-full px-2 py-2 text-center text-xs font-semibold text-[var(--ink-dim)] transition-colors hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:px-2.5 sm:text-[13px]"
        >
          <PresetTabLabel preset={preset} />
        </button>
      ))}

      {/* Lớp phủ nhân đôi được cắt bằng clip-path mượt trên GPU */}
      <div
        aria-hidden="true"
        style={{
          clipPath: `inset(0 ${rightPct.toFixed(3)}% 0 ${leftPct.toFixed(3)}% round 9999px)`,
          transition: "clip-path 240ms var(--ease-out)",
        }}
        className="pointer-events-none absolute inset-1 z-20 grid grid-cols-3 bg-[var(--carbon)] text-white shadow-xs"
      >
        {DESK_PRESETS.map((preset) => (
          <span
            key={preset.id}
            className="min-w-0 px-2 py-2 text-center text-xs font-semibold sm:px-2.5 sm:text-[13px]"
          >
            <PresetTabLabel preset={preset} />
          </span>
        ))}
      </div>
    </div>
  );
}

const slideVariants = {
  enter: (dir: number) => ({
    opacity: 0,
    x: dir === 0 ? 0 : dir > 0 ? 18 : -18,
  }),
  center: {
    opacity: 1,
    x: 0,
    transition: { duration: 0.25, ease: EASE_OUT },
  },
  exit: (dir: number) => ({
    opacity: 0,
    x: dir === 0 ? 0 : dir > 0 ? -14 : 14,
    transition: { duration: 0.16, ease: EASE_OUT },
  }),
};

function DeskSetupWorkbench() {
  const reduce = useReducedMotionSafe();
  const catalog = useCatalog();
  const [[activeIdx, direction], setSlide] = useState<[number, number]>([0, 0]);
  const [addedBatch, setAddedBatch] = useState(false);
  const batchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const bySku = useMemo(() => {
    const map = new Map<string, CatalogProduct>();
    for (const item of catalog.items) {
      map.set(item.sku, item);
    }
    return map;
  }, [catalog.items]);

  useEffect(() => {
    return () => {
      if (batchTimerRef.current) {
        clearTimeout(batchTimerRef.current);
      }
    };
  }, []);

  function selectPreset(nextIdx: number) {
    if (nextIdx === activeIdx) {
      return;
    }
    setAddedBatch(false);
    setSlide([nextIdx, nextIdx > activeIdx ? 1 : -1]);
  }

  const preset = DESK_PRESETS[activeIdx];
  const resolvedItems = preset.skus.map((sku) => ({
    sku,
    product: bySku.get(sku) ?? null,
  }));
  const leadProduct = resolvedItems[0]?.product ?? null;
  const leadImage = leadProduct ? productImage(leadProduct) : `/products/${preset.skus[0]}.webp`;
  const availableProducts = resolvedItems
    .map((r) => r.product)
    .filter((p): p is CatalogProduct => Boolean(p && p.stock > 0));

  function handleAddWholeSetup() {
    if (availableProducts.length === 0) {
      return;
    }
    for (const p of availableProducts) {
      shortlist.add(p);
    }
    setAddedBatch(true);
    if (batchTimerRef.current) {
      clearTimeout(batchTimerRef.current);
    }
    batchTimerRef.current = setTimeout(() => setAddedBatch(false), 1600);
    shortlist.setOpen(true);
  }

  return (
    <div className="beam-border relative mx-auto w-full max-w-xl rounded-[1.75rem] border border-[var(--line-strong)] bg-[var(--surface)]/85 p-3.5 shadow-[0_40px_90px_-30px_rgb(124_92_255/0.6)] backdrop-blur-2xl sm:p-5">
      <ClipPathPresetTabs activeIdx={activeIdx} onSelect={selectPreset} />

      <div
        id={`preset-panel-${preset.id}`}
        role="tabpanel"
        aria-labelledby={`preset-tab-${preset.id}`}
        className="mt-4 overflow-hidden"
      >
        <AnimatePresence mode="popLayout" initial={false} custom={reduce ? 0 : direction}>
          <motion.div
            key={preset.id}
            custom={reduce ? 0 : direction}
            variants={slideVariants}
            initial="enter"
            animate="center"
            exit="exit"
          >
            {/* Khung ảnh chủ đạo của bộ góc máy */}
            <div className="relative aspect-[16/9] overflow-hidden rounded-2xl border border-[var(--line)] bg-[var(--surface-warm)]">
              <Image
                src={leadImage}
                alt={preset.title}
                fill
                priority
                sizes="(min-width: 1024px) 44vw, 94vw"
                className="object-cover"
              />
              <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 via-black/55 to-transparent p-4 pt-8 text-white">
                <p className="text-xs font-medium text-white/80">
                  {preset.code} · {preset.skus.length} món đi cùng nhau
                </p>
                <p className="font-display mt-0.5 text-lg leading-snug font-bold sm:text-xl">
                  {preset.title}
                </p>
              </div>
            </div>

            <p className="mt-3 text-[13px] leading-relaxed text-[var(--ink-dim)]">
              {preset.subtitle}
            </p>

            {/* Danh sách linh kiện trong bộ — chỉ hiển thị đơn giá máy chủ của từng món */}
            <ul className="mt-3 divide-y divide-[var(--line)] rounded-2xl border border-[var(--line)] bg-[var(--surface-raised)]">
              {resolvedItems.map(({ sku, product }) => {
                const out = product ? product.stock <= 0 : false;
                const imgSrc = product ? productImage(product) : `/products/${sku}.webp`;
                return (
                  <li
                    key={sku}
                    className={cn(
                      "flex items-center gap-2.5 px-3 py-2.5 sm:gap-3",
                      out && "opacity-55"
                    )}
                  >
                    <div className="size-11 shrink-0 overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface-warm)] sm:size-12">
                      <Image
                        src={imgSrc}
                        alt={product?.name ?? sku}
                        width={96}
                        height={72}
                        className="size-full object-cover"
                      />
                    </div>

                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span
                          translate="no"
                          className="font-mono text-xs font-semibold text-[var(--plum)]"
                        >
                          {sku}
                        </span>
                        {product ? (
                          <span className="text-xs text-[var(--ink-faint)]">
                            · {out ? "Tạm hết" : `Còn ${product.stock}`}
                          </span>
                        ) : null}
                      </div>
                      {product ? (
                        <Link
                          href={`/san-pham/${encodeURIComponent(sku)}`}
                          className="line-clamp-2 rounded text-[13.5px] leading-snug sm:block sm:truncate font-semibold text-[var(--ink)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                        >
                          {product.name}
                        </Link>
                      ) : null}
                      {product ? (
                        // Mobile: giá xuống dưới tên để tên không bị bóp còn 2 dòng cắt
                        <p className="mt-0.5 font-display text-[13px] font-bold tabular-nums text-[var(--ink)] sm:hidden">
                          {formatVnd(product.price)}
                        </p>
                      ) : (
                        <div className="mt-1 h-4 w-36 rounded-full bg-[var(--surface-warm)]" />
                      )}
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      {product ? (
                        <span className="hidden font-display text-sm font-bold tabular-nums text-[var(--ink)] sm:inline">
                          {formatVnd(product.price)}
                        </span>
                      ) : (
                        <span className="hidden h-4 w-20 rounded-full bg-[var(--surface-warm)] sm:block" />
                      )}
                      <button
                        type="button"
                        disabled={!product || out}
                        onClick={(e) => {
                          if (product) {
                            shortlist.add(product);
                            flyToShortlist(e.currentTarget, productImage(product));
                          }
                        }}
                        aria-label={`Thêm ${product?.name ?? sku} vào danh sách báo giá`}
                        className="press tap-target flex size-8 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--plum)] hover:bg-[var(--plum)] hover:text-white disabled:cursor-not-allowed disabled:opacity-35 focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                      >
                        <Plus className="size-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>

            <div className="mt-3.5 flex flex-col gap-2 sm:flex-row">
              <Link
                href={chatHref(preset.aiPrompt)}
                className="press inline-flex h-11 items-center sm:flex-1 justify-center gap-2 rounded-full bg-[var(--plum)] px-4 text-[13.5px] font-semibold text-white shadow-[0_10px_24px_-10px_rgb(165_0_100/0.6)] hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
              >
                <Bot className="size-4" aria-hidden="true" />
                Nhờ AI báo giá cả bộ
              </Link>
              <button
                type="button"
                disabled={availableProducts.length === 0}
                onClick={handleAddWholeSetup}
                className="press inline-flex h-11 items-center justify-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-4 text-[13.5px] font-semibold text-[var(--ink)] hover:bg-[var(--surface-warm)] disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
              >
                {addedBatch ? (
                  <>
                    <Check className="size-4 text-[var(--success)]" aria-hidden="true" />
                    Đã gom vào danh sách
                  </>
                ) : (
                  <>
                    <Plus className="size-4" aria-hidden="true" />
                    Gom cả bộ
                  </>
                )}
              </button>
            </div>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}


/**
 * Ảnh sản phẩm lơ lửng quanh bàn cấu hình (bố cục gốc); z = độ sâu (px) trong không gian 3D.
 * Rê chuột / focus vào ảnh thì ảnh phóng to và trồi lên; bấm để mở trang sản phẩm.
 * Hai ảnh bên phải kéo vào trong một chút để không bị mép màn hình 1280–1440px cắt mất.
 */
// Ảnh nổi chỉ chồm lên mép ảnh minh hoạ của bàn cấu hình (y ~11–52%), không che tab,
// danh sách món hay nút "+" — và không lấn sang cột chữ bên trái.
const FLOATERS = [
  { sku: "HP-002", x: "-10%", y: "15%", w: 22, z: 120, d: 0 },
  { sku: "MS-001", x: "87%", y: "12%", w: 21, z: 160, d: 1.4 },
  { sku: "LMP-001", x: "-9%", y: "31%", w: 20, z: 60, d: 2.2 },
  { sku: "CAM-001", x: "89%", y: "38%", w: 17, z: 100, d: 0.8 },
] as const;

function HeroFloater({
  floater,
  product,
  hidden,
}: {
  floater: (typeof FLOATERS)[number];
  product: CatalogProduct | null;
  /** Ẩn khi khung chat nổi đang mở: lớp 3D của ảnh có thể bị Chrome vẽ đè lên khung chat. */
  hidden: boolean;
}) {
  return (
    <Link
      href={`/san-pham/${encodeURIComponent(floater.sku)}`}
      aria-label={`Xem ${product?.name ?? floater.sku}`}
      aria-hidden={hidden || undefined}
      tabIndex={hidden ? -1 : undefined}
      className={cn(
        "group/float absolute hidden rounded-2xl outline-none transition-opacity duration-200 ease-[var(--ease-out)] hover:z-10 lg:block",
        hidden && "pointer-events-none opacity-0"
      )}
      style={{
        left: floater.x,
        top: floater.y,
        width: `${floater.w}%`,
        transform: `translateZ(${floater.z}px)`,
      }}
    >
      <div className="float-y" style={{ animationDelay: `${-floater.d}s` }}>
        <div className="transition-[transform,filter] duration-300 ease-[var(--ease-out)] group-hover/float:brightness-110 group-focus-visible/float:brightness-110 motion-safe:group-hover/float:-translate-y-3 motion-safe:group-hover/float:scale-[1.15] motion-safe:group-focus-visible/float:-translate-y-3 motion-safe:group-focus-visible/float:scale-[1.15]">
          <div className="edge-glow overflow-hidden rounded-2xl bg-white/5 p-1.5 shadow-[0_30px_60px_-20px_rgb(0_0_0/0.9)] outline-offset-2 outline-[var(--plum)] backdrop-blur-md transition-shadow duration-300 ease-[var(--ease-out)] group-hover/float:shadow-[0_48px_80px_-20px_rgb(0_0_0/0.95),0_0_40px_-6px_rgb(255_45_149/0.6)] group-focus-visible/float:outline-2">
            <Image
              src={product ? productImage(product) : `/products/${floater.sku}.webp`}
              alt=""
              width={360}
              height={270}
              sizes="12vw"
              className="aspect-[4/3] w-full rounded-xl object-cover"
            />
          </div>
        </div>
      </div>
    </Link>
  );
}

function HeroStage({
  rx,
  ry,
  children,
}: {
  rx: MotionValue<number>;
  ry: MotionValue<number>;
  children: ReactNode;
}) {
  const { items } = useCatalog();
  const bySku = useMemo(() => new Map(items.map((p) => [p.sku, p])), [items]);
  const { open: chatOpen } = useChatWidget();
  return (
    <div className="relative [perspective:1400px]">
      {/* Quỹ đạo phát sáng phía sau */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-[-12%] hidden lg:block">
        <div className="absolute inset-[8%] rounded-full bg-[radial-gradient(circle,rgb(255_45_149/0.28),rgb(124_92_255/0.16)_45%,transparent_70%)] blur-2xl" />
        <div className="orbit-spin absolute inset-0 rounded-full border border-[rgb(var(--tint)/0.07)]" />
        <div className="orbit-spin-rev absolute inset-[12%] rounded-full border border-dashed border-[rgb(var(--tint)/0.08)]" />
        <div className="orbit-spin absolute inset-0 rounded-full">
          <span className="absolute top-0 left-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-[#22d3ee] shadow-[0_0_18px_4px_#22d3ee]" />
        </div>
        <div className="orbit-spin-rev absolute inset-[12%] rounded-full">
          <span className="absolute bottom-0 left-1/2 size-2 -translate-x-1/2 translate-y-1/2 rounded-full bg-[#ff2d95] shadow-[0_0_16px_4px_#ff2d95]" />
        </div>
      </div>

      <motion.div style={{ rotateX: rx, rotateY: ry, transformStyle: "preserve-3d" }} className="relative">
        <div style={{ transform: "translateZ(40px)" }}>{children}</div>
        {/* Đặt sau thẻ trong DOM để thứ tự Tab đi qua bàn cấu hình trước */}
        {FLOATERS.map((f) => (
          <HeroFloater key={f.sku} floater={f} product={bySku.get(f.sku) ?? null} hidden={chatOpen} />
        ))}
      </motion.div>
    </div>
  );
}

export function Hero() {
  const heroRef = useRef<HTMLElement>(null);
  const rectRef = useRef<DOMRect | null>(null);
  usePauseOffscreen(heroRef);
  const reduce = useReducedMotionSafe();
  const totalCount = useCatalog().items.length || 50;
  const mx = useMotionValue(0.5);
  const my = useMotionValue(0.35);
  const spring = { stiffness: 60, damping: 18, mass: 0.8 };
  const rx = useSpring(useTransform(my, [0, 1], [7, -7]), spring);
  const ry = useSpring(useTransform(mx, [0, 1], [-10, 10]), spring);
  const sx = useTransform(mx, (v) => `${v * 100}%`);
  const sy = useTransform(my, (v) => `${v * 100}%`);
  const spotlight = useMotionTemplate`radial-gradient(640px circle at ${sx} ${sy}, rgb(255 45 149 / 0.13), transparent 60%)`;

  useEffect(() => {
    const invalidate = () => {
      rectRef.current = null;
    };
    window.addEventListener("scroll", invalidate, { passive: true });
    window.addEventListener("resize", invalidate, { passive: true });
    return () => {
      window.removeEventListener("scroll", invalidate);
      window.removeEventListener("resize", invalidate);
    };
  }, []);

  function handlePointerEnter(e: PointerEvent<HTMLElement>) {
    if (!reduce && e.pointerType === "mouse") {
      rectRef.current = e.currentTarget.getBoundingClientRect();
    }
  }

  function handlePointerMove(e: PointerEvent<HTMLElement>) {
    if (reduce || e.pointerType !== "mouse") {
      return;
    }
    const rect = rectRef.current ?? (rectRef.current = e.currentTarget.getBoundingClientRect());
    if (rect.width > 0 && rect.height > 0) {
      mx.set((e.clientX - rect.left) / rect.width);
      my.set((e.clientY - rect.top) / rect.height);
    }
  }

  return (
    <section
      ref={heroRef}
      onPointerEnter={handlePointerEnter}
      onPointerMove={handlePointerMove}
      className="relative isolate overflow-clip pt-28 pb-20 sm:pt-36 sm:pb-28"
    >
      <AuroraBackdrop dense />
      <ParticleField density={0.9} />
      <motion.div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10" style={{ background: spotlight }} />

      <div className="mx-auto grid max-w-7xl grid-cols-[minmax(0,1fr)] items-center gap-10 px-4 sm:px-8 lg:grid-cols-[minmax(0,1.08fr)_minmax(0,1fr)] lg:gap-10">
        <div className="min-w-0">
          <motion.div
            initial={{ opacity: 0, y: reduce ? 0 : 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, ease: EASE_OUT }}
            className="mb-6"
          >
            <Link
              href="/san-pham/KB-001"
              className="group inline-flex max-w-full items-center gap-2.5 rounded-full text-[13px] font-medium text-[var(--ink-dim)] transition-colors hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--plum)]"
            >
              <span aria-hidden="true" className="relative flex size-2 shrink-0">
                <span className="pulse-ring absolute inset-0 rounded-full bg-[var(--plum)]" />
                <span className="relative size-2 rounded-full bg-[var(--plum)]" />
              </span>
              <span className="truncate">
                Đang được hỏi nhiều: <span className="font-semibold text-[var(--ink)]">KeyFlow K2 Pro</span>
                <span className="hidden sm:inline"> bản Mac/Win</span>
              </span>
              <ArrowRight
                className="size-3.5 shrink-0 transition-transform duration-200 ease-[var(--ease-out)] group-hover:translate-x-0.5"
                aria-hidden="true"
              />
            </Link>
          </motion.div>

          <Headline />

          <motion.p
            initial={{ opacity: 0, y: reduce ? 0 : 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.48, delay: reduce ? 0 : 0.34, ease: EASE_OUT }}
            className="mt-5 max-w-xl text-base leading-relaxed text-pretty text-[var(--ink-dim)] sm:text-[17px]"
          >
            {totalCount} thiết bị bàn phím cơ, chuột công thái học, hub USB-C, đèn treo màn hình và giải pháp
            văn phòng — đi kèm Trợ lý AI hiểu cấu hình máy bạn, tính chiết khấu sỉ B2B và trả góp 0% ngay trong khung chat.
          </motion.p>

          <motion.div
            initial={{ opacity: 0, y: reduce ? 0 : 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.48, delay: reduce ? 0 : 0.44, ease: EASE_OUT }}
          >
            <div className="mt-7 flex flex-wrap items-center gap-3">
              <Link
                href="/san-pham"
                className="press group inline-flex h-12 items-center gap-2 rounded-full bg-gradient-to-r from-[#ff2d95] via-[#c026d3] to-[#7c5cff] px-6 text-sm font-semibold text-white shadow-[0_14px_40px_-12px_rgb(255_45_149/0.75)] hover:shadow-[0_18px_50px_-10px_rgb(255_45_149/0.95)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--plum)]"
              >
                Khám phá {totalCount} sản phẩm
                <ArrowRight
                  className="size-4 transition-transform duration-200 ease-[var(--ease-out)] group-hover:translate-x-1"
                  aria-hidden="true"
                />
              </Link>
              <Link
                href="/chat"
                className="press inline-flex h-12 items-center gap-2 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-6 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)]/50 hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--plum)]"
              >
                <Bot className="size-4 text-[var(--plum)]" aria-hidden="true" />
                Hỏi trợ lý ngay
              </Link>
            </div>

            <PromptCycler />

            <ul className="mt-7 flex flex-wrap gap-x-6 gap-y-2 text-[13px] font-medium text-[var(--ink-dim)]">
              <li className="flex items-center gap-1.5">
                <BadgePercent className="size-4 text-[var(--plum)]" aria-hidden="true" />
                Trả góp 0% đơn từ 1,5 triệu (3 hoặc 6 tháng)
              </li>
              <li className="flex items-center gap-1.5">
                <Building2 className="size-4 text-[var(--ink)]" aria-hidden="true" />
                Chiết khấu sỉ B2B từ 10 sản phẩm
              </li>
              <li className="flex items-center gap-1.5">
                <ShieldCheck className="size-4 text-[var(--success)]" aria-hidden="true" />
                Bảo hành chính hãng tới 24 tháng
              </li>
            </ul>
          </motion.div>
        </div>

        <motion.div
          className="min-w-0"
          initial={{ opacity: 0, y: reduce ? 0 : 18 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.52, delay: reduce ? 0 : 0.18, ease: EASE_OUT }}
        >
          <HeroStage rx={rx} ry={ry}>
            <DeskSetupWorkbench />
          </HeroStage>
        </motion.div>
      </div>
    </section>
  );
}
