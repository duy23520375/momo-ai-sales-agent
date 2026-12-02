import type { ReactNode } from "react";

import { StoreMotion } from "@/components/store/Reveal";
import { ShortlistDrawer } from "@/components/store/ShortlistDrawer";
import { ChatWidget } from "@/components/store/ChatWidget";
import { SiteFooter } from "@/components/store/SiteChrome";
import { SiteHeader } from "@/components/store/SiteHeader";

export default function StoreLayout({ children }: { children: ReactNode }) {
  return (
    <StoreMotion>
      <div className="store relative min-h-dvh overflow-x-clip">
        <a
          href="#noi-dung"
          className="sr-only z-50 rounded-full bg-[var(--carbon)] px-4 py-2 text-sm font-semibold text-white focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
        >
          Bỏ qua tới nội dung chính
        </a>
        <SiteHeader />
        <main id="noi-dung" className="pb-16 sm:pb-12">{children}</main>
        <SiteFooter />
        <ChatWidget />
        <ShortlistDrawer />
      </div>
    </StoreMotion>
  );
}
