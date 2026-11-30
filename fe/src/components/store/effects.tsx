"use client";

import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import {
  motion,
  useScroll,
  useTransform,
  type MotionValue,
} from "motion/react";

import { cn } from "@/lib/utils";

/* ───────────── Tạm dừng CSS animation khi khuất khỏi khung nhìn / ẩn tab ───────────── */

export function usePauseOffscreen(targetRef: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = targetRef.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      return;
    }
    let inView = true;
    const sync = () => {
      if (!inView || document.hidden) {
        el.dataset.offscreen = "true";
      } else {
        delete el.dataset.offscreen;
      }
    };
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry) {
          inView = entry.isIntersecting;
          sync();
        }
      },
      { rootMargin: "120px 0px" }
    );
    io.observe(el);
    document.addEventListener("visibilitychange", sync);
    return () => {
      io.disconnect();
      document.removeEventListener("visibilitychange", sync);
      delete el.dataset.offscreen;
    };
  }, [targetRef]);
}

/* ───────────── Nền aurora + lưới (mesh-gradient / Aurora UI) ───────────── */

export function AuroraBackdrop({ className, dense = false }: { className?: string; dense?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  usePauseOffscreen(ref);
  return (
    <div
      ref={ref}
      aria-hidden="true"
      className={cn("pointer-events-none absolute inset-0 -z-10 overflow-hidden", className)}
    >
      <div className="studio-grid absolute inset-0" />
      <div
        className="aurora top-[-18%] left-[-12%] size-[44rem]"
        style={{ ["--aurora-color" as string]: "rgb(255 45 149 / 0.44)" }}
      />
      <div
        className="aurora top-[4%] right-[-16%] size-[40rem]"
        style={{ ["--aurora-color" as string]: "rgb(124 92 255 / 0.48)", animationDelay: "-7s" }}
      />
      {dense ? (
        <div
          className="aurora bottom-[-30%] left-[28%] size-[36rem]"
          style={{ ["--aurora-color" as string]: "rgb(34 211 238 / 0.28)", animationDelay: "-13s" }}
        />
      ) : null}
      <div className="absolute inset-x-0 bottom-0 h-48 bg-gradient-to-t from-[var(--paper)] to-transparent" />
    </div>
  );
}

/* ───────────── Đèn pin theo con trỏ cho nhóm thẻ (gradient-border-flashlight) ───────────── */

const FLASH_RADIUS = 260;

/**
 * Một nguồn sáng cho cả nhóm: lắng nghe pointer trên container, gộp vào 1 frame,
 * đọc toàn bộ rect trước rồi mới ghi style (không xen kẽ đọc/ghi layout).
 * Toạ độ ghi ra KHÔNG kẹp để viền thẻ kế bên cũng bắt sáng qua khe.
 */
export function useFlashlight(containerRef: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const root = containerRef.current;
    if (!root) {
      return;
    }
    const fine = window.matchMedia("(hover: hover) and (pointer: fine)");
    if (!fine.matches) {
      return;
    }
    let frame = 0;
    let rectsDirty = true;
    let cached: { layer: HTMLElement; rect: DOMRect }[] = [];
    let pointer: { x: number; y: number } | null = null;

    const refreshRects = () => {
      const cards = Array.from(root.querySelectorAll<HTMLElement>(".flash-card"));
      cached = cards.flatMap((card) => {
        const layer = card.querySelector<HTMLElement>(":scope > .flash-layer");
        return layer ? [{ layer, rect: card.getBoundingClientRect() }] : [];
      });
      rectsDirty = false;
    };

    const paint = () => {
      frame = 0;
      if (rectsDirty) {
        refreshRects();
      }
      for (const { layer, rect: r } of cached) {
        if (!pointer) {
          layer.style.setProperty("--flash-on", "0");
          continue;
        }
        const x = pointer.x - r.left;
        const y = pointer.y - r.top;
        const dx = Math.max(0, -x, x - r.width);
        const dy = Math.max(0, -y, y - r.height);
        const lit = Math.hypot(dx, dy) < FLASH_RADIUS;
        if (lit) {
          layer.style.setProperty("--fx", `${x}px`);
          layer.style.setProperty("--fy", `${y}px`);
          layer.style.setProperty("--flash-on", "1");
        } else {
          layer.style.setProperty("--flash-on", "0");
        }
      }
    };
    const schedule = () => {
      if (!frame) {
        frame = requestAnimationFrame(paint);
      }
    };
    const onEnter = () => {
      rectsDirty = true;
    };
    const onMove = (e: PointerEvent) => {
      if (e.pointerType !== "mouse") {
        return;
      }
      pointer = { x: e.clientX, y: e.clientY };
      schedule();
    };
    const onLeave = () => {
      pointer = null;
      schedule();
    };
    const onScrollOrResize = () => {
      rectsDirty = true;
      if (pointer) {
        schedule();
      }
    };

    const ro = new ResizeObserver(() => {
      rectsDirty = true;
    });
    ro.observe(root);

    root.addEventListener("pointerenter", onEnter);
    root.addEventListener("pointermove", onMove);
    root.addEventListener("pointerleave", onLeave);
    window.addEventListener("scroll", onScrollOrResize, { passive: true });
    window.addEventListener("blur", onLeave);
    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
      root.removeEventListener("pointerenter", onEnter);
      root.removeEventListener("pointermove", onMove);
      root.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("scroll", onScrollOrResize);
      window.removeEventListener("blur", onLeave);
    };
  }, [containerRef]);
}

