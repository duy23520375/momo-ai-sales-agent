import type { Metadata } from "next";
import type { ReactNode } from "react";

import { StoreMotion } from "@/components/store/Reveal";

export const metadata: Metadata = {
  title: "Bàn điều hành Chủ shop · TechDesk",
  description:
    "Trung tâm giám sát AI Human-in-the-Loop: phê duyệt chiết khấu sỉ, đối soát chống bill giả, tồn kho, bảo hành và X-Ray 5 Khiên Guardrails.",
};

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <StoreMotion>
      <div className="store store-noise relative min-h-dvh overflow-x-clip bg-[var(--paper)] text-[var(--ink)]">
        {children}
      </div>
    </StoreMotion>
  );
}
