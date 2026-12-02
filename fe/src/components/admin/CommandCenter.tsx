"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Tabs } from "@base-ui/react/tabs";
import {
  Activity,
  ArrowLeft,
  BarChart3,
  Boxes,
  Columns2,
  Cpu,
  LogOut,
  MessageSquare,
  ReceiptText,
  RefreshCw,
  ShieldCheck,
  ShoppingBag,
} from "lucide-react";

import { AuroraBackdrop } from "@/components/store/effects";
import { Logo } from "@/components/store/SiteHeader";
import { ThemeToggle } from "@/components/store/ThemeToggle";
import { ownerAdmin, useOwnerAuth } from "@/lib/admin";
import { formatVnd } from "@/lib/catalog";
import type {
  AdminApprovalItem,
  AdminInventoryItem,
  AdminOrderItem,
  AdminOverview,
  AdminTraceSession,
  AdminWarrantyTicket,
} from "@/lib/types";
import { cn } from "@/lib/utils";

import { AdminAssistant } from "./AdminAssistant";
import { ApprovalsDesk } from "./ApprovalsDesk";
import { InventoryCareDesk } from "./InventoryCareDesk";
import { OrdersLedger } from "./OrdersLedger";
import { OwnerGate } from "./OwnerGate";
import { SplitArenaPane } from "./SplitArenaPane";
import { TracesXRay } from "./TracesXRay";

type AdminTab = "approvals" | "traces" | "orders" | "inventory" | "assistant";

const TAB_CLASS =
  "press relative z-10 inline-flex min-h-11 items-center justify-center gap-1.5 rounded-xl px-3 text-[12.5px] font-semibold whitespace-nowrap text-[var(--ink-dim)] transition-colors hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)] data-[active]:bg-[var(--carbon)] data-[active]:text-white data-[active]:shadow-xs lg:rounded-full lg:px-3.5 lg:text-[13px]";

