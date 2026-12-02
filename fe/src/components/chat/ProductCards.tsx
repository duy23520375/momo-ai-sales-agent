"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { Calculator, LayoutGrid, Package, RefreshCw, Sparkles } from "lucide-react";

import { chatWidget } from "@/components/store/chat-widget";
import { coShopping } from "@/components/store/co-shopping";
import { shortlist } from "@/components/store/shortlist";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { ProductsArtifact } from "@/lib/types";

interface ProductCardsProps {
  artifact: ProductsArtifact;
  compact?: boolean;
  onQuickQuote?: (sku: string, name: string, outOfStock: boolean) => void;
  onBundleQuote?: (prompt: string) => void;
  disabled?: boolean;
}

function ProductThumbnail({
  src,
  alt,
  sku,
  stock,
  outOfStock,
}: {
  src?: string | null;
  alt: string;
  sku: string;
  stock: number;
  outOfStock: boolean;
}) {
  const [stage, setStage] = useState<"primary" | "fallback" | "failed">("primary");
  const skuFallback = `/products/${sku}.webp`;
  const primarySrc = src || skuFallback;
  const activeSrc =
    stage === "primary" ? primarySrc : stage === "fallback" ? skuFallback : null;

  return (
    <div className="relative aspect-[4/3] w-full overflow-hidden border-b border-[var(--line-strong)] bg-[var(--surface-warm)]">
      {!activeSrc ? (
        <div className="flex size-full items-center justify-center text-[var(--ink-faint)]">
          <Package className="size-9" />
        </div>
      ) : (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img
          src={activeSrc}
          alt={alt}
          loading="lazy"
          onError={() =>
            setStage((prev) =>
              prev === "primary" && primarySrc !== skuFallback ? "fallback" : "failed"
            )
          }
          className={cn(
            "size-full object-cover transition-transform duration-300 group-hover/card:scale-[1.03]",
            outOfStock && "opacity-60 grayscale-[35%]"
          )}
        />
      )}

      <span className="absolute top-2.5 left-2.5 inline-flex items-center gap-1 rounded-md bg-black/80 px-2 py-0.5 font-mono text-[11px] font-semibold text-white backdrop-blur-xs">
        {sku}
      </span>

      <Badge
        variant={outOfStock ? "destructive" : "secondary"}
        className={cn(
          "absolute top-2.5 right-2.5 shadow-xs backdrop-blur-xs",
          outOfStock
            ? "bg-rose-600/95 text-white"
            : "border border-emerald-200/80 bg-[var(--surface)]/95 text-emerald-700"
        )}
      >
        {outOfStock ? "Hết hàng" : `Còn ${stock}`}
      </Badge>
    </div>
  );
}

