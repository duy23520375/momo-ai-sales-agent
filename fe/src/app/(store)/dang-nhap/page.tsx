import type { Metadata } from "next";
import { Suspense } from "react";

import { AuthView } from "@/components/store/AuthView";

export const metadata: Metadata = {
  title: "Đăng nhập · TechDesk",
  description: "Đăng nhập để trợ lý AI tư vấn theo hồ sơ và theo dõi đơn hàng của bạn.",
};

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="min-h-dvh" />}>
      <AuthView mode="login" />
    </Suspense>
  );
}