export function CommandCenter() {
  const session = useOwnerAuth();
  const [activeTab, setActiveTab] = useState<AdminTab>("approvals");
  const [splitMode, setSplitMode] = useState(false);

  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [approvals, setApprovals] = useState<AdminApprovalItem[]>([]);
  const [approvalStatusFilter, setApprovalStatusFilter] = useState<string>("pending");
  const [orders, setOrders] = useState<AdminOrderItem[]>([]);
  const [orderPaymentFilter, setOrderPaymentFilter] = useState<string>("");
  const [orderQuery, setOrderQuery] = useState<string>("");
  const [inventory, setInventory] = useState<AdminInventoryItem[]>([]);
  const [invCounts, setInvCounts] = useState({ out: 0, low: 0 });
  const [stockFilter, setStockFilter] = useState<"all" | "alert" | "out_of_stock" | "low_stock">(
    "all"
  );
  const [stockQuery, setStockQuery] = useState<string>("");
  const [warrantyTickets, setWarrantyTickets] = useState<AdminWarrantyTicket[]>([]);
  const [traces, setTraces] = useState<AdminTraceSession[]>([]);
  const [onlyFlaggedTraces, setOnlyFlaggedTraces] = useState(false);
  const [focusTraceKeyword, setFocusTraceKeyword] = useState<string | null>(null);
  const [focusApprovalOrderCode, setFocusApprovalOrderCode] = useState<string | null>(null);

  const [refreshTick, setRefreshTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const syncActiveView = useCallback(
    async (signal?: AbortSignal) => {
      if (session.status !== "authed") {
        return;
      }
      const ovPromise = ownerAdmin.fetchOverview(signal);

      if (activeTab === "approvals") {
        const [ov, ap] = await Promise.all([
          ovPromise,
          ownerAdmin.fetchApprovals({ status: approvalStatusFilter || undefined, limit: 40 }, signal),
        ]);
        if (!signal?.aborted) {
          setOverview(ov);
          setApprovals(ap.items);
          setLoadError(null);
        }
        return;
      }

      if (activeTab === "orders") {
        const [ov, ord] = await Promise.all([
          ovPromise,
          ownerAdmin.fetchOrders(
            { paymentStatus: orderPaymentFilter || undefined, q: orderQuery, limit: 40 },
            signal
          ),
        ]);
        if (!signal?.aborted) {
          setOverview(ov);
          setOrders(ord.items);
          setLoadError(null);
        }
        return;
      }

      if (activeTab === "inventory") {
        const [ov, inv, tkt] = await Promise.all([
          ovPromise,
          ownerAdmin.fetchInventory({ stockFilter, q: stockQuery }, signal),
          ownerAdmin.fetchWarrantyTickets(undefined, signal),
        ]);
        if (!signal?.aborted) {
          setOverview(ov);
          setInventory(inv.items);
          setInvCounts({ out: inv.out_of_stock_count, low: inv.low_stock_count });
          setWarrantyTickets(tkt.items);
          setLoadError(null);
        }
        return;
      }

      if (activeTab === "traces") {
        const [ov, tr] = await Promise.all([
          ovPromise,
          ownerAdmin.fetchTraces(
            { onlyFlagged: onlyFlaggedTraces, limit: focusTraceKeyword ? 50 : 20 },
            signal
          ),
        ]);
        if (!signal?.aborted) {
          setOverview(ov);
          setTraces(tr.items);
          setLoadError(null);
        }
        return;
      }

      const ov = await ovPromise;
      if (!signal?.aborted) {
        setOverview(ov);
        setLoadError(null);
      }
    },
    [
      session.status,
      activeTab,
      approvalStatusFilter,
      orderPaymentFilter,
      orderQuery,
      stockFilter,
      stockQuery,
      onlyFlaggedTraces,
      focusTraceKeyword,
    ]
  );

  useEffect(() => {
    if (session.status !== "authed") {
      return;
    }
    const controller = new AbortController();
    let inFlight = false;
    const runSync = () => {
      if (inFlight || controller.signal.aborted) {
        return;
      }
      inFlight = true;
      syncActiveView(controller.signal)
        .catch((err: unknown) => {
          if (!controller.signal.aborted) {
            setLoadError(err instanceof Error ? err.message : "Không đồng bộ được dữ liệu.");
          }
        })
        .finally(() => {
          inFlight = false;
        });
    };

    runSync();
    const intervalId = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        runSync();
      }
    }, 5000);
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        runSync();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      controller.abort();
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [session.status, syncActiveView, refreshTick]);

  async function handleManualRefresh() {
    setRefreshing(true);
    try {
      await syncActiveView();
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Không đồng bộ được dữ liệu.");
    } finally {
      setRefreshing(false);
      setRefreshTick((n) => n + 1);
    }
  }

  if (session.status === "loading") {
    return (
      <div className="mx-auto max-w-7xl space-y-4 px-4 py-8 sm:px-8" aria-busy="true">
        <div className="shimmer h-16 rounded-3xl border border-[var(--line)] bg-[var(--surface)]" />
        <div className="shimmer h-28 rounded-3xl border border-[var(--line)] bg-[var(--surface)]" />
        <div className="shimmer h-96 rounded-3xl border border-[var(--line)] bg-[var(--surface)]" />
      </div>
    );
  }

  if (session.status === "guest") {
    return <OwnerGate />;
  }

  const guardTotal =
    (overview?.guardrail_passed_count ?? 0) + (overview?.guardrail_blocked_count ?? 0);

  return (
    <div className="relative isolate pb-16">
      <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[480px] w-screen -translate-x-1/2" />

      {/* Thanh điều hành trên cùng */}
      <header className="sticky top-0 z-40 border-b border-[var(--line)] bg-[var(--paper)]/90 px-3 py-2.5 backdrop-blur-xl sm:px-8 sm:py-3">
        <div className="mx-auto flex max-w-[1600px] items-center justify-between gap-2 sm:gap-3">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <Link
              href="/"
              aria-label="Về cửa hàng TechDesk"
              className="press flex size-11 shrink-0 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:size-9"
            >
              <ArrowLeft className="size-4" aria-hidden="true" />
            </Link>
            <span className="hidden shrink-0 lg:inline-flex">
              <Logo compact />
            </span>
            <div className="min-w-0 overflow-hidden lg:border-l lg:border-[var(--line-strong)] lg:pl-3">
              <div className="flex items-center gap-2">
                <h1 className="font-display truncate text-sm font-bold tracking-tight sm:text-base">
                  Bàn điều hành
                </h1>
                <span
                  aria-label="Hệ thống đang trực tiếp"
                  className="size-2 shrink-0 rounded-full bg-emerald-500 sm:hidden"
                />
                <span className="hidden shrink-0 items-center gap-1 whitespace-nowrap rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-800 sm:inline-flex">
                  <span className="size-1.5 rounded-full bg-emerald-500" />
                  <span className="xl:hidden">Trực tiếp</span>
                  <span className="hidden xl:inline">
                    Trực tiếp · AI: {overview?.system.llm_mode ?? "auto"}
                  </span>
                </span>
              </div>
              <p className="hidden truncate text-xs text-[var(--ink-dim)] sm:block">
                {session.owner.name}
                <span className="hidden md:inline">
                  {" "}
                  ({session.owner.auth_mode === "demo" ? "Phiên dùng thử" : session.owner.username})
                </span>
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <Link
              href="/chat"
              aria-label="Mở chat khách"
              className="press hidden min-h-9 items-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)] sm:inline-flex lg:hidden"
            >
              <MessageSquare className="size-3.5 text-[var(--plum-bright)]" aria-hidden="true" />
              <span>Chat khách</span>
            </Link>

            <button
              type="button"
              aria-pressed={splitMode}
              onClick={() => setSplitMode((v) => !v)}
              className={cn(
                "press hidden h-9 items-center gap-1.5 rounded-full border px-3.5 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-[var(--plum)] lg:inline-flex",
                splitMode
                  ? "border-[var(--plum)] bg-[var(--plum)] text-white"
                  : "border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--plum)]"
              )}
            >
              <Columns2 className="size-3.5" aria-hidden="true" />
              {splitMode ? "Đang bật Xem Đôi" : "Xem Đôi: Khách ↔ Chủ shop"}
            </button>

            <button
              type="button"
              onClick={() => void handleManualRefresh()}
              aria-label="Làm mới dữ liệu"
              className="press hidden size-9 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink-dim)] hover:border-[var(--line-strong)] hover:text-[var(--ink)] sm:flex"
            >
              <RefreshCw
                className={cn("size-4", refreshing && "animate-spin")}
                aria-hidden="true"
              />
            </button>

            <ThemeToggle className="size-11 sm:size-9" />

            <button
              type="button"
              onClick={() => ownerAdmin.logout()}
              className="press inline-flex min-h-11 items-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum-bright)] sm:min-h-9"
            >
              <LogOut className="size-3.5" aria-hidden="true" />
              <span className="sm:hidden">Thoát</span>
              <span className="hidden sm:inline">Đăng xuất</span>
            </button>
          </div>
        </div>
      </header>

      <div
        className={cn(
          "mx-auto max-w-[1600px] px-4 pt-5 sm:px-8 sm:pt-6",
          splitMode &&
            "grid grid-cols-1 gap-6 lg:grid-cols-[440px_minmax(0,1fr)] lg:items-start"
        )}
      >
        {splitMode ? <SplitArenaPane /> : null}

        <main className="min-w-0 space-y-5">
          {/* Thanh hành động nhanh trên mobile để header 375px luôn thoáng */}
          <div className="flex items-center justify-between gap-2 sm:hidden">
            <Link
              href="/chat"
              className="press inline-flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--ink)] hover:border-[var(--plum)]"
            >
              <MessageSquare className="size-3.5 text-[var(--plum-bright)]" aria-hidden="true" />
              Mở chat khách hàng
            </Link>
            <button
              type="button"
              onClick={() => void handleManualRefresh()}
              className="press inline-flex min-h-11 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3.5 text-xs font-semibold text-[var(--ink-dim)] hover:text-[var(--ink)]"
            >
              <RefreshCw
                className={cn("size-3.5", refreshing && "animate-spin")}
                aria-hidden="true"
              />
              Làm mới
            </button>
          </div>

          {loadError ? (
            <div
              role="alert"
              className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700"
            >
              {loadError}
            </div>
          ) : null}

          {/* 4 Thước đo vận hành (100% Backend VND + counts) */}
          <section
            aria-label="Nhịp vận hành cửa hàng"
            className={cn(
              "grid grid-cols-2 gap-2.5 sm:gap-3",
              !splitMode && "xl:grid-cols-4"
            )}
          >
            <button
              type="button"
              onClick={() => setActiveTab("approvals")}
              className="press edge-glow rounded-2xl bg-[var(--surface)] p-3.5 text-left transition-colors hover:border-[var(--plum)] sm:p-4"
            >
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[var(--ink-dim)]">
                <span className="truncate">Ca chờ duyệt</span>
                <ShieldCheck className="size-4 shrink-0 text-[var(--plum-bright)]" aria-hidden="true" />
              </div>
              <p className="font-display mt-1.5 truncate text-[17px] leading-tight font-extrabold tracking-tight text-[var(--ink)] tabular-nums sm:mt-2 sm:text-2xl">
                {overview?.pending_approvals_count ?? 0} phiếu
              </p>
              <p className="mt-1 line-clamp-1 text-xs text-[var(--ink-dim)] tabular-nums">
                {overview?.pending_b2b_count ?? 0} sỉ · {overview?.pending_receipt_count ?? 0} bill ·{" "}
                {overview?.pending_refund_count ?? 0} hoàn tiền
                {overview && overview.unmatched_transfers_count > 0
                  ? ` · ${overview.unmatched_transfers_count} SePay chờ gán`
                  : ""}
              </p>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("orders")}
              className="press edge-glow rounded-2xl bg-[var(--surface)] p-3.5 text-left transition-colors hover:border-[var(--plum)] sm:p-4"
            >
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[var(--ink-dim)]">
                <span className="truncate">Doanh thu đã thu</span>
                <ReceiptText className="size-4 shrink-0 text-[var(--success)]" aria-hidden="true" />
              </div>
              <p className="font-display mt-1.5 truncate text-[17px] leading-tight font-extrabold tracking-tight text-[var(--ink)] tabular-nums sm:mt-2 sm:text-2xl">
                {formatVnd(overview?.paid_revenue_vnd ?? 0)}
              </p>
              <p className="mt-1 line-clamp-1 text-xs text-[var(--ink-dim)] tabular-nums">
                {overview?.paid_orders_count ?? 0}/{overview?.orders_total_count ?? 0} đơn
                {overview && overview.pending_revenue_vnd > 0
                  ? ` · +${formatVnd(overview.pending_revenue_vnd)} chờ TT`
                  : ""}
                {overview && overview.review_required_orders_count > 0
                  ? ` · ${overview.review_required_orders_count} rà soát`
                  : ""}
              </p>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("inventory")}
              className="press edge-glow rounded-2xl bg-[var(--surface)] p-3.5 text-left transition-colors hover:border-[var(--plum)] sm:p-4"
            >
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[var(--ink-dim)]">
                <span className="truncate">Kho &amp; Hậu mãi</span>
                <Boxes className="size-4 shrink-0 text-[var(--warning)]" aria-hidden="true" />
              </div>
              <p className="font-display mt-1.5 truncate text-[17px] leading-tight font-extrabold tracking-tight text-[var(--ink)] tabular-nums sm:mt-2 sm:text-2xl">
                {overview?.out_of_stock_count ?? 0} hết · {overview?.low_stock_count ?? 0} ít
              </p>
              <p className="mt-1 line-clamp-1 text-xs text-[var(--ink-dim)] tabular-nums">
                {overview?.open_warranty_count ?? 0} phiếu bảo hành mở
              </p>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("traces")}
              className="press edge-glow rounded-2xl bg-[var(--surface)] p-3.5 text-left transition-colors hover:border-[var(--plum)] sm:p-4"
            >
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[var(--ink-dim)]">
                <span className="truncate sm:hidden">5 Guardrails</span>
                <span className="hidden truncate sm:inline">5 Khiên Guardrails</span>
                <Activity className="size-4 shrink-0 text-[var(--plum-bright)]" aria-hidden="true" />
              </div>
              <p className="font-display mt-1.5 truncate text-[17px] leading-tight font-extrabold tracking-tight text-[var(--ink)] tabular-nums sm:mt-2 sm:text-2xl">
                {guardTotal > 0
                  ? `${overview?.guardrail_passed_count ?? 0}/${guardTotal} đạt`
                  : "Chưa có lượt"}
              </p>
              <p className="mt-1 line-clamp-1 text-xs text-[var(--ink-dim)] tabular-nums">
                {guardTotal > 0
                  ? `${overview?.guardrail_retried_count ?? 0} tự sửa · ${overview?.avg_latency_ms ?? 0}ms TB`
                  : "Mở chat để xem trace"}
              </p>
            </button>
          </section>

          {/* Khung Tab Điều hành */}
          <Tabs.Root value={activeTab} onValueChange={(v) => setActiveTab(v as AdminTab)}>
            <Tabs.List
              aria-label="Khu vực quản trị"
              className="relative grid w-full grid-cols-2 gap-1 rounded-2xl border border-[var(--line)] bg-[rgb(var(--tint)/0.05)] p-1 sm:grid-cols-3 lg:inline-flex lg:w-auto lg:max-w-full lg:flex-wrap lg:rounded-full"
            >
              <Tabs.Tab value="approvals" className={TAB_CLASS}>
                <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
                Duyệt ngoại lệ ({overview?.pending_approvals_count ?? 0})
              </Tabs.Tab>
              <Tabs.Tab value="traces" className={TAB_CLASS}>
                <Cpu className="size-4 shrink-0" aria-hidden="true" />
                X-Ray AI ({overview?.sessions_total_count ?? 0})
              </Tabs.Tab>
              <Tabs.Tab value="orders" className={TAB_CLASS}>
                <ShoppingBag className="size-4 shrink-0" aria-hidden="true" />
                Đơn hàng ({overview?.orders_total_count ?? 0})
              </Tabs.Tab>
              <Tabs.Tab value="inventory" className={TAB_CLASS}>
                <Boxes className="size-4 shrink-0" aria-hidden="true" />
                Kho &amp; Bảo hành
              </Tabs.Tab>
              <Tabs.Tab
                value="assistant"
                className={cn(TAB_CLASS, "col-span-2 sm:col-span-2 lg:col-span-1")}
              >
                <BarChart3 className="size-4 shrink-0" aria-hidden="true" />
                Trợ lý số liệu
              </Tabs.Tab>
            </Tabs.List>

            <Tabs.Panel value="approvals" className="mt-4 focus-visible:outline-none">
              <ApprovalsDesk
                items={approvals}
                statusFilter={approvalStatusFilter}
                onStatusFilterChange={setApprovalStatusFilter}
                onRefresh={syncActiveView}
                compactLayout={splitMode}
                focusOrderCode={focusApprovalOrderCode}
                onInspectTrace={(kw) => {
                  setOnlyFlaggedTraces(false);
                  setFocusTraceKeyword(kw);
                  setActiveTab("traces");
                }}
                onInspectOrder={(code) => {
                  setOrderPaymentFilter("");
                  setOrderQuery(code);
                  setActiveTab("orders");
                }}
              />
            </Tabs.Panel>

            <Tabs.Panel value="traces" className="mt-4 focus-visible:outline-none">
              <TracesXRay
                key={focusTraceKeyword ?? "all"}
                sessions={traces}
                onlyFlagged={onlyFlaggedTraces}
                onOnlyFlaggedChange={setOnlyFlaggedTraces}
                compactLayout={splitMode}
                focusKeyword={focusTraceKeyword}
                onEnableSplit={!splitMode ? () => setSplitMode(true) : undefined}
              />
            </Tabs.Panel>

            <Tabs.Panel value="orders" className="mt-4 focus-visible:outline-none">
              <OrdersLedger
                items={orders}
                paymentFilter={orderPaymentFilter}
                onPaymentFilterChange={setOrderPaymentFilter}
                query={orderQuery}
                onQueryChange={setOrderQuery}
                onJumpToApprovals={(code) => {
                  setApprovalStatusFilter("pending");
                  setFocusApprovalOrderCode(code);
                  setActiveTab("approvals");
                }}
              />
            </Tabs.Panel>

            <Tabs.Panel value="inventory" className="mt-4 focus-visible:outline-none">
              <InventoryCareDesk
                inventory={inventory}
                outOfStockCount={invCounts.out}
                lowStockCount={invCounts.low}
                stockFilter={stockFilter}
                onStockFilterChange={setStockFilter}
                stockQuery={stockQuery}
                onStockQueryChange={setStockQuery}
                tickets={warrantyTickets}
                onRefresh={syncActiveView}
                compactLayout={splitMode}
                onInspectOrder={(code) => {
                  setOrderPaymentFilter("");
                  setOrderQuery(code);
                  setActiveTab("orders");
                }}
              />
            </Tabs.Panel>

            <Tabs.Panel value="assistant" keepMounted className="mt-4 focus-visible:outline-none">
              <AdminAssistant active={activeTab === "assistant"} />
            </Tabs.Panel>
          </Tabs.Root>
        </main>
      </div>
    </div>
  );
}