export function ProductCards({
  artifact,
  compact = false,
  onQuickQuote,
  onBundleQuote,
  disabled,
}: ProductCardsProps) {
  const router = useRouter();
  const pathname = usePathname();
  const [expanded, setExpanded] = useState(false);

  if (!Array.isArray(artifact.items) || !artifact.items.length) {
    return null;
  }

  const useCompactRows = compact && artifact.items.length >= 2;
  const visibleItems =
    useCompactRows && !expanded ? artifact.items.slice(0, 3) : artifact.items;
  const hiddenCount = artifact.items.length - visibleItems.length;

  const inStockItems = artifact.items.filter(
    (item) => item.stock > 0 && typeof item.price === "number"
  );

  function handleSpotlightStore() {
    const primarySkus = artifact.items.map((it) => it.sku);
    const relatedSkus = artifact.items.flatMap((it) =>
      (Array.isArray(it.related) ? it.related : []).map((rel) => rel.sku)
    );
    coShopping.publish({
      skus: primarySkus,
      relatedSkus,
      label: `Gợi ý từ Trợ lý AI (${primarySkus.length} thiết bị)`,
      activateFilter: true,
    });
    if (typeof window !== "undefined" && window.innerWidth < 640) {
      chatWidget.close();
    }
    if (pathname === "/san-pham") {
      document.getElementById("ke-hang-ai")?.scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      router.push("/san-pham#ke-hang-ai");
    }
  }

  function handleBundleQuote() {
    if (inStockItems.length === 0) {
      return;
    }
    shortlist.addMany(
      inStockItems.map((it) => ({
        sku: it.sku,
        name: it.name,
        price: typeof it.price === "number" ? it.price : 0,
        image_url: it.image_url ?? null,
        qty: 1,
      }))
    );
    if (onBundleQuote) {
      const listText = inStockItems.map((it) => `1 x ${it.sku} (${it.name})`).join(", ");
      onBundleQuote(
        `Tính bảng báo giá trọn bộ giúp mình gồm: ${listText}, đồng thời kiểm tra trả góp 0% nếu đủ điều kiện nhé.`
      );
    }
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--plum-border)] bg-[var(--plum-soft)] px-3 py-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--plum)]">
          <Sparkles className="size-3.5 shrink-0" aria-hidden="true" />
          {artifact.items.length === 1
            ? "Thông tin sản phẩm"
            : `AI Co-Shopping · ${artifact.items.length} thiết bị khớp cấu hình`}
        </span>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={handleSpotlightStore}
            className="press tap-target inline-flex h-7 items-center gap-1 rounded-full border border-[var(--plum-border)] bg-[var(--surface)] px-2.5 text-xs font-semibold text-[var(--plum)] hover:bg-[var(--plum)] hover:text-white focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
          >
            <LayoutGrid className="size-3.5" aria-hidden="true" />
            Chiếu lên kệ hàng
          </button>
          {inStockItems.length >= 2 && onBundleQuote ? (
            <button
              type="button"
              disabled={disabled}
              onClick={handleBundleQuote}
              className="press tap-target inline-flex h-7 items-center gap-1 rounded-full bg-[var(--plum)] px-2.5 text-xs font-semibold text-white hover:bg-[var(--plum-hover)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <Calculator className="size-3.5" aria-hidden="true" />
              Gom báo giá cả bộ ({inStockItems.length})
            </button>
          ) : null}
        </div>
      </div>

      <div
        className={cn(
          useCompactRows
            ? "flex flex-col gap-2"
            : cn("grid grid-cols-1 gap-3", artifact.items.length === 1 ? "max-w-md" : "@lg:grid-cols-2")
        )}
      >
      {visibleItems.map((item) => {
        const outOfStock = item.stock <= 0;
        const related = Array.isArray(item.related) ? item.related : [];
        const replacements = related.filter((rel) => rel.rel === "REPLACES");
        const accessories = related.filter((rel) => rel.rel !== "REPLACES");
        const safePrice = typeof item.price === "number" ? item.price : 0;
        if (useCompactRows) {
          const fallbackSrc = `/products/${item.sku}.webp`;
          const thumbSrc = item.image_url || fallbackSrc;
          return (
            <div
              key={item.sku}
              className="flex items-center gap-2.5 rounded-xl border border-[var(--line-strong)] bg-[var(--surface)] p-2.5 shadow-[0_1px_2px_rgba(16,24,40,0.04)]"
            >
              <div className="relative size-16 shrink-0 overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--surface-warm)]">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={thumbSrc}
                  alt={item.name}
                  loading="eager"
                  className={cn("size-full object-cover", outOfStock && "opacity-60 grayscale-[35%]")}
                />
                <span className="absolute bottom-1 left-1 rounded bg-black/80 px-1 py-px font-mono text-[9.5px] font-semibold text-white">
                  {item.sku}
                </span>
              </div>
              <div className="min-w-0 flex-1">
                <p className="line-clamp-2 text-[13px] leading-snug font-semibold text-[var(--ink)]">
                  {item.name}
                </p>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  <span className="text-sm font-bold text-[var(--plum)] tabular-nums">
                    {safePrice.toLocaleString("vi-VN")}₫
                  </span>
                  <span
                    className={cn(
                      "rounded-full px-1.5 py-px text-[10.5px] font-medium",
                      outOfStock
                        ? "bg-rose-50 text-rose-700"
                        : "bg-emerald-50 text-emerald-700"
                    )}
                  >
                    {outOfStock ? "Hết hàng" : `Còn ${item.stock}`}
                  </span>
                </div>
                {replacements.length > 0 || accessories.length > 0 ? (
                  <p className="mt-0.5 truncate text-[11px] text-[var(--ink-dim)]">
                    {replacements.length > 0
                      ? `Thay thế: ${replacements.map((r) => r.sku).join(", ")}`
                      : `Kèm: ${accessories.map((r) => `${r.name} (${r.sku})`).join(", ")}`}
                  </p>
                ) : null}
              </div>
              {onQuickQuote ? (
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  disabled={disabled}
                  onClick={() => onQuickQuote(item.sku, item.name, outOfStock)}
                  className="h-7 shrink-0 rounded-full border-[var(--plum-border)] bg-[var(--plum-soft)]/70 px-2.5 text-[11px] font-semibold text-[var(--plum)] hover:bg-[var(--plum)] hover:text-white"
                >
                  {outOfStock ? "Thay thế" : "Báo giá"}
                </Button>
              ) : null}
            </div>
          );
        }
        return (
          <Card
            key={item.sku}
            className="gap-0 border border-[var(--line-strong)] bg-[var(--surface)] pt-0 pb-0 ring-0 transition-shadow duration-200 hover:shadow-md"
          >
            <ProductThumbnail
              key={item.image_url ?? item.sku}
              src={item.image_url}
              alt={item.name}
              sku={item.sku}
              stock={item.stock}
              outOfStock={outOfStock}
            />

            <CardHeader className="px-4 pt-3.5 pb-1.5">
              <CardTitle className="line-clamp-2 min-h-[2.5rem] text-[14px] leading-snug font-semibold text-[var(--ink)]">
                {item.name}
              </CardTitle>
            </CardHeader>

            <CardContent className="flex flex-1 flex-col justify-between gap-2.5 px-4 pb-3.5">
              <div className="text-[17px] font-bold tracking-tight text-[var(--plum)] tabular-nums">
                {safePrice.toLocaleString("vi-VN")}₫
              </div>

              {replacements.length > 0 || accessories.length > 0 ? (
                <div className="flex flex-col gap-1 rounded-lg border border-[var(--line-strong)] bg-[var(--surface-warm)] px-2.5 py-2 text-[11.5px] leading-relaxed text-[var(--ink-dim)]">
                  {replacements.length > 0 ? (
                    <div>
                      <span className="font-semibold text-[var(--plum)]">Mẫu thay thế: </span>
                      {replacements.map((rel) => `${rel.name} (${rel.sku})`).join(" · ")}
                    </div>
                  ) : null}
                  {accessories.length > 0 ? (
                    <div>
                      <span className="font-semibold text-[var(--ink-dim)]">Gợi ý liên quan: </span>
                      {accessories.map((rel) => `${rel.name} (${rel.sku})`).join(" · ")}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </CardContent>

            {onQuickQuote ? (
              <CardFooter className="border-t border-[var(--line-strong)] bg-[var(--surface-warm)] px-3 py-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={disabled}
                  onClick={() => onQuickQuote(item.sku, item.name, outOfStock)}
                  className="h-7 w-full justify-center gap-1.5 text-xs font-medium text-[var(--plum)] hover:bg-[var(--plum-soft)] hover:text-[var(--plum-hover)]"
                >
                  {outOfStock ? (
                    <>
                      <RefreshCw className="size-3.5" />
                      <span>Tìm mẫu thay thế còn hàng</span>
                    </>
                  ) : (
                    <>
                      <Calculator className="size-3.5" />
                      <span>Báo giá mẫu này</span>
                    </>
                  )}
                </Button>
              </CardFooter>
            ) : null}
          </Card>
        );
      })}
      </div>
      {hiddenCount > 0 ? (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="press self-start rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-3 py-1 text-xs font-semibold text-[var(--ink-dim)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
        >
          Xem thêm {hiddenCount} thiết bị khác
        </button>
      ) : null}
    </div>
  );
}
