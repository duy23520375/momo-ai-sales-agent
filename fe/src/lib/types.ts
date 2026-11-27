export interface ApiErrorResponse {
  detail?: unknown;
}

export interface RelatedProduct {
  sku: string;
  name: string;
  rel?: string;
}

export interface ProductArtifactItem {
  sku: string;
  name: string;
  price: number;
  stock: number;
  image_url?: string | null;
  related: RelatedProduct[];
}

export interface ProductsArtifact {
  type: "products";
  items: ProductArtifactItem[];
}

export interface QuoteLine {
  sku: string;
  name: string;
  qty: number;
  unit_price: number;
  line_total: number;
}

export interface QuoteArtifact {
  type: "quote";
  lines: QuoteLine[];
  subtotal: number;
  discount: number;
  total: number;
  installment: {
    months: number;
    monthly: number;
  } | null;
  warnings: string[];
}

export interface QrArtifact {
  type: "qr" | "vietqr";
  order_code: string;
  amount: number;
  url: string;
  bank_id?: string | null;
  account_no?: string | null;
  account_name?: string | null;
  add_info?: string | null;
  payment_status?: string | null;
  order_status?: string | null;
  allow_simulation?: boolean | null;
}

export interface OrderPaymentStatusResponse {
  order_code: string;
  order_status: string;
  payment_status: string;
  payment_method: string;
  total: number;
  allow_simulation: boolean;
}

export interface SimulatePaymentResponse {
  ok: boolean;
  duplicate: boolean;
  tx_ref: string;
  order_code: string | null;
  order_updated: boolean;
  payment_status: string | null;
  order_status: string | null;
  risk_status: string;
  message: string;
}

export interface OrderWarrantyItem {
  sku: string;
  name: string;
  qty: number;
  warranty_months?: number;
  in_warranty: boolean;
  warranty_remaining_days?: number;
  exchange_1to1_eligible?: boolean;
}

export interface OrderArtifact {
  type: "order";
  order_code: string;
  order_status: string;
  payment_status: string;
  payment_method: string;
  installment_months?: number | null;
  subtotal?: number | null;
  discount?: number | null;
  total: number;
  created_at?: string | null;
  items?: QuoteLine[];
  items_warranty?: OrderWarrantyItem[];
}

export interface TicketArtifact {
  type: "ticket";
  action?: string;
  code: string;
  order_code?: string | null;
  status: string;
  priority: string;
  summary: string;
  comment_count?: number;
  latest_comment?: string | null;
}

export interface ApprovalArtifact {
  type: "approval";
  action?: string;
  code: string;
  approval_kind: ApprovalKind | string;
  order_code?: string | null;
  status: ApprovalStatus | string;
  priority: string;
  summary: string;
  requested_discount_pct?: number | null;
}

export type ChatArtifact =
  | ProductsArtifact
  | QuoteArtifact
  | QrArtifact
  | OrderArtifact
  | TicketArtifact
  | ApprovalArtifact;

export interface ToolChipState {
  name: string;
  status: "running" | "done" | "error";
  summary?: string;
}

export interface GuardrailResult {
  passed: boolean;
  violations: string[];
  retried: boolean;
}

export interface UploadImageResponse {
  ok: boolean;
  image_ref: string;
  mime_type: string;
  size_bytes: number;
  url: string;
}

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  text: string;
  imageRef?: string | null;
  imageUrl?: string | null;
  tools?: ToolChipState[];
  guardrail?: GuardrailResult | null;
  artifacts?: ChatArtifact[];
  error?: string | null;
}

export type SseEvent =
  | { event: "session"; data: { session_id: string; turn_id: string } }
  | { event: "tool_start"; data: { name: string; args: Record<string, unknown> } }
  | { event: "tool_end"; data: { name: string; ok: boolean; summary: string } }
  | { event: "guardrail"; data: GuardrailResult }
  | { event: "message"; data: { text: string; artifacts: ChatArtifact[] } }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };


export type ApprovalKind = "b2b_discount" | "receipt_review" | "refund_exception";
export type ApprovalStatus = "open" | "pending" | "approved" | "rejected";

export interface ApprovalComment {
  text: string;
  created_at: string;
}

