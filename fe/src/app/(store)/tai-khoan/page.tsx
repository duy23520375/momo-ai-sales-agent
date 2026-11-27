import type { Metadata } from "next";

import { AccountView } from "@/components/store/AccountView";

export const metadata: Metadata = {
  title: "Tài khoản của tôi · TechDesk",
  description: "Hồ sơ, địa chỉ giao hàng và lịch sử đơn hàng tại TechDesk.",
};

export default function AccountPage() {
  return <AccountView />;
}
