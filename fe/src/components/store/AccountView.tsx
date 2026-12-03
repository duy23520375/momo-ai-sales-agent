"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { Tabs } from "@base-ui/react/tabs";
import {
  ArrowRight,
  Bot,
  Building2,
  KeyRound,
  LogOut,
  MapPin,
  MessageCircleMore,
  Package,
  Phone,
  ReceiptText,
  ShoppingBag,
  UserRound,
  Wrench,
} from "lucide-react";

import {
  formatPaymentMethod,
  resolveOrderDisplayBadges,
} from "@/components/chat/OrderCard";
import { auth, CHAT_SESSION_KEY, initialsOf, useAuth } from "@/lib/auth";
import { chatHref, formatVnd } from "@/lib/catalog";
import type { Customer, CustomerChatSession, CustomerOrder } from "@/lib/types";
import { cn } from "@/lib/utils";

import { chatWidget } from "./chat-widget";
import { AuroraBackdrop } from "./effects";
import { FormAlert, PasswordField, SubmitButton, TextField } from "./form-fields";
import { useReducedMotionSafe } from "./Reveal";
import { useStoreAutopilot } from "./store-autopilot";

type OrdersState =
  | { status: "loading"; items: CustomerOrder[]; error: null }
  | { status: "ready"; items: CustomerOrder[]; error: null }
  | { status: "error"; items: CustomerOrder[]; error: string };

const dateFormat = new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });

function formatDate(iso: string | null): string {
  if (!iso) {
    return "";
  }
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : dateFormat.format(date);
}

function StatusBadge({ meta }: { meta?: { label: string; className: string } }) {
  if (!meta) {
    return null;
  }
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold",
        meta.className
      )}
    >
      {meta.label}
    </span>
  );
}

const PANEL_CLASS = "edge-glow relative rounded-3xl bg-[var(--surface)]/85 p-5 backdrop-blur-xl sm:p-7";

/* ───────────────────────────── Trò chuyện cũ ───────────────────────────── */

type ChatSessionsState =
  | { status: "loading"; items: CustomerChatSession[]; error: null }
  | { status: "ready"; items: CustomerChatSession[]; error: null }
  | { status: "error"; items: CustomerChatSession[]; error: string };

function useMyChatSessions(customerId: number): ChatSessionsState & { retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<ChatSessionsState>({ status: "loading", items: [], error: null });

  useEffect(() => {
    const controller = new AbortController();
    auth.listChatSessions(controller.signal).then(
      (items) => setState({ status: "ready", items, error: null }),
      (err: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: "error",
            items: [],
            error: err instanceof Error ? err.message : "Không tải được lịch sử trò chuyện.",
          });
        }
      }
    );
    return () => controller.abort();
  }, [customerId, attempt]);

  return {
    ...state,
    retry: () => {
      setState({ status: "loading", items: [], error: null });
      setAttempt((n) => n + 1);
    },
  };
}

