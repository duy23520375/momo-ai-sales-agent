import type { Metadata } from "next";
import { Suspense } from "react";

import { ProductDetail, ProductDetailSkeleton } from "@/components/store/ProductDetail";
import type { ProductsListResponse } from "@/lib/types";

function safeDecodeSku(raw: string): string {
  try {
    return decodeURIComponent(raw).trim().toUpperCase();
  } catch {
    return raw.trim().toUpperCase();
  }
}

export async function generateMetadata(
  props: PageProps<"/san-pham/[sku]">
): Promise<Metadata> {
  const { sku: rawSku } = await props.params;
  const sku = safeDecodeSku(rawSku);
  if (!sku) {
    return { title: "Sản phẩm · TechDesk" };
  }

  const base = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 800);
  try {
    const res = await fetch(`${base}/api/products?q=${encodeURIComponent(sku)}&limit=10`, {
      signal: controller.signal,
      next: { revalidate: 300 },
    });
    if (res.ok) {
      const data = (await res.json()) as ProductsListResponse;
      const exact = data.items?.find((item) => item.sku.toUpperCase() === sku);
      if (exact) {
        return {
          title: `${exact.name} (${exact.sku}) · TechDesk`,
          description: exact.description,
        };
      }
    }
  } catch {
    // Máy chủ API tắt lúc build tĩnh (CI): rơi về tiêu đề theo mã SKU bên dưới.
  } finally {
    clearTimeout(timer);
  }

  return {
    title: `${sku} · Sản phẩm TechDesk`,
  };
}

export default function ProductDetailPage(props: PageProps<"/san-pham/[sku]">) {
  return (
    <Suspense fallback={<ProductDetailSkeleton />}>
      <ProductDetail params={props.params} />
    </Suspense>
  );
}
