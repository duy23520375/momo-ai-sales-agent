"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Fragment, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import Image from "next/image";
import {
  ArrowRight,
  BadgePercent,
  Bot,
  Building2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Search,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";

import { CATEGORIES, chatHref } from "@/lib/catalog";
import type { CatalogProduct } from "@/lib/types";
import { cn } from "@/lib/utils";

import { CatalogError } from "./HomeSections";
import { ProductCard, ProductCardSkeleton } from "./ProductCard";
import { AuroraBackdrop } from "./effects";
import { useCatalog } from "./use-catalog";

type SortKey = "noi-bat" | "gia-tang" | "gia-giam" | "ten";

const SORTS: { key: SortKey; label: string }[] = [
  { key: "noi-bat", label: "Sắp xếp: Nổi bật" },
  { key: "gia-tang", label: "Giá: Thấp → Cao" },
  { key: "gia-giam", label: "Giá: Cao → Thấp" },
  { key: "ten", label: "Tên: A → Z" },
];

/** Gợi ý hỏi nhanh: bấm là mở khung chat nổi với câu hỏi soạn sẵn. */
const ASK_IDEAS = [
  "Setup cho MacBook Air, ngân sách dưới 3 triệu",
  "Combo họp online cho văn phòng 10 người",
  "Góc làm việc ban đêm đỡ mỏi mắt",
];

const PROMISES = [
  { icon: BadgePercent, text: "Trả góp 0% đơn từ 1,5 triệu" },
  { icon: Building2, text: "Giá sỉ tự động từ 10 món" },
  { icon: ShieldCheck, text: "Bảo hành chính hãng tới 24 tháng" },
];

/** Dải danh mục có ảnh: lọc trực quan hơn hàng chữ, kèm số món đang bán. */
function CategoryRail({
  active,
  counts,
  total,
  onPick,
}: {
  active: string;
  counts: Record<string, number>;
  total: number;
  onPick: (name: string) => void;
}) {
  const tiles = [
    { name: "", label: "Tất cả", cover: "/products/HUB-001.webp", count: total },
    ...CATEGORIES.map((c) => ({
      name: c.name,
      label: c.short,
      cover: c.cover,
      count: counts[c.name] ?? 0,
    })),
  ];
  const railRef = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ start: true, end: true });

  // Cập nhật nút mũi tên theo vị trí cuộn (gọi trong callback sự kiện, không setState trong effect).
  useEffect(() => {
    const rail = railRef.current;
    if (!rail) {
      return;
    }
    const update = () => {
      const start = rail.scrollLeft <= 4;
      const end = rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 4;
      setEdges((prev) => (prev.start === start && prev.end === end ? prev : { start, end }));
    };
    const ro = new ResizeObserver(update);
    ro.observe(rail);
    rail.addEventListener("scroll", update, { passive: true });
    return () => {
      ro.disconnect();
      rail.removeEventListener("scroll", update);
    };
  }, []);

  function scrollByPage(direction: 1 | -1) {
    const rail = railRef.current;
    if (rail) {
      rail.scrollBy({ left: direction * rail.clientWidth * 0.8, behavior: "smooth" });
    }
  }

  const arrowClass =
    "press absolute top-1/2 z-10 hidden size-10 -translate-y-1/2 items-center justify-center rounded-full border border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink)] shadow-[0_8px_20px_-10px_rgb(0_0_0/0.5)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:flex";

  return (
    <div className="relative mt-8">
      {!edges.start ? (
        <>
          <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 left-0 z-[5] hidden w-16 bg-gradient-to-r from-[var(--paper)] to-transparent sm:block" />
          <button type="button" aria-label="Xem nhóm trước" onClick={() => scrollByPage(-1)} className={cn(arrowClass, "-left-2")}>
            <ChevronLeft className="size-5" aria-hidden="true" />
          </button>
        </>
      ) : null}
      {!edges.end ? (
        <>
          <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-0 z-[5] hidden w-16 bg-gradient-to-l from-[var(--paper)] to-transparent sm:block" />
          <button type="button" aria-label="Xem thêm nhóm" onClick={() => scrollByPage(1)} className={cn(arrowClass, "-right-2")}>
            <ChevronRight className="size-5" aria-hidden="true" />
          </button>
        </>
      ) : null}
      <div
        ref={railRef}
        role="group"
        aria-label="Chọn nhóm thiết bị"
        className="-mx-4 flex snap-x scroll-px-4 gap-3 overflow-x-auto scroll-smooth px-4 pt-1 pb-2 [scrollbar-width:none] sm:mx-0 sm:px-1 [&::-webkit-scrollbar]:hidden"
      >
        {tiles.map((t) => {
          const on = t.name === active;
          return (
            <button
              key={t.name || "all"}
              type="button"
              aria-pressed={on}
              onClick={() => onPick(t.name)}
              className={cn(
                "press theme-dark group/tile relative h-24 w-36 shrink-0 snap-start overflow-hidden rounded-2xl border text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:w-40",
                on ? "border-[var(--plum)] ring-2 ring-[var(--plum)]/40" : "border-[var(--line)]"
              )}
            >
              <Image
                src={t.cover}
                alt=""
                fill
                sizes="160px"
                loading="eager"
                className="object-cover opacity-60 transition-[transform,opacity] duration-500 ease-[var(--ease-out)] group-hover/tile:scale-[1.06] group-hover/tile:opacity-80"
              />
              <span className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent" />
              <span className="absolute inset-x-3 bottom-2.5">
                <span className="block truncate text-sm font-semibold text-white">{t.label}</span>
                <span className="block text-xs text-white/75 tabular-nums">{t.count} món</span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** Banner chèn giữa lưới: khách sỉ / văn phòng nhờ trợ lý báo giá theo số lượng. */
function BulkBanner() {
  return (
    <div className="theme-dark edge-glow relative isolate col-span-full overflow-hidden rounded-3xl bg-[var(--panel)] px-6 py-7 sm:px-9">
      <AuroraBackdrop />
      <div className="relative flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
        <div className="max-w-xl">
          <p className="text-[13px] font-semibold text-[var(--plum-bright)]">Mua cho văn phòng?</p>
          <p className="font-display mt-1.5 text-2xl leading-tight font-bold text-[var(--ink)] sm:text-[1.7rem]">
            Từ 10 món trở lên, giá sỉ được tính tự động.
          </p>
          <p className="mt-2 text-sm leading-relaxed text-[var(--ink-dim)]">
            Gửi danh sách (gõ hay chụp ảnh viết tay đều được), trợ lý báo giá theo số lượng và tạo mã
            VietQR cho kế toán.
          </p>
        </div>
        <Link
          href={chatHref("Công ty mình cần báo giá sỉ thiết bị văn phòng từ 10 bộ, tư vấn giúp mình")}
          className="press inline-flex h-12 shrink-0 items-center gap-2 self-start rounded-full bg-[var(--plum)] px-6 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:self-auto"
        >
          <Building2 className="size-4" aria-hidden="true" />
          Nhận báo giá sỉ
        </Link>
      </div>
    </div>
  );
}

function countByCategory(items: CatalogProduct[]): Record<string, number> {
  const map: Record<string, number> = {};
  for (const p of items) {
    map[p.category] = (map[p.category] ?? 0) + 1;
  }
  return map;
}

function normalize(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase();
}

export function CatalogView() {
  const reduce = useReducedMotion();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const catalog = useCatalog();

  const category = params.get("danh-muc") ?? "";
  const sort = (SORTS.find((s) => s.key === params.get("sap-xep"))?.key ?? "noi-bat") as SortKey;
  const inStockOnly = params.get("con-hang") === "1";
  const urlQ = params.get("q") ?? "";
  const [query, setQuery] = useState(() => urlQ);
  const [prevUrlQ, setPrevUrlQ] = useState(urlQ);
  const [lastPushedQ, setLastPushedQ] = useState(urlQ);
  const queryTimerRef = useRef<number | null>(null);
  const deferredQuery = useDeferredValue(query);

  if (urlQ !== prevUrlQ) {
    setPrevUrlQ(urlQ);
    if (urlQ !== lastPushedQ) {
      setLastPushedQ(urlQ);
      setQuery(urlQ);
    }
  }

  useEffect(() => {
    if (queryTimerRef.current !== null && urlQ === query.trim()) {
      window.clearTimeout(queryTimerRef.current);
      queryTimerRef.current = null;
    }
  }, [urlQ, query]);

  useEffect(() => {
    return () => {
      if (queryTimerRef.current !== null) {
        window.clearTimeout(queryTimerRef.current);
      }
    };
  }, []);

  function updateParams(patch: Record<string, string | null>) {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v) {
        next.set(k, v);
      } else {
        next.delete(k);
      }
    }
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  function handleQueryChange(nextVal: string) {
    setQuery(nextVal);
    if (queryTimerRef.current !== null) {
      window.clearTimeout(queryTimerRef.current);
    }
    queryTimerRef.current = window.setTimeout(() => {
      queryTimerRef.current = null;
      const trimmed = nextVal.trim();
      setLastPushedQ(trimmed);
      const next = new URLSearchParams(window.location.search);
      if (trimmed) {
        next.set("q", trimmed);
      } else {
        next.delete("q");
      }
      const qs = next.toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    }, 200);
  }

  function clearQueryTimer() {
    if (queryTimerRef.current !== null) {
      window.clearTimeout(queryTimerRef.current);
      queryTimerRef.current = null;
    }
  }

  const results = useMemo(() => {
    const q = normalize(deferredQuery.trim());
    const list = catalog.items.filter((p) => {
      if (category && p.category !== category) {
        return false;
      }
      if (inStockOnly && p.stock <= 0) {
        return false;
      }
      if (!q) {
        return true;
      }
      return normalize(`${p.sku} ${p.name} ${p.brand} ${p.category} ${p.description}`).includes(q);
    });
    const sorted = [...list];
    if (sort === "gia-tang") {
      sorted.sort((a, b) => a.price - b.price);
    } else if (sort === "gia-giam") {
      sorted.sort((a, b) => b.price - a.price);
    } else if (sort === "ten") {
      sorted.sort((a, b) => a.name.localeCompare(b.name, "vi"));
    } else {
      sorted.sort((a, b) => Number(b.stock > 0) - Number(a.stock > 0));
    }
    return sorted;
  }, [catalog.items, category, inStockOnly, deferredQuery, sort]);

  const pills = [{ name: "", short: "Tất cả" }, ...CATEGORIES];
  const counts = useMemo(() => countByCategory(catalog.items), [catalog.items]);
  const activeMeta = CATEGORIES.find((c) => c.name === category);

  return (
    <div className="relative isolate mx-auto max-w-7xl px-4 pt-26 pb-12 sm:px-8 sm:pt-32">
      <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[560px] w-screen -translate-x-1/2" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-8 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] lg:items-end">
        <div>
          <p className="flex items-center gap-3 text-[13px] font-medium text-[var(--ink-dim)]">
            <span
              aria-hidden="true"
              className="h-px w-10 bg-gradient-to-r from-[var(--neon-pink)] to-[var(--neon-violet)]"
            />
            Cửa hàng TechDesk
          </p>
          <motion.h1
            key={category || "all"}
            initial={{ opacity: 0, y: reduce ? 0 : 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.35, ease: [0.23, 1, 0.32, 1] }}
            className="font-display mt-3 text-3xl font-extrabold tracking-[-0.025em] text-[var(--ink)] sm:text-5xl"
          >
            {category || "Tất cả thiết bị"}
          </motion.h1>
          <p className="mt-3 max-w-xl text-[15px] leading-relaxed text-pretty text-[var(--ink-dim)]">
            {activeMeta
              ? `${activeMeta.tagline}. Giá và tồn kho cập nhật trực tiếp từ kho hàng.`
              : "Bàn phím, chuột, hub, đèn màn hình và phụ kiện cho góc làm việc — giá và tồn kho cập nhật trực tiếp từ kho hàng."}
          </p>
          <ul className="mt-5 flex flex-wrap gap-x-5 gap-y-2 text-[13px] font-medium text-[var(--ink-dim)]">
            {PROMISES.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-center gap-1.5">
                <Icon className="size-4 text-[var(--plum)]" aria-hidden="true" />
                {text}
              </li>
            ))}
          </ul>
        </div>

        {/* Thẻ gợi ý hỏi trợ lý: lấp khoảng trống bên phải, dẫn thẳng vào khung chat nổi */}
        <div className="edge-glow relative rounded-3xl bg-[var(--surface)]/80 p-5 backdrop-blur-xl">
          <p className="flex items-center gap-2 text-sm font-semibold text-[var(--ink)]">
            <Sparkles className="size-4 text-[var(--plum)]" aria-hidden="true" />
            Chưa biết chọn món nào?
          </p>
          <p className="mt-1 text-[13px] text-[var(--ink-dim)]">
            Hỏi trợ lý một câu, nhận gợi ý kèm giá ngay.
          </p>
          <div className="mt-3.5 flex flex-col gap-2">
            {ASK_IDEAS.map((idea) => (
              <Link
                key={idea}
                href={chatHref(idea)}
                className="press group flex items-center justify-between gap-3 rounded-xl border border-[var(--line)] bg-[var(--paper)]/70 px-3.5 py-2.5 text-[13.5px] text-[var(--ink)] hover:border-[var(--plum-border)] hover:bg-[var(--plum-soft)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
              >
                <span className="min-w-0 truncate">{idea}</span>
                <ArrowRight
                  className="size-4 shrink-0 text-[var(--ink-faint)] transition-transform duration-200 ease-[var(--ease-out)] group-hover:translate-x-0.5 group-hover:text-[var(--plum)]"
                  aria-hidden="true"
                />
              </Link>
            ))}
          </div>
        </div>
      </div>

      <CategoryRail
        active={category}
        counts={counts}
        total={catalog.items.length}
        onPick={(name) => updateParams({ "danh-muc": name || null })}
      />

      {/* Thanh tìm kiếm & lọc 2 tầng thoáng mắt, không cắt chữ danh mục */}
      <div className="sticky top-[70px] z-30 -mx-4 mt-6 border-y border-[var(--line)] bg-[var(--paper)]/92 px-4 py-3 backdrop-blur-xl sm:mx-0 sm:rounded-2xl sm:border sm:bg-[var(--surface)]/80 sm:px-4 sm:shadow-[0_10px_30px_-22px_rgb(0_0_0/0.6)]">
        <div className="flex flex-col gap-2.5">
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
            <label className="relative flex min-w-0 flex-1 items-center sm:max-w-md">
              <span className="sr-only">Tìm sản phẩm</span>
              <Search
                className="pointer-events-none absolute left-3.5 size-4 text-[var(--ink-faint)]"
                aria-hidden="true"
              />
              <input
                type="search"
                name="q"
                value={query}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => handleQueryChange(e.target.value)}
                placeholder="Tìm bàn phím, hub, KB-001…"
                className="h-10 w-full rounded-full border border-[var(--line-strong)] bg-[var(--paper)] pr-9 pl-10 text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus-visible:border-[var(--plum)] focus-visible:ring-2 focus-visible:ring-[var(--plum)]/20 focus-visible:outline-none"
              />
              {query ? (
                <button
                  type="button"
                  aria-label="Xóa từ khóa"
                  onClick={() => {
                    clearQueryTimer();
                    setLastPushedQ("");
                    setQuery("");
                    updateParams({ q: null });
                  }}
                  className="absolute right-2 flex size-6 items-center justify-center rounded-full text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                >
                  <X className="size-3.5" aria-hidden="true" />
                </button>
              ) : null}
            </label>

            <div className="flex shrink-0 items-center gap-2">
              <label className="flex h-9 cursor-pointer items-center gap-2 rounded-full border border-[var(--line)] bg-[var(--paper)] px-3.5 text-[13px] font-medium text-[var(--ink)] select-none">
                <input
                  type="checkbox"
                  checked={inStockOnly}
                  onChange={(e) => updateParams({ "con-hang": e.target.checked ? "1" : null })}
                  className="size-3.5 accent-[var(--plum)]"
                />
                Chỉ hiện sẵn kho
              </label>

              <div className="relative">
                <label className="sr-only" htmlFor="sort">
                  Sắp xếp
                </label>
                <select
                  id="sort"
                  value={sort}
                  onChange={(e) =>
                    updateParams({
                      "sap-xep": e.target.value === "noi-bat" ? null : e.target.value,
                    })
                  }
                  className="h-9 appearance-none rounded-full border border-[var(--line)] bg-[var(--paper)] pr-8 pl-3.5 text-[13px] font-medium text-[var(--ink)] focus-visible:ring-2 focus-visible:ring-[var(--plum)]/30 focus-visible:outline-none"
                >
                  {SORTS.map((s) => (
                    <option key={s.key} value={s.key}>
                      {s.label}
                    </option>
                  ))}
                </select>
                <ChevronDown
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-[var(--ink-faint)]"
                />
              </div>
            </div>
          </div>

          <div
            className="-mx-1 flex min-w-0 gap-1 overflow-x-auto px-1 pt-0.5 [scrollbar-width:none] sm:flex-wrap [&::-webkit-scrollbar]:hidden"
            role="group"
            aria-label="Lọc theo danh mục"
          >
            {pills.map((pill) => {
              const active = pill.name === category;
              return (
                <button
                  key={pill.name || "all"}
                  type="button"
                  aria-pressed={active}
                  onClick={() => updateParams({ "danh-muc": pill.name || null })}
                  className={cn(
                    "press shrink-0 rounded-full px-3.5 py-1.5 text-[13px] font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]",
                    active
                      ? "bg-[var(--carbon)] font-semibold text-white"
                      : "text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)]"
                  )}
                >
                  {pill.short}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      <p className="mt-6 text-sm text-[var(--ink-dim)]" aria-live="polite">
        {catalog.status === "ready" ? (
          <>
            Đang xem{" "}
            <span className="font-semibold text-[var(--ink)] tabular-nums">{results.length}</span>{" "}
            sản phẩm{category ? ` trong nhóm ${category}` : ""}
          </>
        ) : (
          "Đang tải danh mục…"
        )}
      </p>

      {/* Lưới sản phẩm hiển thị tức thì (không dùng popLayout làm trễ/ẩn 50 thẻ khi lọc) */}
      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {catalog.status === "loading"
          ? Array.from({ length: 8 }, (_, i) => <ProductCardSkeleton key={i} />)
          : null}
        {catalog.status === "ready"
          ? results.map((p, i) => (
              <Fragment key={p.sku}>
                <ProductCard product={p} priority={i < 4} />
                {i === 7 && results.length > 12 ? <BulkBanner /> : null}
              </Fragment>
            ))
          : null}
      </div>

      {catalog.status === "ready" && results.length === 0 ? (
        <div className="mt-6 flex flex-col items-center gap-3.5 rounded-3xl border border-[var(--line)] bg-[var(--surface)] p-12 text-center">
          <p className="font-display text-xl font-bold text-[var(--ink)]">
            Không khớp sản phẩm nào theo bộ lọc hiện tại
          </p>
          <p className="max-w-md text-sm text-[var(--ink-dim)]">
            Thử nới bộ lọc hoặc mô tả trực tiếp nhu cầu góc làm việc để Trợ lý AI tìm thiết bị thay thế tương đương.
          </p>
          <div className="mt-1 flex flex-wrap justify-center gap-2.5">
            <button
              type="button"
              onClick={() => {
                clearQueryTimer();
                setLastPushedQ("");
                setQuery("");
                updateParams({ q: null, "danh-muc": null, "con-hang": null });
              }}
              className="press rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-5 py-2.5 text-sm font-semibold text-[var(--ink)] hover:bg-[var(--surface-warm)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
            >
              Xóa bộ lọc
            </button>
            <Link
              href={chatHref(
                query.trim()
                  ? `Mình đang tìm: ${query.trim()}, tư vấn mẫu phù hợp còn hàng giúp mình.`
                  : "Tư vấn giúp mình setup góc làm việc"
              )}
              className="press inline-flex items-center gap-2 rounded-full bg-[var(--plum)] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
            >
              <Bot className="size-4" aria-hidden="true" /> Nhờ AI tìm giúp
            </Link>
          </div>
        </div>
      ) : null}

      {catalog.status === "error" ? (
        <CatalogError message={catalog.error} onRetry={catalog.retry} />
      ) : null}
    </div>
  );
}