export interface ApprovalItem {
  id: number;
  code: string;
  approval_kind: ApprovalKind | string;
  order_code: string | null;
  status: ApprovalStatus | string;
  priority: string;
  summary: string;
  requested_discount_pct: number | null;
  approved_discount_pct: number | null;
  reviewer_note: string | null;
  reviewed_at: string | null;
  comments: ApprovalComment[];
  created_at: string;
  /** Unmatched bank transfer awaiting manual assignment to an order. */
  transfer?: UnmatchedTransfer | null;
  /** Same-amount unmatched transfers attached to a customer's "I already paid" claim. */
  candidate_transfers?: CandidateTransfer[];
  /** Pending bank-transfer orders with the same amount, suggested for an unmatched transfer. */
  candidate_orders?: CandidateOrder[];
}

export interface CandidateOrder {
  order_code: string;
  total: number;
  created_at: string | null;
  /** Open "I already paid" ticket the customer filed for this order, if any. */
  claim_code: string | null;
}

export interface UnmatchedTransfer {
  tx_ref: string;
  amount: number;
  content: string;
  received_at: string;
}

export interface CandidateTransfer {
  approval_code: string;
  tx_ref: string;
  amount: number;
  received_at: string | null;
}

export interface ApprovalsListResponse {
  items: ApprovalItem[];
  total: number;
}

export interface ApprovalDecisionRequest {
  reviewer_note?: string | null;
  approved_discount_pct?: number | null;
  /** Required when approving an unmatched transfer: the DH-xxxx order to settle. */
  assign_order_code?: string | null;
}

export interface ApprovalDecisionResponse {
  ok: boolean;
  approval: ApprovalItem;
  order_updated: boolean;
  message: string;
}

export interface ChatHistoryMessageOut {
  id: string;
  role: "user" | "assistant";
  text: string;
  image_ref?: string | null;
  image_url?: string | null;
  tools: ToolChipState[];
  guardrail: GuardrailResult | null;
  artifacts: ChatArtifact[];
  latency_ms?: number | null;
  created_at: string;
}

export interface ChatSessionHistoryResponse {
  session_id: string;
  exists: boolean;
  stage: string;
  slots: Record<string, unknown>;
  messages: ChatHistoryMessageOut[];
}

/** Một sản phẩm trả về từ `GET /api/products` (xem docs/API_CONTRACT.md §2). */
export interface CatalogProduct {
  sku: string;
  name: string;
  category: string;
  brand: string;
  price: number;
  stock: number;
  warranty_months: number;
  description: string;
  specs: Record<string, unknown>;
  image_url?: string | null;
  /** Ngưỡng tổng số món để Backend áp chiết khấu sỉ (mặc định 10). */
  wholesale_min_qty?: number;
  /** % chiết khấu sỉ Backend áp khi đủ ngưỡng (mặc định 5). */
  wholesale_discount_pct?: number;
}

/** Nhãn tương thích một SKU với máy khách (`GET /api/products/compatibility`). */
export type CompatStatus = "ok" | "warn" | "no" | "neutral";

export interface CompatItem {
  sku: string;
  status: CompatStatus;
  reason: string;
  suggest_sku: string | null;
}

export interface CompatDevice {
  key: string;
  label: string;
}

export interface CompatibilityResponse {
  device: CompatDevice;
  devices: CompatDevice[];
  items: CompatItem[];
}

export interface ProductsListResponse {
  items: CatalogProduct[];
  total: number;
}

/** Hồ sơ tài khoản khách hàng (`/api/auth/*`, xem docs/API_CONTRACT.md §7). */
export interface Customer {
  id: number;
  name: string;
  phone: string;
  email: string | null;
  customer_type: "retail" | "b2b" | string;
  address: string | null;
  company: string | null;
  tax_id: string | null;
  device: string | null;
  created_at: string | null;
}

export interface AuthResponse {
  token: string;
  customer: Customer;
}

export interface RegisterPayload {
  name: string;
  phone: string;
  password: string;
  email?: string;
  address?: string;
}

/** Chỉ gửi trường cần đổi; chuỗi rỗng = xóa trường tùy chọn. */
export type ProfileUpdatePayload = Partial<
  Pick<Customer, "name" | "email" | "address" | "customer_type" | "company" | "tax_id" | "device">
>;

export interface CustomerOrder {
  order_code: string;
  items: Array<{ sku: string; name?: string; qty: number; unit_price?: number; line_total?: number }>;
  subtotal: number;
  discount: number;
  total: number;
  payment_method: string;
  installment_months: number | null;
  payment_status: string;
  order_status: string;
  shipping_address: string;
  created_at: string | null;
}
