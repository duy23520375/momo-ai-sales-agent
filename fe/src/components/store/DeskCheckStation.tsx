"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useRef, type ChangeEvent } from "react";
import {
  Cable,
  Calculator,
  Camera,
  CheckCircle2,
  FileSpreadsheet,
  Laptop,
  ScanEye,
  Sparkles,
  Upload,
} from "lucide-react";

import { formatVnd } from "@/lib/catalog";
import type { CatalogProduct } from "@/lib/types";
import { cn } from "@/lib/utils";

import { chatWidget } from "./chat-widget";
import { coShopping } from "./co-shopping";
import { AuroraBackdrop, usePauseOffscreen } from "./effects";
import { Reveal, SectionHeading } from "./Reveal";
import { shortlist } from "./shortlist";
import { useCatalog } from "./use-catalog";

interface DeskScenario {
  id: string;
  badge: string;
  title: string;
  subtitle: string;
  previewSrc: string;
  sampleRef: string;
  icon: typeof Cable;
  accent: string;
  diagnoses: string[];
  comboSkus: Array<{ sku: string; qty: number }>;
  visionPrompt: string;
  scanCta: string;
}

const DESK_SCENARIOS: DeskScenario[] = [
  {
    id: "messy-cables",
    badge: "Bắt bệnh đi dây",
    title: "Góc bàn dây nhợ rối & cục sạc rời",
    subtitle:
      "Cáp HDMI, dây nguồn và đầu chuyển nằm chồng chéo trên mặt bàn — chỉ cần 1 sợi USB-C duy nhất.",
    previewSrc: "/samples/desk_messy_cables.webp",
    sampleRef: "sample:desk_messy_cables.png",
    icon: Cable,
    accent: "#ff2d95",
    diagnoses: [
      "Thiếu Hub gom HDMI 4K + PD 100W",
      "Củ sạc theo máy to, chiếm ổ cắm",
      "Chưa có khay kẹp giấu dây gầm bàn",
    ],
    comboSkus: [
      { sku: "HUB-001", qty: 1 },
      { sku: "CHG-003", qty: 1 },
      { sku: "ORG-001", qty: 1 },
      { sku: "ORG-002", qty: 1 },
    ],
    visionPrompt:
      "Nhờ shop quét ảnh góc bàn đang bị rối dây này, chỉ ra điểm nghẽn kết nối và gợi ý trọn bộ Hub USB-C, củ sạc GaN và khay giấu dây chuẩn cổng 100% giúp mình.",
    scanCta: "Quét ảnh & bắt bệnh ngay",
  },
  {
    id: "low-laptop",
    badge: "Công thái học",
    title: "Laptop đặt thấp gây mỏi cổ & cổ tay",
    subtitle:
      "Gõ bàn phím liền máy nhiều giờ khiến vai gù, cổ cúi sâu và mắt mỏi khi thiếu sáng nền màn hình.",
    previewSrc: "/samples/desk_setup_sample.webp",
    sampleRef: "sample:desk_setup_sample.png",
    icon: Laptop,
    accent: "#7c5cff",
    diagnoses: [
      "Màn laptop thấp dưới tầm mắt 12–15 cm",
      "Thiếu phím cơ & chuột công thái học rời",
      "Thiếu đèn treo màn hình chống chói",
    ],
    comboSkus: [
      { sku: "ST-001", qty: 1 },
      { sku: "KB-001", qty: 1 },
      { sku: "MS-001", qty: 1 },
      { sku: "LMP-001", qty: 1 },
    ],
    visionPrompt:
      "Mình gửi ảnh góc làm việc hiện tại (laptop đang đặt thấp trực tiếp trên bàn), nhờ shop phân tích công thái học và tư vấn trọn bộ giá đỡ, phím, chuột, đèn tương thích đồng bộ ạ.",
    scanCta: "Quét góc bàn công thái học",
  },
  {
    id: "b2b-sheet",
    badge: "OCR Đơn sỉ B2B",
    title: "Phiếu đề xuất mua sỉ văn phòng (10 bộ)",
    subtitle:
      "Chụp bảng kê thiết bị hoặc đơn viết tay — Vision đọc số lượng, khớp mã kho và tính chiết khấu sỉ tự động.",
    previewSrc: "/samples/b2b_shopping_list.webp",
    sampleRef: "sample:b2b_shopping_list.png",
    icon: FileSpreadsheet,
    accent: "#22d3ee",
    diagnoses: [
      "Đọc tự động 10× KB-001, 10× MS-001, 10× HUB-001",
      "Áp dụng chiết khấu doanh nghiệp từ 10 món",
      "Hỗ trợ xuất VAT & sinh mã VietQR kế toán",
    ],
    comboSkus: [
      { sku: "KB-001", qty: 10 },
      { sku: "MS-001", qty: 10 },
      { sku: "HUB-001", qty: 10 },
    ],
    visionPrompt:
      "Nhờ shop đọc danh sách thiết bị trong ảnh phiếu đề xuất B2B này, khớp mã SKU và tính bảng báo giá sỉ kèm chiết khấu doanh nghiệp giúp công ty mình.",
    scanCta: "Quét phiếu & tính giá sỉ",
  },
];

