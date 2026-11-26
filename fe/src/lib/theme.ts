"use client";

import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark";

export const THEME_STORAGE_KEY = "techdesk-theme";

/**
 * Chạy inline trong <head> trước khi vẽ trang: đọc lựa chọn đã lưu, nếu chưa có thì theo hệ điều hành.
 * Tránh nháy sai màu (FOUC) khi tải lại trang ở chế độ tối.
 */
export const THEME_INIT_SCRIPT = `(function(){try{var t=localStorage.getItem("${THEME_STORAGE_KEY}");if(t!=="light"&&t!=="dark"){t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}document.documentElement.classList.toggle("dark",t==="dark")}catch(e){}})();`;

function readTheme(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

function subscribe(onChange: () => void) {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}

export function useTheme(): Theme {
  // Máy chủ không biết chủ đề: trả "light", client đồng bộ ngay sau hydrate.
  return useSyncExternalStore(subscribe, readTheme, () => "light");
}

/**
 * Đổi chủ đề; nếu trình duyệt hỗ trợ View Transitions thì mở chủ đề mới
 * thành vòng tròn lan ra từ vị trí nút bấm. Tôn trọng prefers-reduced-motion.
 */
export function setTheme(next: Theme, origin?: { x: number; y: number }) {
  const root = document.documentElement;
  const apply = () => {
    root.classList.toggle("dark", next === "dark");
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Bỏ qua khi trình duyệt chặn localStorage (chế độ riêng tư)
    }
  };

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce || !origin || typeof document.startViewTransition !== "function") {
    apply();
    return;
  }

  const { x, y } = origin;
  const radius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y)
  );
  const transition = document.startViewTransition(apply);
  transition.ready
    .then(() => {
      root.animate(
        { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
        {
          duration: 560,
          easing: "cubic-bezier(0.23, 1, 0.32, 1)",
          pseudoElement: "::view-transition-new(root)",
        }
      );
    })
    .catch(() => {
      // Chuyển cảnh bị huỷ (vd. đổi chủ đề liên tục): chủ đề đã được áp dụng.
    });
}
