"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Drawer } from "@base-ui/react/drawer";
import { ArrowUpRight, Bot, ListChecks, Menu, X } from "lucide-react";
import { motion, useAnimate, useMotionValueEvent, useReducedMotion, useScroll, useSpring } from "motion/react";

import { CATEGORIES } from "@/lib/catalog";
import { cn } from "@/lib/utils";

import { shortlist, useShortlist } from "./shortlist";
import { ThemeToggle } from "./ThemeToggle";

const NAV = [
  { href: "/", label: "Trang chủ" },
  { href: "/san-pham", label: "Sản phẩm" },
];

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex min-w-0 items-center gap-2">
      <span
        aria-hidden="true"
        className="relative flex size-8 shrink-0 items-center justify-center rounded-xl bg-[var(--carbon)] text-white shadow-[0_2px_8px_rgb(0_0_0/0.6)] sm:size-9"
      >
        <span className="font-display text-[16px] leading-none font-extrabold tracking-tight sm:text-[17px]">
          T
        </span>
        <span className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-[var(--plum-bright)]" />
      </span>
      <span
        translate="no"
        className={cn(
          "font-display text-base font-bold tracking-[-0.02em] text-[var(--ink)] sm:text-lg",
          compact && "hidden sm:inline"
        )}
      >
        Tech<span className="text-[var(--plum)]">Desk</span>
      </span>
    </span>
  );
}

function ActiveNav() {
  return <NavLinks pathname={usePathname()} />;
}

