import type {
  ApprovalArtifact,
  ChatArtifact,
  ChatHistoryMessageOut,
  ChatMessageItem,
  OrderArtifact,
  OrderPaymentStatusResponse,
  QrArtifact,
} from "./types";

export function isPendingApproval(artifact: ChatArtifact): boolean {
  return artifact.type === "approval" && ["pending", "open"].includes(artifact.status);
}

function isQr(artifact: ChatArtifact): artifact is QrArtifact {
  return artifact.type === "qr" || artifact.type === "vietqr";
}

function isOrder(artifact: ChatArtifact): artifact is OrderArtifact {
  return artifact.type === "order";
}

export function getApprovedCheckoutUpdates(messages: ChatMessageItem[]) {
  const approvedOrders = new Set<string>();
  const updates = new Map<string, OrderArtifact>();
  for (let index = messages.length - 1; index >= 0; index--) {
    const message = messages[index];
    if (message.role !== "assistant") continue;
    const artifacts = message.artifacts ?? [];
    if (message.tools?.some((tool) => tool.name === "create_order_with_qr" && tool.status === "done")) {
      const order = artifacts.find(isOrder);
      if (order && approvedOrders.has(order.order_code) && (order.discount ?? 0) > 0) {
        updates.set(message.id, order);
      }
    }
    for (const artifact of artifacts) {
      if (
        artifact.type === "approval" &&
        artifact.approval_kind === "b2b_discount" &&
        artifact.status === "approved" &&
        artifact.order_code
      ) {
        approvedOrders.add(artifact.order_code);
      }
    }
  }
  return updates;
}

/** Nối các tin bot chủ động gửi (sau khi chủ shop quyết định) mà khung chat chưa có. */
export function appendProactiveMessages(
  messages: ChatMessageItem[],
  history: ChatHistoryMessageOut[]
): ChatMessageItem[] {
  const known = new Set(messages.map((m) => m.id));
  const fresh = history.filter(
    (m) => m.role === "assistant" && m.proactive === true && !known.has(m.id)
  );
  if (fresh.length === 0) return messages;
  return [
    ...messages,
    ...fresh.map((m) => ({
      id: m.id,
      role: "assistant" as const,
      text: m.text,
      tools: [],
      guardrail: null,
      artifacts: m.artifacts,
      error: null,
      proactive: true,
    })),
  ];
}

export function mergeApprovalUpdates(
  messages: ChatMessageItem[],
  history: ChatHistoryMessageOut[]
): ChatMessageItem[] {
  const decisions = new Map<string, { approval: ApprovalArtifact; qr?: QrArtifact }>();
  const latestOrders = new Map<string, OrderArtifact>();
  for (const message of history) {
    if (message.role !== "assistant") continue;
    const qrByApproval = new Map(
      message.artifacts.filter(isQr).map((qr) => [qr.approval_code, qr])
    );
    for (const artifact of message.artifacts) {
      if (isOrder(artifact) && artifact.order_code) {
        latestOrders.set(artifact.order_code, artifact);
        continue;
      }
      if (artifact.type !== "approval" || !["approved", "rejected"].includes(artifact.status)) {
        continue;
      }
      const qr = qrByApproval.get(artifact.code) ?? decisions.get(artifact.code)?.qr;
      decisions.set(artifact.code, {
        approval: artifact,
        qr: artifact.status === "approved" && qr?.order_code === artifact.order_code ? qr : undefined,
      });
    }
  }

  const destinations = new Map<string, { index: number; qr: QrArtifact }>();
  const existing = new Map<string, { index: number; approvalCode?: string | null }[]>();
  for (const [index, message] of messages.entries()) {
    for (const artifact of message.artifacts ?? []) {
      if (isQr(artifact)) {
        const locations = existing.get(artifact.order_code) ?? [];
        locations.push({ index, approvalCode: artifact.approval_code });
        existing.set(artifact.order_code, locations);
      } else if (artifact.type === "approval") {
        const decision = decisions.get(artifact.code);
        if (decision?.qr && (isPendingApproval(artifact) || artifact.status === "approved")) {
          destinations.set(decision.qr.order_code, { index, qr: decision.qr });
        }
      }
    }
  }
  for (const [code, { index, qr }] of destinations) {
    const locations = existing.get(code) ?? [];
    if (locations.length === 1 && locations[0].index === index &&
        locations[0].approvalCode === qr.approval_code) {
      destinations.delete(code);
    }
  }

  let changed = false;
  const updated = messages.map((message, index) => {
    const original = message.artifacts ?? [];
    const artifacts = original.flatMap((artifact): ChatArtifact[] => {
      if (isQr(artifact)) {
        if (destinations.has(artifact.order_code)) return [];
        const live = latestOrders.get(artifact.order_code);
        if (
          !live ||
          (artifact.order_status === live.order_status &&
            artifact.payment_status === live.payment_status)
        ) {
          return [artifact];
        }
        return [
          {
            ...artifact,
            order_status: live.order_status,
            payment_status: live.payment_status,
          },
        ];
      }
      if (isOrder(artifact)) {
        const live = latestOrders.get(artifact.order_code);
        if (!live) return [artifact];
        const nextTotal = live.total ?? artifact.total;
        const nextDiscount = live.discount ?? artifact.discount;
        if (
          artifact.order_status === live.order_status &&
          artifact.payment_status === live.payment_status &&
          artifact.total === nextTotal &&
          artifact.discount === nextDiscount
        ) {
          return [artifact];
        }
        return [
          {
            ...artifact,
            order_status: live.order_status,
            payment_status: live.payment_status,
            total: nextTotal,
            discount: nextDiscount,
          },
        ];
      }
      if (artifact.type !== "approval") return [artifact];
      const decision = decisions.get(artifact.code)?.approval;
      if (!decision || (!isPendingApproval(artifact) && artifact.status !== decision.status)) {
        return [artifact];
      }
      const { status, order_code, approved_discount_pct, customer_message } = decision;
      if (status === artifact.status && order_code === artifact.order_code &&
          approved_discount_pct === artifact.approved_discount_pct &&
          customer_message === artifact.customer_message) {
        return [artifact];
      }
      return [{ ...artifact, status, order_code, approved_discount_pct, customer_message }];
    });
    for (const dest of destinations.values()) {
      if (dest.index === index) artifacts.push(dest.qr);
    }
    if (artifacts.length === original.length && artifacts.every((art, i) => art === original[i])) {
      return message;
    }
    changed = true;
    return { ...message, artifacts };
  });
  return changed ? updated : messages;
}

