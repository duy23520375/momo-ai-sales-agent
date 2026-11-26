"use client";

/**
 * Ảnh sản phẩm "bay" theo đường cong từ nút vừa bấm vào nút danh sách báo giá trên header
 * ([data-shortlist-target]), rồi nút đích nảy nhẹ. Chỉ dùng transform/opacity (Web Animations API),
 * tự bỏ qua khi người dùng bật giảm chuyển động hoặc không tìm thấy nút đích.
 */
export function flyToShortlist(from: Element | null, imageSrc: string) {
  if (!from || typeof window === "undefined") {
    return;
  }
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    return;
  }
  const target = document.querySelector<HTMLElement>("[data-shortlist-target]");
  if (!target) {
    return;
  }
  const a = from.getBoundingClientRect();
  const b = target.getBoundingClientRect();
  if (b.width === 0) {
    return;
  }

  const size = 56;
  const startX = a.left + a.width / 2 - size / 2;
  const startY = a.top + a.height / 2 - size / 2;
  const dx = b.left + b.width / 2 - size / 2 - startX;
  const dy = b.top + b.height / 2 - size / 2 - startY;
  // Điểm giữa nhô lên trên để quỹ đạo thành đường cong thay vì đường thẳng
  const lift = Math.min(160, Math.abs(dx) * 0.35 + 60);

  const ghost = document.createElement("img");
  ghost.src = imageSrc;
  ghost.alt = "";
  ghost.setAttribute("aria-hidden", "true");
  Object.assign(ghost.style, {
    position: "fixed",
    left: `${startX}px`,
    top: `${startY}px`,
    width: `${size}px`,
    height: `${size}px`,
    objectFit: "cover",
    borderRadius: "16px",
    zIndex: "70",
    pointerEvents: "none",
    boxShadow: "0 18px 40px -12px rgb(236 28 132 / 0.6), 0 0 0 2px rgb(255 255 255 / 0.85)",
    willChange: "transform, opacity",
  });
  document.body.appendChild(ghost);

  const flight = ghost.animate(
    [
      { transform: "translate3d(0, 0, 0) scale(0.6) rotate(0deg)", opacity: 0 },
      { transform: "translate3d(0, -14px, 0) scale(1.05) rotate(-4deg)", opacity: 1, offset: 0.14 },
      {
        transform: `translate3d(${dx * 0.55}px, ${dy * 0.55 - lift}px, 0) scale(0.75) rotate(8deg)`,
        opacity: 1,
        offset: 0.55,
      },
      { transform: `translate3d(${dx}px, ${dy}px, 0) scale(0.25) rotate(14deg)`, opacity: 0.35 },
    ],
    { duration: 720, easing: "cubic-bezier(0.32, 0.72, 0, 1)" }
  );

  flight.onfinish = () => {
    ghost.remove();
    target.animate(
      [{ transform: "scale(1)" }, { transform: "scale(1.16)" }, { transform: "scale(1)" }],
      { duration: 320, easing: "cubic-bezier(0.23, 1, 0.32, 1)" }
    );
  };
  flight.oncancel = () => ghost.remove();
}
