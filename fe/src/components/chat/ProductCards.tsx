"use client";

import { useState } from "react";
import { Calculator, Package, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { ProductsArtifact } from "@/lib/types";

interface ProductCardsProps {
  artifact: ProductsArtifact;
  onQuickQuote?: (sku: string, name: string, outOfStock: boolean) => void;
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

export function ProductCards({ artifact, onQuickQuote, disabled }: ProductCardsProps) {
  if (!Array.isArray(artifact.items) || !artifact.items.length) {
    return null;
  }

  return (
    <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
      {artifact.items.map((item) => {
        const outOfStock = item.stock <= 0;
        const related = Array.isArray(item.related) ? item.related : [];
        const replacements = related.filter((rel) => rel.rel === "REPLACES");
        const accessories = related.filter((rel) => rel.rel !== "REPLACES");
        const safePrice = typeof item.price === "number" ? item.price : 0;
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
                      <span className="font-semibold text-[var(--ink-dim)]">Dùng kèm: </span>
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
  );
}