export function DeskCheckStation() {
  const router = useRouter();
  const catalog = useCatalog();
  const sectionRef = useRef<HTMLElement>(null);
  const uploadRef = useRef<HTMLInputElement>(null);
  usePauseOffscreen(sectionRef);

  const bySku = new Map<string, CatalogProduct>(
    catalog.items.map((item) => [item.sku.toUpperCase(), item])
  );

  function handleScanScenario(scenario: DeskScenario) {
    // Đồng bộ trước tập SKU chuẩn cổng lên Co-Shopping để khách chuyển qua /san-pham thấy sáng ngay,
    // sau đó luồng SSE của Vision AI trả về sẽ tự động cập nhật lại theo kết quả thực tế.
    coShopping.publish({
      skus: scenario.comboSkus.map((it) => it.sku),
      label: scenario.title,
      activateFilter: true,
    });
    chatWidget.openSample({
      sampleRef: scenario.sampleRef,
      label: scenario.title,
      prompt: scenario.visionPrompt,
    });
  }

  function handleQuoteCombo(scenario: DeskScenario) {
    const matched = scenario.comboSkus
      .map((entry) => {
        const prod = bySku.get(entry.sku);
        return prod && prod.stock > 0 ? { ...prod, qty: entry.qty } : null;
      })
      .filter((x): x is CatalogProduct & { qty: number } => x !== null);

    if (matched.length > 0) {
      shortlist.addMany(matched);
    }
    coShopping.publish({
      skus: scenario.comboSkus.map((it) => it.sku),
      label: `Combo ${scenario.title}`,
      activateFilter: true,
    });

    const parts = scenario.comboSkus.map((it) => `${it.qty} x ${it.sku}`).join(", ");
    chatWidget.open(
      `Tính báo giá chi tiết giúp mình trọn bộ chuẩn cổng (${parts}), áp dụng chiết khấu sỉ hoặc trả góp 0% nếu đủ điều kiện nhé.`
    );
  }

  function handleSpotlightOnStore(scenario: DeskScenario) {
    coShopping.publish({
      skus: scenario.comboSkus.map((it) => it.sku),
      label: `Combo ${scenario.title}`,
      activateFilter: true,
    });
    router.push("/san-pham#ke-hang-ai");
  }

  function handleFilePicked(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) {
      return;
    }
    chatWidget.openWithFile(
      file,
      "Mình gửi ảnh góc bàn hiện tại, nhờ shop bắt bệnh công thái học / đi dây và gợi ý combo thiết bị chuẩn cổng kết nối giúp mình ạ."
    );
  }

  return (
    <section
      ref={sectionRef}
      id="quet-goc-ban"
      className="relative mx-auto max-w-7xl scroll-mt-24 px-5 pb-20 sm:px-8 sm:pb-28"
    >
      <div className="flex flex-wrap items-end justify-between gap-6">
        <SectionHeading
          index="03"
          eyebrow="AI Desk Check · Trạm quét góc bàn 1-chạm"
          title={
            <>
              Bấm thử 1 ảnh mẫu,{" "}
              <span className="text-neon">Vision bắt bệnh &amp; đóng Combo chuẩn cổng.</span>
            </>
          }
          description="Không cần gõ dài dòng: chọn một tình huống bên dưới hoặc tải ảnh bàn của bạn. Trợ lý đọc ảnh, ghép phụ kiện đúng chuẩn kết nối và báo giá chính xác từng đồng từ hệ thống."
        />

        <Reveal>
          <div className="flex flex-wrap items-center gap-2.5">
            <input
              ref={uploadRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={handleFilePicked}
              className="sr-only"
              tabIndex={-1}
            />
            <button
              type="button"
              onClick={() => uploadRef.current?.click()}
              className="press inline-flex h-11 items-center gap-2 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
            >
              <Upload className="size-4 text-[var(--plum)]" aria-hidden="true" />
              Tải ảnh bàn của bạn
            </button>
          </div>
        </Reveal>
      </div>

      <div className="mt-10 grid grid-cols-1 gap-5 lg:grid-cols-3">
        {DESK_SCENARIOS.map((scenario, idx) => {
          const Icon = scenario.icon;
          return (
            <Reveal key={scenario.id} delay={idx * 0.06}>
              <article className="edge-glow group relative flex h-full flex-col overflow-hidden rounded-3xl bg-[var(--surface)] shadow-[0_24px_54px_-30px_rgb(0_0_0/0.85)]">
                <div
                  className={cn(
                    "relative aspect-[4/3] overflow-hidden",
                    scenario.id === "b2b-sheet" ? "bg-[#151324]" : "bg-[var(--surface-warm)]"
                  )}
                >
                  <Image
                    src={scenario.previewSrc}
                    alt={scenario.title}
                    fill
                    sizes="(min-width: 1024px) 31vw, 94vw"
                    className={cn(
                      "transition-transform duration-500 ease-[var(--ease-out)] group-hover:scale-[1.03]",
                      scenario.id === "b2b-sheet"
                        ? "object-contain px-4 pt-12 pb-14"
                        : "object-cover"
                    )}
                  />
                  <div
                    aria-hidden="true"
                    className={cn(
                      "absolute inset-0",
                      scenario.id === "b2b-sheet"
                        ? "bg-gradient-to-t from-black/85 via-transparent to-black/45"
                        : "bg-gradient-to-t from-black/80 via-black/25 to-black/35"
                    )}
                  />
                  <div className="absolute top-3.5 right-3.5 left-3.5 flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-black/60 px-3 py-1 text-xs font-semibold text-white backdrop-blur-md">
                      <Icon
                        className="size-3.5"
                        style={{ color: scenario.accent }}
                        aria-hidden="true"
                      />
                      {scenario.badge}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-black/60 px-2.5 py-1 font-mono text-xs font-medium text-white/90 backdrop-blur-md">
                      <Camera className="size-3" aria-hidden="true" />
                      1-chạm
                    </span>
                  </div>

                  <div className="absolute right-3.5 bottom-3 left-3.5">
                    <h3 className="font-display text-lg leading-snug font-bold text-white sm:text-xl">
                      {scenario.title}
                    </h3>
                  </div>
                </div>

                <div className="flex flex-1 flex-col gap-4 p-5">
                  <p className="text-[13.5px] leading-relaxed text-[var(--ink-dim)]">
                    {scenario.subtitle}
                  </p>

                  {/* Điểm cần xử lý của ảnh mẫu (viết sẵn) — kết quả thật do Vision trả trong khung chat */}
                  <ul
                    aria-label="Điểm cần xử lý trong ảnh mẫu"
                    className="space-y-1.5 rounded-2xl border border-[var(--line)] bg-[var(--paper)]/70 p-3.5 text-xs text-[var(--ink)]">
                    <li className="text-xs font-semibold text-[var(--ink-dim)]">Thường gặp ở góc bàn này</li>
                    {scenario.diagnoses.map((point) => (
                      <li key={point} className="flex items-start gap-2 leading-relaxed">
                        <CheckCircle2
                          className="mt-0.5 size-3.5 shrink-0 text-[var(--plum)]"
                          aria-hidden="true"
                        />
                        <span>{point}</span>
                      </li>
                    ))}
                  </ul>

                  {/* Các mảnh ghép chuẩn cổng GraphRAG (chỉ hiển thị đơn giá từng món từ API, không tự cộng tổng — BR-01) */}
                  <div className="mt-auto pt-1">
                    <div className="flex items-center justify-between gap-2">
                      <p className="flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-dim)]">
                        <Sparkles className="size-3.5 shrink-0 text-[var(--plum)]" aria-hidden="true" />
                        <span>Combo chuẩn cổng ({scenario.comboSkus.length} mã)</span>
                      </p>
                      <button
                        type="button"
                        onClick={() => handleSpotlightOnStore(scenario)}
                        className="tap-target shrink-0 whitespace-nowrap text-xs font-semibold text-[var(--plum)] hover:underline focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                      >
                        Chiếu lên kệ →
                      </button>
                    </div>
                    <div className="mt-2 flex flex-wrap content-start gap-1.5 lg:min-h-[6.25rem]">
                      {scenario.comboSkus.map(({ sku, qty }) => {
                        const prod = bySku.get(sku);
                        return (
                          <span
                            key={sku}
                            translate="no"
                            className="inline-flex items-center gap-1 rounded-full border border-[var(--line-strong)] bg-[var(--surface-warm)] px-2.5 py-1 text-xs font-medium text-[var(--ink)]"
                          >
                            <span className="font-mono font-semibold text-[var(--plum)]">
                              {qty > 1 ? `${qty}× ` : ""}
                              {sku}
                            </span>
                            {prod ? (
                              <span className="text-[var(--ink-dim)] tabular-nums">
                                · {formatVnd(prod.price)}
                              </span>
                            ) : null}
                          </span>
                        );
                      })}
                    </div>
                  </div>

                  <div className="flex flex-col gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => handleScanScenario(scenario)}
                      className={cn(
                        "press inline-flex h-11 w-full items-center justify-center gap-2 rounded-full px-4 text-[13px] font-semibold text-white shadow-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]",
                        "bg-gradient-to-r from-[var(--plum)] to-[#7c5cff] hover:opacity-95"
                      )}
                    >
                      <ScanEye className="size-4 shrink-0" aria-hidden="true" />
                      <span>{scenario.scanCta}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleQuoteCombo(scenario)}
                      className="press inline-flex h-10 w-full items-center justify-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--paper)] px-4 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                    >
                      <Calculator className="size-3.5 shrink-0" aria-hidden="true" />
                      <span>Gom &amp; tính báo giá cả bộ</span>
                    </button>
                  </div>
                </div>
              </article>
            </Reveal>
          );
        })}
      </div>

      {/* Dải nhấn nhỏ liên kết trực tiếp với Co-Shopping trên /san-pham */}
      <Reveal delay={0.12}>
        <div className="theme-dark edge-glow relative mt-6 overflow-hidden rounded-2xl bg-[var(--panel)] px-5 py-4 text-xs text-white/80 sm:flex sm:items-center sm:justify-between sm:px-6">
          <AuroraBackdrop />
          <p className="relative flex items-center gap-2 leading-relaxed">
            <Sparkles className="size-4 shrink-0 text-[#FF7AB8]" aria-hidden="true" />
            <span>
              <strong className="text-white">Chế độ AI Co-Shopping:</strong> mọi sản phẩm Trợ lý AI
              vừa tìm hoặc lập báo giá đều có thể{" "}
              <span className="text-[#FF7AB8]">tự động lọc, cuộn và phát sáng trực tiếp</span> trên
              mặt bằng cửa hàng.
            </span>
          </p>
        </div>
      </Reveal>
    </section>
  );
}