function ChatSessionsPanel({ customerId }: { customerId: number }) {
  const sessions = useMyChatSessions(customerId);
  const router = useRouter();

  /** Mở lại đúng phiên cũ: trang /chat đọc session_id từ localStorage khi dựng khung chat. */
  function reopenChatSession(sessionId: string) {
    try {
      window.localStorage.setItem(CHAT_SESSION_KEY, sessionId);
    } catch {
      // Trình duyệt chặn localStorage: vẫn mở /chat với phiên hiện tại.
    }
    router.push("/chat");
  }

  if (sessions.status === "loading") {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Đang tải lịch sử trò chuyện">
        {[0, 1].map((i) => (
          <div key={i} className="shimmer h-24 rounded-2xl border border-[var(--line)] bg-[var(--surface-warm)]" />
        ))}
      </div>
    );
  }
  if (sessions.status === "error") {
    return (
      <div className="space-y-3">
        <FormAlert tone="error">{sessions.error}</FormAlert>
        <button
          type="button"
          onClick={sessions.retry}
          className="press inline-flex h-11 items-center rounded-full border border-[var(--line-strong)] px-5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
        >
          Thử lại
        </button>
      </div>
    );
  }
  if (sessions.items.length === 0) {
    return (
      <p className="rounded-2xl border border-dashed border-[var(--line-strong)] px-5 py-8 text-center text-sm text-[var(--ink-dim)]">
        Chưa có cuộc trò chuyện nào gắn với tài khoản. Các cuộc chat khi đã đăng nhập sẽ hiện ở đây để mở lại.
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {sessions.items.map((s) => (
        <li
          key={s.session_id}
          className="rounded-2xl border border-[var(--line)] bg-[var(--surface-warm)] p-4 sm:flex sm:items-center sm:justify-between sm:gap-4"
        >
          <div className="min-w-0">
            <p className="truncate font-semibold text-[var(--ink)]">{s.title}</p>
            {s.last_message ? (
              <p className="mt-1 line-clamp-2 text-sm text-[var(--ink-dim)]">{s.last_message}</p>
            ) : null}
            <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--ink-faint)]">
              <span>{formatDate(s.updated_at)}</span>
              <span aria-hidden="true">·</span>
              <span>{s.turn_count} lượt hỏi</span>
              {s.order_codes.map((code) => (
                <span
                  key={code}
                  className="rounded-full border border-[var(--line)] px-2 py-0.5 font-mono text-[11px] text-[var(--ink-dim)]"
                >
                  {code}
                </span>
              ))}
            </p>
          </div>
          <button
            type="button"
            onClick={() => reopenChatSession(s.session_id)}
            className="press mt-3 inline-flex min-h-11 shrink-0 items-center gap-2 rounded-full bg-[var(--plum)] px-5 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:mt-0"
          >
            <MessageCircleMore className="size-4" aria-hidden="true" />
            Mở lại
          </button>
        </li>
      ))}
    </ul>
  );
}

/* ───────────────────────────── Đơn hàng ───────────────────────────── */

function useMyOrders(
  customerId: number,
  refreshNonce: number
): OrdersState & { retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<OrdersState>({ status: "loading", items: [], error: null });

  useEffect(() => {
    const controller = new AbortController();
    auth.listOrders(controller.signal).then(
      (items) => setState({ status: "ready", items, error: null }),
      (err: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: "error",
            items: [],
            error: err instanceof Error ? err.message : "Không tải được đơn hàng.",
          });
        }
      }
    );
    return () => controller.abort();
  }, [customerId, attempt, refreshNonce]);

  return {
    ...state,
    retry: () => {
      setState({ status: "loading", items: [], error: null });
      setAttempt((n) => n + 1);
    },
  };
}

const CLOSED_ORDER_STATUSES = new Set(["cancelled", "refund_approved"]);
const AFTER_SALE_ORDER_STATUSES = new Set(["confirmed", "shipping", "delivered"]);

/** Hậu mãi 1 chạm: đơn chuyển khoản đang chờ → gửi biên lai; đơn đã thanh toán → bảo hành. */
function OrderCareActions({ order }: { order: CustomerOrder }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const open = !CLOSED_ORDER_STATUSES.has(order.order_status);
  const canSendReceipt =
    open &&
    order.payment_method === "vietqr" &&
    (order.payment_status === "pending" || order.payment_status === "review_required");
  const canClaimWarranty =
    order.payment_status === "paid" && AFTER_SALE_ORDER_STATUSES.has(order.order_status);

  function handleReceiptPicked(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) {
      chatWidget.openWithFile(
        file,
        `Mình đã chuyển khoản đơn ${order.order_code}, nhờ shop kiểm tra ảnh biên lai này giúp mình.`,
        { autoSend: true }
      );
    }
  }

  const buttonClass =
    "press inline-flex min-h-11 items-center gap-1.5 rounded-full px-3.5 text-[13px] font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] sm:min-h-9";

  return (
    <div className="flex flex-wrap items-center gap-2">
      {canSendReceipt ? (
        <>
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            onChange={handleReceiptPicked}
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
          />
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className={cn(buttonClass, "bg-[var(--plum)] text-white hover:bg-[var(--plum-hover)]")}
          >
            <ReceiptText className="size-4" aria-hidden="true" />
            Gửi ảnh biên lai
          </button>
        </>
      ) : null}
      {canClaimWarranty ? (
        <button
          type="button"
          onClick={() =>
            chatWidget.open(
              `Đơn ${order.order_code} của mình có sản phẩm gặp lỗi, nhờ shop kiểm tra bảo hành và mở phiếu hỗ trợ giúp mình.`
            )
          }
          className={cn(
            buttonClass,
            "border border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)]"
          )}
        >
          <Wrench className="size-4" aria-hidden="true" />
          Báo lỗi / bảo hành
        </button>
      ) : null}
      <Link
        href={chatHref(`Kiểm tra giúp mình tình trạng đơn ${order.order_code}`)}
        className={cn(buttonClass, "px-2 text-[var(--plum)] hover:underline")}
      >
        <MessageCircleMore className="size-4" aria-hidden="true" />
        Hỏi về đơn này
      </Link>
    </div>
  );
}

