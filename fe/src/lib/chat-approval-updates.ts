import type {
  ApprovalArtifact,
  ChatArtifact,
  ChatHistoryMessageOut,
  ChatMessageItem,
  QrArtifact,
} from "./types";

export function isPendingApproval(artifact: ChatArtifact): boolean {
  return artifact.type === "approval" && ["pending", "open"].includes(artifact.status);
}

function isQr(artifact: ChatArtifact): artifact is QrArtifact {
  return artifact.type === "qr" || artifact.type === "vietqr";
}

export function mergeApprovalUpdates(
  messages: ChatMessageItem[],
  history: ChatHistoryMessageOut[]
): ChatMessageItem[] {
  const decisions = new Map<string, { approval: ApprovalArtifact; qr?: QrArtifact }>();
  for (const message of history) {
    if (message.role !== "assistant") continue;
    const qrByApproval = new Map(
      message.artifacts.filter(isQr).map((qr) => [qr.approval_code, qr])
    );
    for (const artifact of message.artifacts) {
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
      if (isQr(artifact) && destinations.has(artifact.order_code)) return [];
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
