import type { Metadata } from "next";
import { Suspense } from "react";

import { CatalogView } from "@/components/store/CatalogView";

export const metadata: Metadata = {
  title: "Sản phẩm · TechDesk",
  description: "Bàn phím cơ, chuột, tai nghe, hub USB-C, arm màn hình và phụ kiện setup góc làm việc.",
};

export default function ProductsPage() {
  return (
    <Suspense fallback={<div className="min-h-dvh" />}>
      <CatalogView />
    </Suspense>
  );
}
