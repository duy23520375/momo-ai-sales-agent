"use client";

import { MotionConfig, motion } from "motion/react";
import { useSyncExternalStore, type ReactNode } from "react";

const EASE_OUT = [0.23, 1, 0.32, 1] as const;

const noopSubscribe = () => () => {};
const REDUCE_QUERY = "(prefers-reduced-motion: reduce)";

function subscribeReduce(onChange: () => void) {
  const mq = window.matchMedia(REDUCE_QUERY);
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

/**
 * Thay cho `useReducedMotion()` của motion (trả null ở server nhưng true ngay lần render đầu ở
 * client → lệch hydration khi dùng trong `initial`). Lúc hydrate luôn là false cho khớp HTML server,
 * ngay sau đó mới đọc giá trị thật.
 */
export function useReducedMotionSafe(): boolean {
  return useSyncExternalStore(
    subscribeReduce,
    () => window.matchMedia(REDUCE_QUERY).matches,
    () => false
  );
}

/**
 * `reducedMotion="user"` bỏ transform ngay ở lần render đầu phía client, lệch với HTML server
 * (lỗi hydration khi khách bật giảm chuyển động). Lúc hydrate dùng "never" cho khớp server, sau đó
 * mới chuyển sang "user": mọi animation còn lại vẫn tôn trọng prefers-reduced-motion.
 */
export function StoreMotion({ children }: { children: ReactNode }) {
  const mode = useSyncExternalStore(
    noopSubscribe,
    () => "user" as const,
    () => "never" as const
  );
  return <MotionConfig reducedMotion={mode}>{children}</MotionConfig>;
}

// Mở rộng vùng quan sát lên phía trên thật xa: phần tử đã bị cuộn vượt qua (nhảy anchor,
// phím End, vuốt nhanh) vẫn được tính là đã thấy, không bao giờ kẹt ở trạng thái ẩn.
export const REVEAL_MARGIN = "100000px 0px -80px 0px";

/**
 * Hiện dần khi cuộn tới (chỉ chạy trên GPU với opacity + translateY, không dùng filter blur).
 * Không rẽ nhánh `initial` theo `useReducedMotion()` để SSR và lần render đầu trên client luôn
 * trùng khớp 100% (tránh lỗi hydration); `<MotionConfig reducedMotion="user">` ở `StoreMotion`
 * tự động tắt dịch chuyển cho người dùng bật giảm chuyển động.
 */
export function Reveal({
  children,
  delay = 0,
  y = 16,
  className,
}: {
  children: ReactNode;
  delay?: number;
  y?: number;
  className?: string;
}) {
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: REVEAL_MARGIN }}
      transition={{ duration: 0.45, delay, ease: EASE_OUT }}
    >
      {children}
    </motion.div>
  );
}

/**
 * Tiêu đề section kiểu tạp chí: số thứ tự + đường kẻ tự vẽ khi cuộn tới + nhãn thường,
 * thay cho "pill chữ mono in hoa" vốn rất giống template AI. Màu lấy từ token chủ đề,
 * nên tự đúng cả nền sáng, nền tối lẫn "đảo tối" (.theme-dark).
 */
export function SectionHeading({
  index,
  eyebrow,
  title,
  description,
  align = "left",
}: {
  index?: string;
  eyebrow: string;
  title: ReactNode;
  description?: ReactNode;
  align?: "left" | "center";
}) {
  const center = align === "center";
  return (
    <div className={center ? "mx-auto max-w-2xl text-center" : "max-w-2xl"}>
      <p
        className={`flex items-center gap-3 text-[13px] font-medium text-[var(--ink-dim)] ${
          center ? "justify-center" : ""
        }`}
      >
        {index ? (
          <span className="font-mono text-xs font-semibold tabular-nums text-[var(--plum)]">{index}</span>
        ) : null}
        <motion.span
          aria-hidden="true"
          className="h-px w-10 origin-left bg-gradient-to-r from-[var(--neon-pink)] to-[var(--neon-violet)]"
          initial={{ scaleX: 0 }}
          whileInView={{ scaleX: 1 }}
          viewport={{ once: true, margin: REVEAL_MARGIN }}
          transition={{ duration: 0.7, ease: EASE_OUT }}
        />
        {eyebrow}
      </p>
      <Reveal delay={0.05}>
        <h2 className="font-display mt-3.5 text-3xl leading-[1.08] font-bold tracking-[-0.025em] text-balance text-[var(--ink)] sm:text-[2.65rem]">
          {title}
        </h2>
      </Reveal>
      {description ? (
        <Reveal delay={0.1}>
          <p className="mt-3.5 text-[15px] leading-relaxed text-pretty text-[var(--ink-dim)] sm:text-base">
            {description}
          </p>
        </Reveal>
      ) : null}
    </div>
  );
}