export type OrderStatusPatch = Pick<
  OrderPaymentStatusResponse,
  "order_code" | "payment_status" | "order_status"
> &
  Partial<Pick<OrderPaymentStatusResponse, "allow_simulation" | "total" | "discount">>;

/** Cập nhật trạng thái thanh toán/tổng tiền vào các thẻ `order` và `qr` của cùng mã đơn. */
export function applyOrderStatusToMessages(
  messages: ChatMessageItem[],
  update: OrderStatusPatch
): { messages: ChatMessageItem[]; changed: boolean } {
  const { order_code, payment_status, order_status, allow_simulation, total, discount } = update;
  let changed = false;
  const next = messages.map((msg) => {
    if (!msg.artifacts?.length) {
      return msg;
    }
    let msgChanged = false;
    const nextArts: ChatArtifact[] = msg.artifacts.map((art) => {
      if ((art.type === "order" || isQr(art)) && art.order_code === order_code) {
        if (art.type === "order") {
          const nextTotal = total ?? art.total;
          const nextDiscount = discount ?? art.discount;
          if (
            art.payment_status !== payment_status ||
            art.order_status !== order_status ||
            art.total !== nextTotal ||
            art.discount !== nextDiscount
          ) {
            msgChanged = true;
            return { ...art, payment_status, order_status, total: nextTotal, discount: nextDiscount };
          }
        } else {
          const nextSim = allow_simulation ?? art.allow_simulation ?? null;
          const nextAmount = total ?? art.amount;
          if (
            art.payment_status !== payment_status ||
            art.order_status !== order_status ||
            (art.allow_simulation ?? null) !== nextSim ||
            art.amount !== nextAmount
          ) {
            let url = art.url;
            if (art.amount !== nextAmount) {
              try {
                const updatedQr = new URL(url);
                updatedQr.searchParams.set("amount", String(nextAmount));
                url = updatedQr.href;
              } catch {
                // QrBlock already hides malformed QR URLs.
              }
            }
            msgChanged = true;
            return {
              ...art,
              payment_status,
              order_status,
              allow_simulation: nextSim,
              amount: nextAmount,
              url,
            };
          }
        }
      }
      return art;
    });
    if (!msgChanged) {
      return msg;
    }
    changed = true;
    return { ...msg, artifacts: nextArts };
  });
  return changed ? { messages: next, changed: true } : { messages, changed: false };
}

function firstOrderCodeOf(artifacts: ChatArtifact[] | undefined): string | null {
  for (const art of artifacts ?? []) {
    if (
      (art.type === "order" ||
        isQr(art) ||
        (art.type === "approval" && ["approved", "rejected"].includes(art.status))) &&
      art.order_code?.trim()
    ) {
      return art.order_code.trim().toUpperCase();
    }
  }
  return null;
}

/**
 * Phát hiện lượt poll `/history` vừa nhận quyết định duyệt phiếu hoặc tin chủ động liên quan đơn hàng
 * để cửa hàng (`/tai-khoan`) tự làm mới danh sách đơn theo thời gian thực.
 */
export function detectApprovalOrderActivity(
  prevMessages: ChatMessageItem[],
  nextMessages: ChatMessageItem[],
  history: ChatHistoryMessageOut[]
): { changed: boolean; orderCode: string | null } {
  if (prevMessages === nextMessages) {
    return { changed: false, orderCode: null };
  }
  const prevById = new Map(prevMessages.map((m) => [m.id, m]));
  for (let i = nextMessages.length - 1; i >= 0; i -= 1) {
    const nextMsg = nextMessages[i];
    const prevMsg = prevById.get(nextMsg.id);
    if (!prevMsg || prevMsg !== nextMsg) {
      const code = firstOrderCodeOf(nextMsg.artifacts);
      if (code) {
        return { changed: true, orderCode: code };
      }
    }
  }
  for (let i = history.length - 1; i >= 0; i -= 1) {
    const histMsg = history[i];
    if (histMsg.proactive && !prevById.has(histMsg.id)) {
      const code = firstOrderCodeOf(histMsg.artifacts);
      if (code) {
        return { changed: true, orderCode: code };
      }
    }
  }
  return { changed: false, orderCode: null };
}
