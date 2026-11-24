"use client";

import { useState } from "react";
import { Package } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ProductsArtifact } from "@/lib/types";

interface ProductCardsProps {
  artifact: ProductsArtifact;
}

function ProductThumbnail({
  src,
  alt,
  outOfStock,
}: {
  src?: string | null;
  alt: string;
  outOfStock: boolean;
}) {
  const [failed, setFailed] = useState(false);

  if (!src || failed) {
    return (
      <div className="mb-2 flex aspect-[4/3] w-full items-center justify-center rounded-lg border border-slate-100 bg-slate-50 text-slate-300">
        <Package className="size-8" />
      </div>
    );
  }

  return (
    <div className="mb-2 aspect-[4/3] w-full overflow-hidden rounded-lg border border-slate-100 bg-slate-50">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={src}
        alt={alt}
        loading="lazy"
        onError={() => setFailed(true)}
        className={`h-full w-full object-cover transition-transform duration-200 hover:scale-[1.03] ${
          outOfStock ? "opacity-60 grayscale-[35%]" : ""
        }`}
      />
    </div>
  );
}

export function ProductCards({ artifact }: ProductCardsProps) {
  if (!artifact.items.length) {
    return null;
  }

  return (
    <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
      {artifact.items.map((item) => {
        const outOfStock = item.stock <= 0;
        return (
          <Card key={item.sku} className="gap-2 border-slate-200 bg-white py-3 shadow-xs">
            <CardHeader className="px-3.5 pb-0">
              <ProductThumbnail
                key={item.image_url ?? item.sku}
                src={item.image_url}
                alt={item.name}
                outOfStock={outOfStock}
              />
              <div className="flex items-start justify-between gap-2">
                <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                  <Package className="size-3" />
                  {item.sku}
                </span>
                <Badge
                  variant={outOfStock ? "destructive" : "secondary"}
                  className={
                    outOfStock ? "" : "bg-emerald-50 text-emerald-700 hover:bg-emerald-50"
                  }
                >
                  {outOfStock ? "Hết hàng" : `Còn ${item.stock}`}
                </Badge>
              </div>
              <CardTitle className="mt-1.5 text-sm leading-snug font-semibold text-slate-900">
                {item.name}
              </CardTitle>
            </CardHeader>
            <CardContent className="px-3.5 pt-0">
              <div className="text-base font-bold text-[#A50064]">
                {item.price.toLocaleString("vi-VN")}₫
              </div>
              {item.related.length > 0 ? (
                <div className="mt-2 border-t border-slate-100 pt-1.5 text-xs text-slate-600">
                  <span className="font-medium text-slate-700">Gợi ý kèm: </span>
                  {item.related.map((rel) => `${rel.name} (${rel.sku})`).join(", ")}
                </div>
              ) : null}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