function OrderRow({
  order,
  highlighted = false,
}: {
  order: CustomerOrder;
  highlighted?: boolean;
}) {
  const itemCount = order.items.reduce((n, it) => n + (Number(it.qty) || 0), 0);
  const { orderBadge, paymentBadge, isTerminated } = resolveOrderDisplayBadges(
    order.order_status,
    order.payment_status
  );
  return (
    <li
      id={`order-${order.order_code.toUpperCase()}`}
      className={cn(
        "scroll-mt-32 rounded-2xl border p-4 transition-colors sm:p-5",
        highlighted
          ? "border-[var(--plum)] bg-[var(--plum-soft)]/25 ring-2 ring-[var(--plum)]/20"
          : isTerminated
            ? "border-[var(--line)] bg-[var(--paper)]/40 opacity-80"
            : "border-[var(--line)] bg-[var(--paper)]/60"
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-mono text-sm font-semibold text-[var(--ink)]" translate="no">
              {order.order_code}
            </p>
            {highlighted ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--plum)]">
                <Bot className="size-3" aria-hidden="true" />
                {isTerminated ? "Đơn vừa hủy / hoàn trong chat" : "Đơn vừa thao tác trong chat"}
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-[13px] text-[var(--ink-faint)]">
            {formatDate(order.created_at)} · {itemCount} sản phẩm ·{" "}
            {formatPaymentMethod(order.payment_method, order.installment_months)}
          </p>
        </div>
        <p
          className={cn(
            "font-display text-lg font-bold tabular-nums",
            isTerminated ? "text-[var(--ink-faint)] line-through" : "text-[var(--ink)]"
          )}
        >
          {formatVnd(order.total)}
        </p>
      </div>
      <div className="mt-2.5 flex flex-wrap gap-1.5">
        <StatusBadge meta={orderBadge} />
        {paymentBadge ? <StatusBadge meta={paymentBadge} /> : null}
      </div>
      <ul className="mt-3 space-y-1 border-t border-[var(--line)] pt-3 text-[13.5px] text-[var(--ink-dim)]">
        {order.items.map((item) => (
          <li key={item.sku} className="flex justify-between gap-3">
            <span className="line-clamp-2 min-w-0">{item.name ?? item.sku}</span>
            <span className="shrink-0 tabular-nums">× {item.qty}</span>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        {order.shipping_address ? (
          <p className="flex min-w-0 items-center gap-1.5 text-[13px] text-[var(--ink-faint)]">
            <MapPin className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">{order.shipping_address}</span>
          </p>
        ) : (
          <span />
        )}
        <OrderCareActions order={order} />
      </div>
    </li>
  );
}

function OrdersPanel({
  customerId,
  focusedOrderCode,
  orderEventNonce,
}: {
  customerId: number;
  focusedOrderCode: string | null;
  orderEventNonce: number;
}) {
  const orders = useMyOrders(customerId, orderEventNonce);
  const [filterChoice, setFilterChoice] = useState<"active" | "closed" | "all" | null>(null);
  const reduce = useReducedMotionSafe();
  const lastScrolledKeyRef = useRef("");

  useEffect(() => {
    if (orders.status !== "ready") {
      return;
    }
    const targetId = focusedOrderCode
      ? `order-${focusedOrderCode.toUpperCase()}`
      : orderEventNonce > 0
        ? "account-tabs"
        : "";
    if (!targetId) {
      return;
    }
    const scrollKey = `${targetId}:${orderEventNonce}:${orders.items.length}`;
    if (lastScrolledKeyRef.current === scrollKey) {
      return;
    }
    const el = document.getElementById(targetId);
    if (!el) {
      return;
    }
    lastScrolledKeyRef.current = scrollKey;
    const timer = window.setTimeout(() => {
      el.scrollIntoView({
        behavior: reduce ? "auto" : "smooth",
        block: focusedOrderCode ? "center" : "start",
      });
    }, 100);
    return () => window.clearTimeout(timer);
  }, [orders.status, orders.items.length, focusedOrderCode, orderEventNonce, reduce]);

  if (orders.status === "loading") {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Đang tải đơn hàng">
        {[0, 1].map((i) => (
          <div key={i} className="shimmer h-36 rounded-2xl border border-[var(--line)] bg-[var(--surface-warm)]" />
        ))}
      </div>
    );
  }
  if (orders.status === "error") {
    return (
      <div className="space-y-3">
        <FormAlert tone="error">{orders.error}</FormAlert>
        <button
          type="button"
          onClick={orders.retry}
          className="press inline-flex h-11 items-center rounded-full border border-[var(--line-strong)] px-5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
        >
          Thử lại
        </button>
      </div>
    );
  }
  if (orders.items.length === 0) {
    return (
      <div className="flex flex-col items-center rounded-2xl border border-dashed border-[var(--line-strong)] px-6 py-12 text-center">
        <span className="flex size-12 items-center justify-center rounded-2xl bg-[var(--plum-soft)] text-[var(--plum)]">
          <ShoppingBag className="size-5" aria-hidden="true" />
        </span>
        <p className="mt-4 font-semibold text-[var(--ink)]">Chưa có đơn hàng nào</p>
        <p className="mt-1 max-w-sm text-sm text-[var(--ink-dim)]">
          Đơn đặt qua trợ lý AI bằng số điện thoại của tài khoản sẽ tự xuất hiện ở đây.
        </p>
        <div className="mt-5 flex flex-wrap justify-center gap-3">
          <Link
            href="/san-pham"
            className="press inline-flex h-11 items-center gap-2 rounded-full border border-[var(--line-strong)] px-5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
          >
            Xem sản phẩm
          </Link>
          <Link
            href={chatHref("Tư vấn giúp mình setup góc làm việc phù hợp với máy mình đang dùng")}
            className="press inline-flex h-11 items-center gap-2 rounded-full bg-[var(--plum)] px-5 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
          >
            <Bot className="size-4" aria-hidden="true" />
            Nhờ trợ lý gợi ý
          </Link>
        </div>
      </div>
    );
  }
  const activeOrders = orders.items.filter((o) => !CLOSED_ORDER_STATUSES.has(o.order_status));
  const closedOrders = orders.items.filter((o) => CLOSED_ORDER_STATUSES.has(o.order_status));
  const focusedIsClosed = Boolean(
    focusedOrderCode &&
      closedOrders.some((o) => o.order_code.toUpperCase() === focusedOrderCode.toUpperCase())
  );
  const effectiveFilter: "active" | "closed" | "all" =
    filterChoice ?? (focusedIsClosed ? "closed" : activeOrders.length > 0 ? "active" : "all");
  const displayedOrders =
    effectiveFilter === "active"
      ? activeOrders
      : effectiveFilter === "closed"
        ? closedOrders
        : orders.items;

  return (
    <div className="space-y-4">
      {closedOrders.length > 0 ? (
        <div
          className="flex flex-wrap gap-1.5"
          role="group"
          aria-label="Lọc danh sách đơn hàng"
        >
          {(
            [
              { key: "active", label: `Đang hoạt động (${activeOrders.length})` },
              { key: "closed", label: `Đã hủy / Hoàn trả (${closedOrders.length})` },
              { key: "all", label: `Tất cả (${orders.items.length})` },
            ] as const
          ).map((opt) => (
            <button
              key={opt.key}
              type="button"
              aria-pressed={effectiveFilter === opt.key}
              onClick={() => setFilterChoice(opt.key)}
              className={cn(
                "press min-h-9 rounded-full border px-3.5 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-[var(--plum)]",
                effectiveFilter === opt.key
                  ? "border-[var(--carbon)] bg-[var(--carbon)] text-white"
                  : "border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink-dim)] hover:text-[var(--ink)]"
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>
      ) : null}

      {displayedOrders.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--line-strong)] p-8 text-center text-sm text-[var(--ink-dim)]">
          <p>Hiện không có đơn hàng nào đang hoạt động.</p>
          <button
            type="button"
            onClick={() => setFilterChoice("closed")}
            className="press mt-3 inline-flex min-h-9 items-center rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-4 text-xs font-semibold text-[var(--plum)] hover:bg-[var(--plum)] hover:text-white"
          >
            Xem {closedOrders.length} đơn đã hủy / hoàn trả
          </button>
        </div>
      ) : (
        <ul className="space-y-3">
          {displayedOrders.map((order) => (
            <OrderRow
              key={order.order_code}
              order={order}
              highlighted={
                Boolean(focusedOrderCode) &&
                order.order_code.toUpperCase() === focusedOrderCode?.toUpperCase()
              }
            />
          ))}
        </ul>
      )}
    </div>
  );
}

/* ───────────────────────────── Hồ sơ ───────────────────────────── */

function ProfilePanel({ customer }: { customer: Customer }) {
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ tone: "error" | "success"; text: string } | null>(null);
  const [isB2b, setIsB2b] = useState(customer.customer_type === "b2b");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (key: string) => String(form.get(key) ?? "").trim();
    if (!value("name")) {
      setMessage({ tone: "error", text: "Họ tên không được để trống." });
      return;
    }
    setPending(true);
    setMessage(null);
    try {
      await auth.updateProfile({
        name: value("name"),
        email: value("email"),
        address: value("address"),
        device: value("device"),
        customer_type: isB2b ? "b2b" : "retail",
        company: isB2b ? value("company") : "",
        tax_id: isB2b ? value("tax_id") : "",
      });
      setMessage({ tone: "success", text: "Đã lưu hồ sơ. Trợ lý AI sẽ dùng thông tin mới ngay từ câu chat tiếp theo." });
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof Error ? err.message : "Không lưu được hồ sơ." });
    } finally {
      setPending(false);
    }
  }

  return (
    <form noValidate onSubmit={handleSubmit} className="space-y-4">
      {message ? <FormAlert tone={message.tone}>{message.text}</FormAlert> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2">
        <TextField name="name" label="Họ và tên" autoComplete="name" defaultValue={customer.name} maxLength={120} required />
        <TextField
          label="Số điện thoại"
          value={customer.phone}
          readOnly
          disabled
          hint="Dùng để đăng nhập và tra cứu đơn, không đổi được."
        />
        <TextField
          name="email"
          label="Email"
          type="email"
          autoComplete="email"
          defaultValue={customer.email ?? ""}
          maxLength={255}
          optional
        />
        <TextField
          name="device"
          label="Thiết bị đang dùng"
          placeholder="VD: MacBook Air M2, Windows 11"
          defaultValue={customer.device ?? ""}
          maxLength={255}
          optional
          hint="Trợ lý dựa vào đây để gợi ý phụ kiện tương thích."
        />
      </div>
      <TextField
        name="address"
        label="Địa chỉ giao hàng mặc định"
        autoComplete="street-address"
        placeholder="Số nhà, đường, phường/xã, quận/huyện, tỉnh/thành"
        defaultValue={customer.address ?? ""}
        maxLength={500}
        optional
      />

      <fieldset>
        <legend className="mb-1.5 text-[13.5px] font-semibold text-[var(--ink)]">Loại khách hàng</legend>
        <div className="grid grid-cols-2 gap-2 rounded-2xl border border-[var(--line)] bg-[rgb(var(--tint)/0.03)] p-1">
          {[
            { b2b: false, label: "Cá nhân", icon: UserRound },
            { b2b: true, label: "Doanh nghiệp", icon: Building2 },
          ].map(({ b2b, label, icon: Icon }) => (
            <label
              key={label}
              className={cn(
                "press flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-xl text-sm font-semibold transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-[var(--plum)]",
                isB2b === b2b
                  ? "bg-[var(--carbon)] text-white shadow-xs"
                  : "text-[var(--ink-dim)] hover:text-[var(--ink)]"
              )}
            >
              <input
                type="radio"
                name="customer_type"
                className="sr-only"
                checked={isB2b === b2b}
                onChange={() => setIsB2b(b2b)}
              />
              <Icon className="size-4" aria-hidden="true" />
              {label}
            </label>
          ))}
        </div>
      </fieldset>

      {isB2b ? (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2">
          <TextField
            name="company"
            label="Tên công ty"
            autoComplete="organization"
            defaultValue={customer.company ?? ""}
            maxLength={255}
            optional
          />
          <TextField
            name="tax_id"
            label="Mã số thuế"
            inputMode="numeric"
            defaultValue={customer.tax_id ?? ""}
            maxLength={32}
            optional
            hint="Để xuất hóa đơn VAT cho đơn sỉ."
          />
        </div>
      ) : null}

      <SubmitButton pending={pending}>Lưu thay đổi</SubmitButton>
    </form>
  );
}

/* ───────────────────────────── Bảo mật ───────────────────────────── */

function PasswordPanel() {
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ tone: "error" | "success"; text: string } | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    const current = String(form.get("current") ?? "");
    const next = String(form.get("next") ?? "");
    const confirm = String(form.get("confirm") ?? "");
    if (next.length < 8) {
      setMessage({ tone: "error", text: "Mật khẩu mới cần tối thiểu 8 ký tự." });
      return;
    }
    if (next !== confirm) {
      setMessage({ tone: "error", text: "Mật khẩu nhập lại chưa khớp." });
      return;
    }
    setPending(true);
    setMessage(null);
    try {
      await auth.changePassword(current, next);
      formEl.reset();
      setMessage({ tone: "success", text: "Đã đổi mật khẩu." });
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof Error ? err.message : "Không đổi được mật khẩu." });
    } finally {
      setPending(false);
    }
  }

  return (
    <form noValidate onSubmit={handleSubmit} className="max-w-md space-y-4">
      {message ? <FormAlert tone={message.tone}>{message.text}</FormAlert> : null}
      <PasswordField name="current" label="Mật khẩu hiện tại" autoComplete="current-password" maxLength={128} required />
      <PasswordField name="next" label="Mật khẩu mới" autoComplete="new-password" maxLength={128} hint="Tối thiểu 8 ký tự." required />
      <PasswordField name="confirm" label="Nhập lại mật khẩu mới" autoComplete="new-password" maxLength={128} required />
      <SubmitButton pending={pending}>Đổi mật khẩu</SubmitButton>
    </form>
  );
}

