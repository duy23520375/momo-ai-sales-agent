"use client";

import { useMemo, type ReactNode } from "react";
import {
  Check,
  GitBranch,
  Loader2,
  ReceiptText,
  ShieldCheck,
  ShieldX,
  Waypoints,
  X,
} from "lucide-react";

import type { ChatArtifact, ChatMessageItem, ToolChipState } from "@/lib/types";
import { cn } from "@/lib/utils";

import { PAYMENT_STATUS_META } from "./OrderCard";
import { TOOL_LABELS } from "./ToolChips";

/**
 * Ngăn "soi" Agent cho Ban giám khảo: chỉ ĐỌC dữ liệu sẵn có của phiên (tool trace, guardrail,
 * artifacts). Không có nút duyệt — duyệt AP-xxxx thuộc quyền chủ shop.
 */

type Stage = "lead" | "sale" | "care";

const STAGES: { key: Stage; label: string; share: string; hint: string }[] = [
  { key: "lead", label: "Lead", share: "20%", hint: "Hiểu nhu cầu & hồ sơ" },
  { key: "sale", label: "Sale", share: "60%", hint: "Tư vấn, báo giá, chốt đơn" },
  { key: "care", label: "Care", share: "20%", hint: "Thanh toán, bảo hành" },
];

const TOOL_STAGE: Record<string, Stage> = {
  save_customer_profile: "lead",
  search_faq: "lead",
  search_products: "sale",
  calculate_quote: "sale",
  create_order_with_qr: "sale",
  verify_payment_receipt: "care",
  verify_and_lookup_order: "care",
  upsert_support_ticket: "care",
  request_owner_approval: "care",
};

const STAGE_ORDER: Stage[] = ["lead", "sale", "care"];

const GUARD_CHECKS: { code: string; label: string }[] = [
  { code: "ungrounded_amount", label: "Số tiền lấy từ máy chủ" },
  { code: "unknown_sku", label: "Mã SKU có thật trong kho" },
  { code: "fabricated_action", label: "Không bịa đơn / phiếu / thanh toán" },
  { code: "replay_receipt", label: "Chặn biên lai dùng lại (tx_ref)" },
  { code: "ungrounded_phone", label: "SĐT do khách cung cấp" },
];

const REL_LABELS: Record<string, string> = {
  ACCESSORY_OF: "phụ kiện của",
  COMPATIBLE_WITH: "tương thích",
  RELATED: "hay mua kèm",
  REPLACES: "thay thế",
  TROUBLESHOOTS: "khắc phục",
};

const CASE_STATUS_LABELS: Record<string, string> = {
  open: "Chờ xử lý",
  pending: "Chờ duyệt",
  in_progress: "Đang xử lý",
  approved: "Đã duyệt",
  rejected: "Từ chối",
  resolved: "Đã xử lý",
  closed: "Đã đóng",
};

function statusLabel(item: IssuedCode): string {
  if (item.kind === "order") {
    return PAYMENT_STATUS_META[item.status]?.label ?? item.status;
  }
  return CASE_STATUS_LABELS[item.status] ?? item.status;
}

function stageOfTools(tools: ToolChipState[] | undefined): Stage | null {
  let latest: Stage | null = null;
  for (const tool of tools ?? []) {
    const stage = TOOL_STAGE[tool.name];
    if (stage && (!latest || STAGE_ORDER.indexOf(stage) > STAGE_ORDER.indexOf(latest))) {
      latest = stage;
    }
  }
  return latest;
}

interface IssuedCode {
  code: string;
  kind: "order" | "ticket" | "approval";
  status: string;
}

function collectCodes(artifacts: ChatArtifact[]): IssuedCode[] {
  const out = new Map<string, IssuedCode>();
  for (const art of artifacts) {
    if (art.type === "order") {
      out.set(art.order_code, { code: art.order_code, kind: "order", status: art.payment_status });
    } else if ((art.type === "qr" || art.type === "vietqr") && !out.has(art.order_code)) {
      out.set(art.order_code, {
        code: art.order_code,
        kind: "order",
        status: art.payment_status ?? "pending",
      });
    } else if (art.type === "ticket") {
      out.set(art.code, { code: art.code, kind: "ticket", status: art.status });
    } else if (art.type === "approval") {
      out.set(art.code, { code: art.code, kind: "approval", status: art.status });
    }
  }
  return [...out.values()];
}

