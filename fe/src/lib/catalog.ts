import {
  Cable,
  Camera,
  Headphones,
  Keyboard,
  Lamp,
  Monitor,
  Mouse,
  Sparkle,
  Zap,
  type LucideIcon,
} from "lucide-react";

import type { CatalogProduct } from "./types";

export interface CategoryMeta {
  /** Tên danh mục đúng như cột `category` trong DB. */
  name: string;
  short: string;
  tagline: string;
  icon: LucideIcon;
  /** Ảnh đại diện (SKU có sẵn trong `public/products/`). */
  cover: string;
  /** Màu nhấn tinh tế trên nền sáng ấm. */
  glow: string;
}

export const CATEGORIES: CategoryMeta[] = [
  {
    name: "Bàn phím cơ",
    short: "Bàn phím",
    tagline: "Switch êm, hotswap, tương thích Mac & Win",
    icon: Keyboard,
    cover: "/products/KB-001.webp",
    glow: "#A50064",
  },
  {
    name: "Chuột máy tính",
    short: "Chuột",
    tagline: "Công thái học, cuộn từ tính chuẩn xác",
    icon: Mouse,
    cover: "/products/MS-001.webp",
    glow: "#2563EB",
  },
  {
    name: "Tai nghe",
    short: "Tai nghe",
    tagline: "Chống ồn chủ động cho giờ tập trung sâu",
    icon: Headphones,
    cover: "/products/HP-002.webp",
    glow: "#0F766E",
  },
  {
    name: "Giá đỡ & Arm màn hình",
    short: "Arm màn hình",
    tagline: "Nâng màn ngang tầm mắt, giải phóng mặt bàn",
    icon: Monitor,
    cover: "/products/ARM-001.webp",
    glow: "#B45309",
  },
  {
    name: "Hub & Cáp chuyển",
    short: "Hub & Cáp",
    tagline: "Một sợi USB-C kết nối trọn góc làm việc",
    icon: Cable,
    cover: "/products/HUB-001.webp",
    glow: "#047857",
  },
  {
    name: "Sạc & Nguồn",
    short: "Sạc",
    tagline: "GaN nhỏ gọn, cấp nguồn nhanh đa thiết bị",
    icon: Zap,
    cover: "/products/CHG-001.webp",
    glow: "#C2410C",
  },
  {
    name: "Webcam & Micro",
    short: "Webcam",
    tagline: "Họp trực tuyến sắc nét, thu âm lọc ồn",
    icon: Camera,
    cover: "/products/CAM-001.webp",
    glow: "#4338CA",
  },
  {
    name: "Phụ kiện bàn làm việc",
    short: "Phụ kiện",
    tagline: "Đèn treo màn hình, kê tay gỗ, thảm trải bàn",
    icon: Lamp,
    cover: "/products/LMP-001.webp",
    glow: "#9D174D",
  },
  {
    name: "Tổ chức & Vệ sinh",
    short: "Tổ chức",
    tagline: "Khay giấu dây gầm bàn, kẹp từ tính, vệ sinh",
    icon: Sparkle,
    cover: "/products/ORG-001.webp",
    glow: "#3F6212",
  },
];

export function getCategoryMeta(name: string): CategoryMeta | undefined {
  return CATEGORIES.find((c) => c.name === name);
}

const vnd = new Intl.NumberFormat("vi-VN", {
  style: "currency",
  currency: "VND",
  maximumFractionDigits: 0,
});

/** Chỉ định dạng hiển thị số tiền do Backend trả về, tuyệt đối không tự tính toán. */
export function formatVnd(value: number): string {
  return vnd.format(value);
}

export function productImage(product: Pick<CatalogProduct, "sku" | "image_url">): string {
  return product.image_url || `/products/${product.sku}.webp`;
}

/** Đường dẫn mở trang chat và gửi sẵn câu hỏi cho trợ lý AI. */
export function chatHref(prompt: string): string {
  return `/chat?q=${encodeURIComponent(prompt)}`;
}

export function productChatHref(sku: string): string {
  return chatHref(`Cho mình thông tin sản phẩm ${sku}.`);
}

const SPEC_LABELS: Record<string, string> = {
  layout: "Bố cục phím",
  os_compat: "Hệ điều hành",
  connection: "Kết nối",
  switch: "Switch",
  hotswap: "Hotswap",
  battery_mah: "Dung lượng pin (mAh)",
  color: "Màu sắc",
  weight_g: "Trọng lượng (g)",
  in_the_box: "Phụ kiện trong hộp",
  use_cases: "Nhu cầu phù hợp",
  dpi_max: "DPI tối đa",
  silent_click: "Click êm",
  anc_db: "Chống ồn (dB)",
  battery_hours: "Thời lượng pin (giờ)",
  ports: "Cổng kết nối",
  host_port: "Cổng nối máy tính",
  power_w: "Công suất (W)",
  power_input: "Nguồn vào",
  color_temp: "Nhiệt độ màu",
  cri: "Chỉ số hoàn màu (CRI)",
  resolution: "Độ phân giải",
  privacy_cover: "Nắp che riêng tư",
  max_load_kg: "Tải trọng tối đa (kg)",
  vesa: "Chuẩn VESA",
  screen_inch: "Cỡ màn hình (inch)",
  material: "Chất liệu",
  dimensions_mm: "Kích thước (mm)",
  length_m: "Chiều dài (m)",
  tech: "Công nghệ",
};

export function specLabel(key: string): string {
  return SPEC_LABELS[key] ?? key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function specValue(value: unknown): string {
  if (Array.isArray(value)) {
    return value.map(String).join(" · ");
  }
  if (typeof value === "boolean") {
    return value ? "Có" : "Không";
  }
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${String(v)}`)
      .join(" · ");
  }
  return String(value ?? "—");
}