/** Lớp trang trí đặt bên trong mỗi `.flash-card`. */
export function FlashLayer() {
  return <span aria-hidden="true" className="flash-layer" />;
}

/* ───────────── Hạt sáng trong section (ambient-section-particles) ───────────── */

const PARTICLE_COLORS = ["255,45,149", "124,92,255", "34,211,238", "255,255,255"];
// Đo thực tế: shadowBlur từng hạt mỗi khung làm FPS cuộn trang chủ tụt 53 → 16.
// Vẽ sẵn mỗi màu 1 "đốm sáng" (lõi + quầng) rồi chỉ drawImage, kèm trần khung hình.
const SPRITE_SIZE = 32;
const PARTICLE_FPS = 30;
let glowSprites: Map<string, HTMLCanvasElement> | null = null;

function getGlowSprites(): Map<string, HTMLCanvasElement> {
  if (glowSprites) {
    return glowSprites;
  }
  glowSprites = new Map();
  for (const color of PARTICLE_COLORS) {
    const sprite = document.createElement("canvas");
    sprite.width = SPRITE_SIZE;
    sprite.height = SPRITE_SIZE;
    const sctx = sprite.getContext("2d");
    if (sctx) {
      const half = SPRITE_SIZE / 2;
      const grad = sctx.createRadialGradient(half, half, 0, half, half, half);
      grad.addColorStop(0, `rgba(${color},1)`);
      grad.addColorStop(0.18, `rgba(${color},0.95)`);
      grad.addColorStop(0.4, `rgba(${color},0.35)`);
      grad.addColorStop(1, `rgba(${color},0)`);
      sctx.fillStyle = grad;
      sctx.fillRect(0, 0, SPRITE_SIZE, SPRITE_SIZE);
    }
    glowSprites.set(color, sprite);
  }
  return glowSprites;
}

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  r: number;
  a: number;
  phase: number;
  color: string;
}

/**
 * Canvas duy nhất cho cả section: mật độ theo diện tích (có trần), DPR ≤ 1.75,
 * chỉ chạy khi section nằm trong viewport & tab đang mở, đẩy nhẹ quanh con trỏ.
 * Reduced-motion: vẽ một khung tĩnh rồi dừng.
 */
