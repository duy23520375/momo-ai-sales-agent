"use client";

import Link from "next/link";
import { CATEGORIES, chatHref } from "@/lib/catalog";

import { Logo } from "./SiteHeader";

export function SiteFooter() {
  return (
    <footer className="relative mt-24 border-t border-[var(--line)] bg-[var(--surface-warm)]/65">
      <div className="mx-auto grid max-w-7xl gap-10 px-5 py-14 sm:px-8 md:grid-cols-[1.4fr_1fr_1fr]">
        <div>
          <Logo />
          <p className="mt-4 max-w-sm text-sm leading-relaxed text-[var(--ink-dim)]">
            Bàn phím, chuột, hub, đèn màn hình và phụ kiện để góc làm việc gọn và dễ chịu hơn — có
            trợ lý trả lời giá, tồn kho và bảo hành ngay khi bạn hỏi.
          </p>
          <p className="mt-3 text-xs text-[var(--ink-faint)]">
            Thanh toán VietQR · Trả góp 0% · Bảo hành chính hãng
          </p>
        </div>

        <div>
          <p className="text-[13px] font-semibold text-[var(--ink)]">
            Danh mục thiết bị
          </p>
          <ul className="mt-2 grid grid-cols-2 gap-x-4 text-sm md:mt-4 md:grid-cols-1 md:gap-2">
            {CATEGORIES.slice(0, 6).map((c) => (
              <li key={c.name}>
                <Link
                  href={`/san-pham?danh-muc=${encodeURIComponent(c.name)}`}
                  className="inline-flex min-h-11 items-center rounded text-[var(--ink-dim)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] md:min-h-0"
                >
                  {c.name}
                </Link>
              </li>
            ))}
          </ul>
        </div>

        <div>
          <p className="text-[13px] font-semibold text-[var(--ink)]">
            Hỗ trợ mua hàng
          </p>
          <ul className="mt-2 text-sm md:mt-4 md:space-y-2">
            <li>
              <Link
                href="/chat"
                className="inline-flex min-h-11 items-center rounded text-[var(--ink-dim)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] md:min-h-0"
              >
                Trò chuyện với trợ lý
              </Link>
            </li>
            <li>
              <Link
                href={chatHref("Báo giá trả góp 0% cho góc làm việc của mình")}
                className="inline-flex min-h-11 items-center rounded text-[var(--ink-dim)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] md:min-h-0"
              >
                Tính phương án trả góp 0%
              </Link>
            </li>
            <li>
              <Link
                href={chatHref("Công ty mình cần báo giá sỉ thiết bị văn phòng từ 10 bộ")}
                className="inline-flex min-h-11 items-center rounded text-[var(--ink-dim)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] md:min-h-0"
              >
                Báo giá sỉ doanh nghiệp (B2B)
              </Link>
            </li>
            <li>
              <Link
                href={chatHref("Mình muốn tra cứu đơn hàng và chính sách bảo hành")}
                className="inline-flex min-h-11 items-center rounded text-[var(--ink-dim)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] md:min-h-0"
              >
                Tra cứu đơn &amp; bảo hành
              </Link>
            </li>
            <li>
              <Link
                href="/admin"
                className="inline-flex min-h-11 items-center rounded font-medium text-[var(--ink)] transition-colors hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] md:min-h-0"
              >
                Bàn điều hành Chủ shop
              </Link>
            </li>
          </ul>
        </div>
      </div>

      <div className="border-t border-[var(--line)] px-5 py-5 text-center text-xs text-balance text-[var(--ink-faint)]">
        © 2026 <span translate="no">TechDesk</span> · Không gian mua sắm &amp; Trợ lý bán hàng AI (Dữ liệu cửa hàng giả lập phục vụ trình diễn)
      </div>
    </footer>
  );
}
