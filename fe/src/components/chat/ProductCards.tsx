import { Package } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ProductsArtifact } from "@/lib/types";

interface ProductCardsProps {
  artifact: ProductsArtifact;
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
