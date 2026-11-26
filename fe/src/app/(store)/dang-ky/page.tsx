import type { Metadata } from "next";
import { Suspense } from "react";

import { AuthView } from "@/components/store/AuthView";

export const metadata: Metadata = {
  title: "Tạo tài khoản · TechDesk",
  description: "Tạo tài khoản TechDesk: lưu địa chỉ giao hàng, theo dõi đơn và chat nhanh với trợ lý AI.",
};

export default function RegisterPage() {
  return (
    <Suspense fallback={<div className="min-h-dvh" />}>
      <AuthView mode="register" />
    </Suspense>
  );
}
