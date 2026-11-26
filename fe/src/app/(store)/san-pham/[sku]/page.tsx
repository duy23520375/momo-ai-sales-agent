import { Suspense } from "react";

import { ProductDetail, ProductDetailSkeleton } from "@/components/store/ProductDetail";

export default function ProductDetailPage(props: PageProps<"/san-pham/[sku]">) {
  return (
    <Suspense fallback={<ProductDetailSkeleton />}>
      <ProductDetail params={props.params} />
    </Suspense>
  );
}
