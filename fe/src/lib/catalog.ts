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
  ac_outlets: "Ổ cắm điện AC",
  ai_auto_frame: "Tự động căn khung hình AI",
  anc_db: "Chống ồn chủ động (dB)",
  bandwidth_gbps: "Băng thông (Gbps)",
  battery_hours: "Thời lượng pin (giờ)",
  battery_mah: "Dung lượng pin (mAh)",
  boom_mic: "Cần micro đàm thoại",
  clamp_max_mm: "Độ dày mặt bàn tối đa (mm)",
  color: "Màu sắc",
  color_temp: "Nhiệt độ màu",
  connection: "Kết nối",
  connector: "Chuẩn đầu cắm",
  cord_length_m: "Chiều dài dây nguồn (m)",
  cri: "Chỉ số hoàn màu (CRI)",
  curved_monitor_fit: "Hỗ trợ màn hình cong",
  dimensions_mm: "Kích thước (mm)",
  dpi_max: "Độ nhạy tối đa (DPI)",
  dual_mic: "Hệ micro kép lọc ồn",
  e_marker: "Chip bảo vệ dòng E-Marker",
  fit_layout: "Cỡ bàn phím tương thích",
  foldable: "Gấp gọn mang theo",
  glass_tracking: "Di mượt trên mặt kính",
  headphone_monitor: "Cổng tai nghe kiểm âm",
  host_port: "Cổng nối máy tính",
  hotswap: "Thay nóng trục phím",
  in_the_box: "Phụ kiện trong hộp",
  layout: "Bố cục phím",
  length_m: "Chiều dài cáp (m)",
  material: "Chất liệu",
  max_laptop_inch: "Cỡ laptop tối đa (inch)",
  max_load_kg: "Tải trọng tối đa (kg)",
  max_load_kg_per_arm: "Tải trọng mỗi tay nâng (kg)",
  max_power_w: "Công suất chịu tải tối đa (W)",
  mount_type: "Kiểu lắp đặt",
  no_drill: "Lắp đặt không cần khoan",
  os_compat: "Hệ điều hành tương thích",
  pickup_radius_m: "Bán kính thu âm (m)",
  plug_type: "Chuẩn phích cắm",
  polar_pattern: "Hướng thu âm",
  ports: "Cổng mở rộng",
  power_included_w: "Bộ nguồn đi kèm (W)",
  power_input: "Nguồn điện đầu vào",
  power_w: "Công suất sạc (W)",
  privacy_cover: "Nắp che ống kính riêng tư",
  resolution: "Độ phân giải",
  safe_for_retina: "An toàn cho màn phủ chống lóa",
  screen_inch: "Cỡ màn hình hỗ trợ (inch)",
  silent_click: "Nút bấm giảm âm",
  slots: "Số khe giữ cáp / thiết bị",
  surface: "Chất liệu bề mặt",
  surge_protection: "Mạch chống quá áp / sét lan truyền",
  switch: "Loại trục phím",
  swivel_360: "Đế xoay 360°",
  tap_to_mute: "Chạm tắt tiếng tức thì",
  tech: "Công nghệ",
  tools_count: "Số đầu dụng cụ trong bộ",
  usb_ports: "Cổng sạc USB tích hợp",
  use_cases: "Nhu cầu phù hợp",
  vesa: "Chuẩn ngàm VESA",
  waterproof: "Chống thấm nước",
  weight_g: "Trọng lượng (g)",
  wireless_dial: "Núm điều khiển không dây",
};

export function specLabel(key: string): string {
  return SPEC_LABELS[key] ?? "Thông số khác";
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
      .map(([k, v]) => `${specLabel(k)}: ${specValue(v)}`)
      .join(" · ");
  }
  return String(value ?? "—");
}