/* ───────────────────────────── Trang ───────────────────────────── */

function KnownFact({ icon: Icon, label, value }: { icon: typeof Phone; label: string; value: string | null }) {
  return (
    <li className="flex min-w-0 items-start gap-2.5">
      <Icon className="mt-0.5 size-4 shrink-0 text-[var(--plum-bright)]" aria-hidden="true" />
      <div className="min-w-0">
        <p className="text-xs text-[var(--ink-faint)]">{label}</p>
        <p className={cn("line-clamp-2 text-sm font-medium break-words", value ? "text-[var(--ink)]" : "text-[var(--ink-faint)] italic")}>
          {value || "Chưa có — thêm ở tab Hồ sơ"}
        </p>
      </div>
    </li>
  );
}

const TAB_CLASS =
  "press relative z-10 inline-flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-full px-3 text-[13.5px] font-semibold sm:gap-2 sm:px-4 sm:text-sm whitespace-nowrap text-[var(--ink-dim)] transition-colors hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] data-[active]:text-white sm:flex-none";

type AccountTabKey = "orders" | "chats" | "profile" | "security";

function parseAccountTab(raw: string | null): AccountTabKey {
  if (raw === "chats" || raw === "profile" || raw === "security") {
    return raw;
  }
  return "orders";
}