function NavLinks({ pathname }: { pathname: string }) {
  return (
    <nav
      aria-label="Điều hướng chính"
      className="hidden items-center gap-1 rounded-full border border-[var(--line)] bg-[rgb(var(--tint)/0.05)] p-1 md:flex"
    >
      {NAV.map((item) => {
        const active =
          item.href === "/"
            ? pathname === "/"
            : !item.href.startsWith("/#") && pathname.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "press rounded-full px-4 py-1.5 text-[13.5px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]",
              active
                ? "bg-[var(--carbon)] font-semibold text-white shadow-xs"
                : "text-[var(--ink-dim)] hover:text-[var(--ink)]"
            )}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

/** Chỉ chạy hiệu ứng nảy trực tiếp qua useAnimate khi số lượng tăng (không gọi setState trong effect). */
export function ShortlistCountBadge({ count }: { count: number }) {
  const [scope, animateBadge] = useAnimate();
  const reduce = useReducedMotion();
  const prevRef = useRef<number | null>(null);
  const readyRef = useRef(false);

  useEffect(() => {
    const raf = window.requestAnimationFrame(() => {
      readyRef.current = true;
    });
    return () => window.cancelAnimationFrame(raf);
  }, []);

  useEffect(() => {
    if (
      readyRef.current &&
      prevRef.current !== null &&
      count > prevRef.current &&
      !reduce &&
      scope.current
    ) {
      void animateBadge(
        scope.current,
        { scale: [0.88, 1.1, 1] },
        { duration: 0.24, ease: [0.23, 1, 0.32, 1] }
      );
    }
    prevRef.current = count;
  }, [count, reduce, animateBadge, scope]);

  if (count <= 0) {
    return null;
  }

  return (
    <span
      ref={scope}
      className="absolute -top-1 -right-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-[var(--plum)] px-1 text-[10.5px] font-bold tabular-nums text-white shadow-xs"
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}

export function SiteHeader() {
  const { items } = useShortlist();
  const count = items.reduce((n, it) => n + it.qty, 0);
  const [scrolled, setScrolled] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { scrollY, scrollYProgress } = useScroll();
  const progress = useSpring(scrollYProgress, { stiffness: 160, damping: 32, mass: 0.4 });

  useMotionValueEvent(scrollY, "change", (y) => {
    const next = y > 16;
    if (next !== scrolled) {
      setScrolled(next);
    }
  });

  return (
    <header className="fixed inset-x-0 top-0 z-40 px-2.5 pt-2.5 sm:px-6 sm:pt-3">
      <motion.div
        aria-hidden="true"
        style={{ scaleX: progress }}
        className="fixed inset-x-0 top-0 h-[2px] origin-left bg-gradient-to-r from-[#ff2d95] via-[#a855f7] to-[#22d3ee] shadow-[0_0_12px_rgb(255_45_149/0.8)]"
      />
      <div
        className={cn(
          "mx-auto flex h-14 max-w-7xl items-center justify-between gap-2 rounded-2xl border px-2.5 transition-[background-color,border-color,box-shadow] duration-200 ease-[var(--ease-out)] sm:px-4",
          scrolled
            ? "border-[var(--line)] bg-[var(--paper)]/92 shadow-[0_12px_32px_-20px_rgb(20_10_40/0.45)] backdrop-blur-xl"
            : "border-transparent bg-[var(--paper)]/65 backdrop-blur-md"
        )}
      >
        <Link
          href="/"
          aria-label="TechDesk — Trang chủ"
          className="min-w-0 shrink rounded-xl focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--plum)]"
        >
          <Logo />
        </Link>

        {/* Next.js 16 Cache Components yêu cầu bọc usePathname() trong Suspense ở shared layout */}
        <Suspense fallback={<NavLinks pathname="" />}>
          <ActiveNav />
        </Suspense>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          <ThemeToggle className="hidden sm:flex" />
          <button
            type="button"
            onClick={() => shortlist.setOpen(true)}
            data-shortlist-target=""
            aria-label={`Mở danh sách báo giá (${count} sản phẩm)`}
            className="press tap-target flex size-9 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:size-10"
          >
            <ListChecks className="size-[17px] sm:size-[18px]" aria-hidden="true" />
            <ShortlistCountBadge count={count} />
          </button>

          <Link
            href="/chat"
            className="press tap-target inline-flex h-9 items-center gap-1.5 rounded-full bg-[var(--plum)] px-3 text-[13px] font-semibold text-white shadow-[0_8px_20px_-10px_rgb(165_0_100/0.65)] hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:h-10 sm:px-4 sm:text-[13.5px]"
          >
            <Bot className="size-4 shrink-0" aria-hidden="true" />
            <span>Hỏi AI</span>
          </Link>

          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            aria-label="Mở menu điều hướng"
            className="press tap-target flex size-9 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] md:hidden focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:size-10"
          >
            <Menu className="size-[17px]" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Menu di động chuẩn Base UI Drawer */}
      <Drawer.Root swipeDirection="right" open={mobileOpen} onOpenChange={setMobileOpen}>
        <Drawer.Portal>
          <Drawer.Backdrop className="fixed inset-0 z-50 min-h-dvh bg-black/40 opacity-[calc(1-var(--drawer-swipe-progress))] backdrop-blur-[2px] transition-opacity duration-[320ms] ease-[var(--ease-drawer)] data-ending-style:opacity-0 data-starting-style:opacity-0 data-swiping:duration-0" />
          <Drawer.Viewport className="fixed inset-0 z-50 flex items-stretch justify-end">
            <Drawer.Popup className="store flex h-full w-[21rem] max-w-[92vw] flex-col overflow-y-auto border-l border-[var(--line)] bg-[var(--paper)] p-5 text-[var(--ink)] outline-none [transform:translateX(var(--drawer-swipe-movement-x))] transition-transform duration-[320ms] ease-[var(--ease-drawer)] overscroll-contain data-ending-style:[transform:translateX(100%)] data-starting-style:[transform:translateX(100%)]">
              <div className="flex items-center justify-between border-b border-[var(--line)] pb-4">
                <Drawer.Title className="sr-only">Menu điều hướng TechDesk</Drawer.Title>
                <Logo />
                <Drawer.Close
                  aria-label="Đóng menu"
                  className="press flex size-9 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink-dim)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                >
                  <X className="size-4" aria-hidden="true" />
                </Drawer.Close>
              </div>

              <nav aria-label="Menu di động" className="mt-5 flex flex-col gap-1">
                {NAV.map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileOpen(false)}
                    className="flex items-center justify-between rounded-xl px-3.5 py-3 text-[15px] font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--surface-warm)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                  >
                    {item.label}
                    <ArrowUpRight className="size-4 text-[var(--ink-faint)]" aria-hidden="true" />
                  </Link>
                ))}
              </nav>

              <div className="mt-6 border-t border-[var(--line)] pt-5">
                <p className="px-3.5 text-[13px] font-semibold text-[var(--ink)]">
                  Danh mục thiết bị
                </p>
                <div className="mt-2.5 grid grid-cols-1 gap-1">
                  {CATEGORIES.map((cat) => {
                    const Icon = cat.icon;
                    return (
                      <Link
                        key={cat.name}
                        href={`/san-pham?danh-muc=${encodeURIComponent(cat.name)}`}
                        onClick={() => setMobileOpen(false)}
                        className="flex items-center gap-2.5 rounded-xl px-3.5 py-2 text-sm text-[var(--ink-dim)] transition-colors hover:bg-[var(--surface-warm)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                      >
                        <Icon className="size-4 shrink-0 text-[var(--plum)]" aria-hidden="true" />
                        <span>{cat.name}</span>
                      </Link>
                    );
                  })}
                </div>
              </div>

              <div className="mt-6 flex items-center justify-between rounded-xl border border-[var(--line)] px-3.5 py-2.5">
                <span className="text-sm font-medium text-[var(--ink-dim)]">Giao diện sáng / tối</span>
                <ThemeToggle />
              </div>

              <div className="mt-auto pt-6">
                <Link
                  href="/chat"
                  onClick={() => setMobileOpen(false)}
                  className="press flex h-11 w-full items-center justify-center gap-2 rounded-full bg-[var(--plum)] text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                >
                  <Bot className="size-4" aria-hidden="true" />
                  Mở trợ lý bán hàng AI
                </Link>
              </div>
            </Drawer.Popup>
          </Drawer.Viewport>
        </Drawer.Portal>
      </Drawer.Root>
    </header>
  );
}