export function ParticleField({ className, density = 1 }: { className?: string; density?: number }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const host = canvas?.parentElement;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !host || !ctx) {
      return;
    }
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Máy ít nhân (laptop yếu, điện thoại): giảm một nửa số hạt.
    const lowEnd = (navigator.hardwareConcurrency || 8) <= 4;
    const sprites = getGlowSprites();
    let width = 0;
    let height = 0;
    let hostLeft = 0;
    let hostTop = 0;
    let rectDirty = false;
    let particles: Particle[] = [];
    let raf = 0;
    let visible = false;
    let last = 0;
    let lastDraw = 0;
    // Đang cuộn: giữ nguyên khung hạt (không xóa/vẽ lại canvas lớn) để dành frame cho cuộn trang.
    let scrolling = false;
    let scrollTimer = 0;
    const pointer = { x: -9999, y: -9999 };

    const seed = () => {
      const cap = lowEnd ? 30 : 60;
      const count = Math.min(cap, Math.round(((width * height) / 22000) * density * (lowEnd ? 0.5 : 1)));
      particles = Array.from({ length: count }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 6,
        vy: -(4 + Math.random() * 10),
        r: 0.6 + Math.random() * 1.8,
        a: 0.15 + Math.random() * 0.55,
        phase: Math.random() * Math.PI * 2,
        color: PARTICLE_COLORS[Math.floor(Math.random() * PARTICLE_COLORS.length)],
      }));
    };

    const resize = () => {
      const rect = host.getBoundingClientRect();
      hostLeft = rect.left;
      hostTop = rect.top;
      rectDirty = false;
      // Hạt chỉ là đốm sáng mờ: độ phân giải ×1 là đủ nét, rẻ hơn ~3 lần so với ×1.75.
      const dpr = 1;
      width = Math.max(1, rect.width);
      height = Math.max(1, rect.height);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      seed();
      draw(0);
    };

    const draw = (dt: number) => {
      ctx.clearRect(0, 0, width, height);
      for (const p of particles) {
        if (dt > 0) {
          p.phase += dt * 1.2;
          const dx = p.x - pointer.x;
          const dy = p.y - pointer.y;
          const dist = Math.hypot(dx, dy);
          if (dist < 110 && dist > 0.01) {
            const force = (1 - dist / 110) * 60;
            p.x += (dx / dist) * force * dt;
            p.y += (dy / dist) * force * dt;
          }
          p.x += (p.vx + Math.sin(p.phase) * 8) * dt;
          p.y += p.vy * dt;
          if (p.y < -10) {
            p.y = height + 10;
            p.x = Math.random() * width;
          }
          if (p.x < -10) p.x = width + 10;
          if (p.x > width + 10) p.x = -10;
        }
        const twinkle = 0.65 + Math.sin(p.phase * 2) * 0.35;
        const sprite = sprites.get(p.color);
        if (sprite) {
          const size = p.r * 7;
          ctx.globalAlpha = p.a * twinkle;
          ctx.drawImage(sprite, p.x - size / 2, p.y - size / 2, size, size);
        }
      }
      ctx.globalAlpha = 1;
    };

    const loop = (t: number) => {
      raf = requestAnimationFrame(loop);
      if (scrolling || t - lastDraw < 1000 / PARTICLE_FPS - 1) {
        return;
      }
      lastDraw = t;
      const dt = last ? Math.min(0.08, (t - last) / 1000) : 0;
      last = t;
      draw(dt);
    };
    const start = () => {
      if (reduce || raf || !visible || document.hidden) {
        return;
      }
      last = 0;
      lastDraw = 0;
      raf = requestAnimationFrame(loop);
    };
    const stop = () => {
      cancelAnimationFrame(raf);
      raf = 0;
    };

    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) start();
      else stop();
    });
    const ro = new ResizeObserver(resize);
    const onVisibility = () => (document.hidden ? stop() : start());
    const onMove = (e: PointerEvent) => {
      if (rectDirty) {
        const r = host.getBoundingClientRect();
        hostLeft = r.left;
        hostTop = r.top;
        rectDirty = false;
      }
      pointer.x = e.clientX - hostLeft;
      pointer.y = e.clientY - hostTop;
    };
    const onLeave = () => {
      pointer.x = -9999;
      pointer.y = -9999;
    };
    const onScroll = () => {
      scrolling = true;
      rectDirty = true;
      window.clearTimeout(scrollTimer);
      scrollTimer = window.setTimeout(() => {
        scrolling = false;
        last = 0;
      }, 150);
    };

    resize();
    io.observe(host);
    ro.observe(host);
    document.addEventListener("visibilitychange", onVisibility);
    host.addEventListener("pointermove", onMove);
    host.addEventListener("pointerleave", onLeave);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      stop();
      window.clearTimeout(scrollTimer);
      window.removeEventListener("scroll", onScroll);
      io.disconnect();
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      host.removeEventListener("pointermove", onMove);
      host.removeEventListener("pointerleave", onLeave);
    };
  }, [density]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className={cn("pointer-events-none absolute inset-0 -z-10", className)}
    />
  );
}

/* ───────────── Chữ hiện dần theo cuộn (scroll-scrubbed-word-reveal) ───────────── */

function Word({
  children,
  progress,
  range,
}: {
  children: ReactNode;
  progress: MotionValue<number>;
  range: [number, number];
}) {
  const opacity = useTransform(progress, range, [0.18, 1]);
  const y = useTransform(progress, range, ["0.14em", "0em"]);
  return (
    <motion.span style={{ opacity, y }} className="scroll-word inline-block">
      {children}
    </motion.span>
  );
}

/**
 * Bản gốc nguyên vẹn cho trình đọc màn hình (sr-only); bản tách từ aria-hidden.
 * Tiến trình cuộn của chính đoạn văn là nguồn sự thật duy nhất; reduced-motion hiện đủ ngay.
 */
export function ScrollWordReveal({
  text,
  accent = [],
  className,
}: {
  text: string;
  accent?: string[];
  className?: string;
}) {
  const ref = useRef<HTMLParagraphElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start 0.85", "end 0.45"] });
  const words = text.split(" ");
  const accentSet = new Set(accent);

  return (
    <p ref={ref} className={className}>
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {words.map((w, i) => {
          const start = i / words.length;
          const end = Math.min(1, start + 1.6 / words.length);
          const token = <span className={accentSet.has(w) ? "text-neon" : undefined}>{w}</span>;
          return (
            <span key={`${w}-${i}`}>
              {/* Luôn render Word để SSR khớp hydrate; reduced-motion do CSS .scroll-word xử lý */}
              <Word progress={scrollYProgress} range={[start, end]}>{token}</Word>{" "}
            </span>
          );
        })}
      </span>
    </p>
  );
}