export function AccountView() {
  const session = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const autopilot = useStoreAutopilot();

  const urlTab = searchParams.get("tab");
  const urlOrder = searchParams.get("order")?.trim().toUpperCase() || null;
  const focusedOrderCode = urlOrder ?? autopilot.focusedOrderCode;
  const syncKey = `${urlTab ?? ""}|${urlOrder ?? ""}|${autopilot.orderEventNonce}`;

  const [activeTab, setActiveTab] = useState<AccountTabKey>(() =>
    urlOrder ? "orders" : parseAccountTab(urlTab)
  );
  const [prevSyncKey, setPrevSyncKey] = useState(syncKey);

  if (syncKey !== prevSyncKey) {
    setPrevSyncKey(syncKey);
    const nextTab: AccountTabKey =
      urlOrder || autopilot.orderEventNonce > 0 ? "orders" : parseAccountTab(urlTab);
    if (activeTab !== nextTab) {
      setActiveTab(nextTab);
    }
  }

  if (session.status === "loading") {
    return (
      <div className="mx-auto max-w-6xl px-4 pt-26 pb-16 sm:px-8 sm:pt-32" aria-busy="true">
        <div className="shimmer h-44 rounded-3xl border border-[var(--line)] bg-[var(--surface)]" />
        <div className="shimmer mt-6 h-80 rounded-3xl border border-[var(--line)] bg-[var(--surface)]" />
      </div>
    );
  }

  if (session.status === "guest") {
    return (
      <div className="relative isolate mx-auto max-w-xl px-4 pt-32 pb-20 text-center sm:px-8 sm:pt-40">
        <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[480px] w-screen -translate-x-1/2" />
        <span className="mx-auto flex size-14 items-center justify-center rounded-2xl border border-[var(--plum-border)] bg-[var(--plum-soft)] text-[var(--plum)]">
          <UserRound className="size-6" aria-hidden="true" />
        </span>
        <h1 className="font-display mt-5 text-3xl font-extrabold tracking-[-0.025em] text-[var(--ink)]">
          Đăng nhập để xem tài khoản
        </h1>
        <p className="mt-2 text-[15px] text-[var(--ink-dim)]">
          Theo dõi đơn hàng, lưu địa chỉ giao hàng và để trợ lý AI nhớ anh/chị.
        </p>
        <div className="mt-7 flex flex-col justify-center gap-3 sm:flex-row">
          <Link
            href="/dang-nhap?next=%2Ftai-khoan"
            className="press inline-flex h-12 items-center justify-center gap-2 rounded-full bg-[var(--plum)] px-7 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
          >
            Đăng nhập
            <ArrowRight className="size-4" aria-hidden="true" />
          </Link>
          <Link
            href="/dang-ky?next=%2Ftai-khoan"
            className="press inline-flex h-12 items-center justify-center rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-7 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
          >
            Tạo tài khoản mới
          </Link>
        </div>
      </div>
    );
  }

  const { customer } = session;
  const memberSince = formatDate(customer.created_at);

  return (
    <div className="relative isolate mx-auto max-w-6xl px-4 pt-26 pb-16 sm:px-8 sm:pt-32">
      <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[520px] w-screen -translate-x-1/2" />

      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <section className={PANEL_CLASS} aria-labelledby="account-title">
          <div className="flex flex-wrap items-center gap-4">
            <span
              aria-hidden="true"
              className="flex size-16 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-[#ff2d95] to-[#7c5cff] font-display text-xl font-extrabold text-white shadow-[0_12px_28px_-12px_rgb(255_45_149/0.7)]"
            >
              {initialsOf(customer.name)}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[13px] font-medium text-[var(--ink-dim)]">Xin chào,</p>
              <h1
                id="account-title"
                className="font-display truncate text-2xl font-extrabold tracking-[-0.02em] text-[var(--ink)] sm:text-3xl"
              >
                {customer.name}
              </h1>
              <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-[var(--ink-dim)]">
                <span className="tabular-nums">{customer.phone}</span>
                <span className="inline-flex items-center rounded-full border border-[var(--line)] px-2 py-0.5 text-xs font-semibold">
                  {customer.customer_type === "b2b" ? "Doanh nghiệp" : "Khách cá nhân"}
                </span>
                {memberSince ? <span>Thành viên từ {memberSince}</span> : null}
              </p>
            </div>
          </div>
          <div className="mt-5 grid grid-cols-2 gap-2.5 sm:flex sm:flex-wrap">
            <Link
              href={chatHref("Gợi ý giúp mình phụ kiện hợp với máy mình đang dùng")}
              className="press inline-flex h-11 items-center justify-center gap-2 rounded-full bg-[var(--plum)] px-4 sm:px-5 text-sm font-semibold text-white shadow-[0_12px_28px_-12px_rgb(165_0_100/0.65)] hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
            >
              <Bot className="size-4" aria-hidden="true" />
              Hỏi trợ lý AI
            </Link>
            <button
              type="button"
              onClick={() => {
                auth.logout();
                router.push("/");
              }}
              className="press inline-flex h-11 items-center justify-center gap-2 rounded-full border border-[var(--line-strong)] px-4 sm:px-5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
            >
              <LogOut className="size-4" aria-hidden="true" />
              Đăng xuất
            </button>
          </div>
        </section>

        <aside
          aria-labelledby="ai-knows-title"
          className="theme-dark relative isolate overflow-hidden rounded-3xl bg-[var(--panel)] p-5 text-[var(--ink)] sm:p-7"
        >
          <AuroraBackdrop />
          <div className="relative">
            <h2 id="ai-knows-title" className="flex items-center gap-2 text-[15px] font-semibold">
              <Bot className="size-[18px] text-[var(--plum-bright)]" aria-hidden="true" />
              Trợ lý AI đã biết về anh/chị
            </h2>
            <p className="mt-1 text-[13px] text-[var(--ink-dim)]">
              Không cần nhập lại khi chat — trợ lý chỉ hỏi xác nhận trước khi tạo đơn.
            </p>
            <ul className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-3.5 sm:grid-cols-2">
              <KnownFact icon={UserRound} label="Người nhận" value={customer.name} />
              <KnownFact icon={Phone} label="Số điện thoại" value={customer.phone} />
              <KnownFact icon={MapPin} label="Địa chỉ giao hàng" value={customer.address} />
              <KnownFact icon={Package} label="Thiết bị" value={customer.device} />
            </ul>
          </div>
        </aside>
      </div>

      <Tabs.Root
        id="account-tabs"
        value={activeTab}
        onValueChange={(val) => {
          if (val === "orders" || val === "chats" || val === "profile" || val === "security") {
            setActiveTab(val);
          }
        }}
        className="mt-6 scroll-mt-24"
      >
        <Tabs.List
          aria-label="Quản lý tài khoản"
          className="relative flex w-full gap-1 overflow-x-auto rounded-full border border-[var(--line)] bg-[rgb(var(--tint)/0.05)] p-1 sm:inline-flex sm:w-auto"
        >
          <Tabs.Tab value="orders" className={TAB_CLASS}>
            <ShoppingBag className="hidden size-4 sm:block" aria-hidden="true" />
            Đơn hàng
          </Tabs.Tab>
          <Tabs.Tab value="chats" className={TAB_CLASS}>
            <MessageCircleMore className="hidden size-4 sm:block" aria-hidden="true" />
            Trò chuyện
          </Tabs.Tab>
          <Tabs.Tab value="profile" className={TAB_CLASS}>
            <UserRound className="hidden size-4 sm:block" aria-hidden="true" />
            Hồ sơ
          </Tabs.Tab>
          <Tabs.Tab value="security" className={TAB_CLASS}>
            <KeyRound className="hidden size-4 sm:block" aria-hidden="true" />
            Mật khẩu
          </Tabs.Tab>
          <Tabs.Indicator className="absolute top-1/2 left-0 z-0 h-[calc(100%-0.5rem)] w-[var(--active-tab-width)] translate-x-[var(--active-tab-left)] -translate-y-1/2 rounded-full bg-[var(--carbon)] shadow-xs transition-[translate,width] duration-200 ease-[var(--ease-out)]" />
        </Tabs.List>

        <Tabs.Panel value="orders" className={cn(PANEL_CLASS, "mt-4 focus-visible:outline-2 focus-visible:outline-[var(--plum)]")}>
          <h2 className="mb-4 text-lg font-bold text-[var(--ink)]">Đơn hàng của tôi</h2>
          <OrdersPanel
            customerId={customer.id}
            focusedOrderCode={focusedOrderCode}
            orderEventNonce={autopilot.orderEventNonce}
          />
        </Tabs.Panel>
        <Tabs.Panel value="chats" className={cn(PANEL_CLASS, "mt-4 focus-visible:outline-2 focus-visible:outline-[var(--plum)]")}>
          <h2 className="mb-4 text-lg font-bold text-[var(--ink)]">Cuộc trò chuyện của tôi</h2>
          <ChatSessionsPanel customerId={customer.id} />
        </Tabs.Panel>
        <Tabs.Panel value="profile" className={cn(PANEL_CLASS, "mt-4 focus-visible:outline-2 focus-visible:outline-[var(--plum)]")}>
          <h2 className="mb-4 text-lg font-bold text-[var(--ink)]">Thông tin cá nhân</h2>
          <ProfilePanel key={customer.id} customer={customer} />
        </Tabs.Panel>
        <Tabs.Panel value="security" className={cn(PANEL_CLASS, "mt-4 focus-visible:outline-2 focus-visible:outline-[var(--plum)]")}>
          <h2 className="mb-4 text-lg font-bold text-[var(--ink)]">Đổi mật khẩu</h2>
          <PasswordPanel />
        </Tabs.Panel>
      </Tabs.Root>
    </div>
  );
}