function Section({ title, icon: Icon, children }: {
  title: string;
  icon: typeof Check;
  children: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-3.5">
      <h3 className="flex items-center gap-2 text-[13px] font-semibold text-[var(--ink)]">
        <Icon className="size-4 text-[var(--plum)]" aria-hidden="true" />
        {title}
      </h3>
      <div className="mt-2.5">{children}</div>
    </section>
  );
}

export function AiInspector({
  messages,
  onClose,
}: {
  messages: ChatMessageItem[];
  onClose: () => void;
}) {
  const data = useMemo(() => {
    const assistants = messages.filter((m) => m.role === "assistant");
    const last = [...assistants].reverse().find((m) => (m.tools?.length ?? 0) > 0 || m.guardrail);
    const visited = new Set<Stage>();
    let current: Stage | null = null;
    for (const msg of assistants) {
      const stage = stageOfTools(msg.tools);
      if (stage) {
        visited.add(stage);
        current = stage;
      }
    }
    const allArtifacts = assistants.flatMap((m) => m.artifacts ?? []);
    const lastProducts = [...allArtifacts].reverse().find((a) => a.type === "products");
    const hops =
      lastProducts?.type === "products"
        ? lastProducts.items.flatMap((item) =>
            (item.related ?? []).map((rel) => ({ from: item.sku, to: rel.sku, name: rel.name, rel: rel.rel }))
          )
        : [];
    const toolCalls = assistants.reduce((n, m) => n + (m.tools?.length ?? 0), 0);
    const retries = assistants.filter((m) => m.guardrail?.retried).length;
    return {
      last,
      visited,
      current: current ?? (messages.length > 0 ? "lead" : null),
      hops: hops.slice(0, 8),
      codes: collectCodes(allArtifacts),
      turns: assistants.length,
      toolCalls,
      retries,
    };
  }, [messages]);

  const guard = data.last?.guardrail ?? null;

  return (
    <div
      role="region"
      aria-label="AI Inspector"
      className="absolute inset-0 z-10 flex flex-col bg-[var(--paper)]"
    >
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--line)] px-3.5 py-2.5">
        <div className="min-w-0">
          <p className="text-[13px] font-semibold text-[var(--ink)]">AI Inspector</p>
          <p className="truncate text-xs text-[var(--ink-dim)]">
            {data.turns} lượt · {data.toolCalls} lần gọi tool · {data.retries} lần Guardrail tự sửa
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng AI Inspector"
          className="press tap-target flex size-9 items-center justify-center rounded-full text-[var(--ink-dim)] hover:bg-[var(--surface-warm)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3.5">
        <Section title="Hành trình 20 · 60 · 20" icon={Waypoints}>
          <ol className="grid grid-cols-3 gap-1.5">
            {STAGES.map((stage) => {
              const isCurrent = data.current === stage.key;
              const done = data.visited.has(stage.key);
              return (
                <li
                  key={stage.key}
                  aria-current={isCurrent ? "step" : undefined}
                  className={cn(
                    "rounded-xl border p-2",
                    isCurrent
                      ? "border-[var(--plum)] bg-[var(--plum-soft)]"
                      : done
                        ? "border-[var(--line-strong)] bg-[var(--surface-warm)]"
                        : "border-dashed border-[var(--line-strong)]"
                  )}
                >
                  <p className="flex items-center justify-between text-xs font-semibold text-[var(--ink)]">
                    {stage.label}
                    <span className="font-mono text-[var(--ink-faint)]">{stage.share}</span>
                  </p>
                  <p className="mt-0.5 text-xs leading-snug text-[var(--ink-dim)]">{stage.hint}</p>
                </li>
              );
            })}
          </ol>
        </Section>

        <Section title="Lượt gần nhất" icon={Check}>
          {data.last?.tools?.length ? (
            <ul className="space-y-1.5">
              {data.last.tools.map((tool, idx) => (
                <li key={`${tool.name}-${idx}`} className="flex items-start gap-2 text-xs">
                  {tool.status === "running" ? (
                    <Loader2 className="mt-px size-3.5 shrink-0 animate-spin text-[var(--plum)]" aria-label="Đang chạy" />
                  ) : tool.status === "error" ? (
                    <X className="mt-px size-3.5 shrink-0 text-[var(--destructive)]" aria-label="Lỗi" />
                  ) : (
                    <Check className="mt-px size-3.5 shrink-0 text-[var(--success)]" aria-label="Xong" />
                  )}
                  <span className="min-w-0 text-[var(--ink-dim)]">
                    <span className="font-semibold text-[var(--ink)]">{TOOL_LABELS[tool.name] ?? tool.name}</span>
                    <span translate="no" className="ml-1 font-mono text-[var(--ink-faint)]">
                      {tool.name}
                    </span>
                    {tool.summary ? <span className="block">{tool.summary}</span> : null}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-[var(--ink-dim)]">Chưa có lượt nào gọi tool. Hỏi trợ lý một câu để xem.</p>
          )}
        </Section>

        <Section title="Guardrails" icon={guard && !guard.passed ? ShieldX : ShieldCheck}>
          {guard ? (
            <ul className="space-y-1.5">
              {GUARD_CHECKS.map((check) => {
                const failed = guard.violations.includes(check.code);
                return (
                  <li key={check.code} className="flex items-center justify-between gap-2 text-xs">
                    <span className="text-[var(--ink-dim)]">{check.label}</span>
                    <span
                      className={cn(
                        "shrink-0 font-semibold",
                        failed ? "text-[var(--destructive)]" : "text-[var(--success)]"
                      )}
                    >
                      {failed ? "Chặn" : "Đạt"}
                    </span>
                  </li>
                );
              })}
              {guard.retried ? (
                <li className="text-xs text-[var(--ink-dim)]">
                  Câu trả lời đầu bị chặn, Agent đã tự sửa và trả lời lại.
                </li>
              ) : null}
            </ul>
          ) : (
            <p className="text-xs text-[var(--ink-dim)]">Chưa có kết quả kiểm duyệt.</p>
          )}
        </Section>

        <Section title="GraphRAG 1-hop" icon={GitBranch}>
          {data.hops.length ? (
            <ul className="space-y-1.5">
              {data.hops.map((hop) => (
                <li key={`${hop.from}-${hop.to}`} className="text-xs text-[var(--ink-dim)]">
                  <span translate="no" className="font-mono font-semibold text-[var(--ink)]">{hop.from}</span>
                  <span className="mx-1.5">→ {REL_LABELS[hop.rel ?? ""] ?? "liên quan"} →</span>
                  <span translate="no" className="font-mono font-semibold text-[var(--plum)]">{hop.to}</span>
                  <span className="block truncate">{hop.name}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-[var(--ink-dim)]">Chưa có cạnh kb_edges nào trong kết quả tìm kiếm.</p>
          )}
        </Section>

        <Section title="Mã hệ thống đã phát" icon={ReceiptText}>
          {data.codes.length ? (
            <ul className="space-y-1.5">
              {data.codes.map((item) => (
                <li key={item.code} className="flex items-center justify-between gap-2 text-xs">
                  <span translate="no" className="font-mono font-semibold text-[var(--ink)]">{item.code}</span>
                  <span className="text-[var(--ink-dim)]">{statusLabel(item)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-[var(--ink-dim)]">Chưa phát sinh mã đơn DH-, phiếu BH- hay AP-.</p>
          )}
          <p className="mt-2.5 text-xs leading-relaxed text-[var(--ink-faint)]">
            Phiếu AP- chờ chủ shop duyệt trong hàng đợi quản trị, không duyệt từ khung chat.
          </p>
        </Section>
      </div>
    </div>
  );
}
