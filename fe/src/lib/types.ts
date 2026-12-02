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
    final_monthly?: number;
  } | null;
  warnings: string[];
  /** Báo giá do bot gửi lại sau khi chủ shop duyệt chiết khấu (phiếu AP-xxxx đã áp dụng). */
  approval_code?: string | null;
  approved_discount_pct?: number | null;
}

export interface QrArtifact {
  type: "qr" | "vietqr";
  order_code: string;
  approval_code?: string | null;
  amount: number;
  is_demo?: boolean;
  /** Rỗng khi cửa hàng chưa có thông tin nhận chuyển khoản. */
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
  discount?: number;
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
  approved_discount_pct?: number | null;
  customer_message?: string | null;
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
  /** Tin bot tự gửi (vd sau khi chủ shop duyệt/từ chối AP-xxxx), không do khách hỏi. */
  proactive?: boolean;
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
  /** Số phiên chat của khách đã nhận tin bot chủ động báo kết quả duyệt. */
  customer_notified_sessions?: number;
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
  proactive?: boolean;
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

/** Nhãn tương thích của MỘT sản phẩm với từng loại máy (`GET /api/products/compatibility/{sku}`). */
export interface ProductCompatDevice extends CompatDevice {
  status: CompatStatus;
  reason: string;
  suggest_sku: string | null;
}

export interface ProductCompatRelated {
  sku: string;
  name: string;
  price: number;
  stock: number;
  /** Quan hệ trong đồ thị kb_edges: ACCESSORY_OF | COMPATIBLE_WITH | RELATED. */
  rel: string;
}

export interface ProductCompatibilityResponse {
  sku: string;
  devices: ProductCompatDevice[];
  related: ProductCompatRelated[];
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

/** Phiên chat đã gắn với tài khoản khách (GET /api/auth/me/sessions). */
export interface CustomerChatSession {
  session_id: string;
  /** Tin nhắn đầu tiên của khách (đã cắt gọn). */
  title: string;
  /** Câu trả lời gần nhất của trợ lý (đã cắt gọn). */
  last_message: string;
  turn_count: number;
  /** Các mã đơn DH-xxxx được tạo/tra cứu trong phiên. */
  order_codes: string[];
  updated_at: string;
}

/* ──────────────────────── Bàn điều hành Chủ shop (/api/admin/*) ──────────────────────── */

export interface OwnerProfile {
  username: string;
  name: string;
  auth_mode: "password" | "demo" | string;
}

export interface OwnerAuthConfig {
  demo_login_enabled: boolean;
  owner_name: string;
  owner_username_hint: string | null;
}

export interface OwnerAuthResponse {
  token: string;
  owner: OwnerProfile;
}

export interface AdminOverview {
  pending_approvals_count: number;
  pending_b2b_count: number;
  pending_receipt_count: number;
  pending_refund_count: number;
  unmatched_transfers_count: number;
  orders_total_count: number;
  paid_orders_count: number;
  pending_orders_count: number;
  review_required_orders_count: number;
  paid_revenue_vnd: number;
  pending_revenue_vnd: number;
  products_total_count: number;
  out_of_stock_count: number;
  low_stock_count: number;
  open_warranty_count: number;
  sessions_total_count: number;
  turns_total_count: number;
  guardrail_passed_count: number;
  guardrail_retried_count: number;
  guardrail_blocked_count: number;
  avg_latency_ms: number;
  system: {
    llm_mode: string;
    allow_payment_simulation: boolean;
    webhook_configured: boolean;
  };
}

export interface AdminReceiptRow {
  tx_ref: string;
  order_code: string;
  amount: number;
  content: string;
  risk_status: string;
  risk_reason: string;
  created_at: string | null;
}

export interface AdminApprovalOrderContext {
  order_code: string;
  subtotal: number;
  discount: number;
  total: number;
  payment_method: string;
  installment_months: number | null;
  payment_status: string;
  order_status: string;
  customer_name: string | null;
  customer_phone: string | null;
  customer_type: string | null;
  items: Array<{ sku: string; name?: string; qty: number; unit_price?: number; line_total?: number }>;
  created_at: string | null;
  preview_discount_vnd: number | null;
  preview_total_vnd: number | null;
}

export interface AdminApprovalReceiptContext {
  image_ref: string | null;
  image_url: string | null;
  receipt_risk: string | null;
  risk_reason: string | null;
  tx_ref: string | null;
  extracted: Record<string, unknown> | null;
  ledger_rows: AdminReceiptRow[];
}

export interface AdminApprovalItem extends ApprovalItem {
  order_context: AdminApprovalOrderContext | null;
  receipt_context: AdminApprovalReceiptContext | null;
}

export interface DiscountPreviewResponse {
  code: string;
  order_code: string;
  subtotal: number;
  discount_pct: number;
  discount_vnd: number;
  total_vnd: number;
}

export interface AdminOrderItem {
  order_code: string;
  subtotal: number;
  discount: number;
  total: number;
  payment_method: string;
  installment_months: number | null;
  payment_status: string;
  order_status: string;
  shipping_address: string;
  customer_name: string | null;
  customer_phone: string | null;
  customer_type: string | null;
  items: Array<{ sku: string; name?: string; qty: number; unit_price?: number; line_total?: number }>;
  receipts: AdminReceiptRow[];
  created_at: string | null;
}

export interface AdminReplacementHint {
  sku: string;
  name: string;
  price: number;
  stock: number;
}

export interface AdminInventoryItem {
  sku: string;
  name: string;
  category: string;
  brand: string;
  price: number;
  stock: number;
  warranty_months: number;
  replacements: AdminReplacementHint[];
}

export interface AdminInventoryListResponse {
  items: AdminInventoryItem[];
  total: number;
  out_of_stock_count: number;
  low_stock_count: number;
}

export interface AdminWarrantyTicket {
  code: string;
  order_code: string | null;
  status: string;
  priority: string;
  summary: string;
  sku: string | null;
  customer_phone: string | null;
  comments: ApprovalComment[];
  created_at: string;
}

export interface AdminTraceTurn {
  turn_id: string | null;
  user_text: string;
  image_ref: string | null;
  image_url: string | null;
  assistant_text: string;
  tools: ToolChipState[];
  guardrail: GuardrailResult | null;
  artifacts: ChatArtifact[];
  latency_ms: number | null;
  /** Model LLM thật sự trả lời lượt này (vd `glm-5.3-flash`, hoặc Gemini khi dự phòng); null nếu không rõ. */
  model?: string | null;
  created_at: string;
}

export interface AdminTraceSession {
  session_id: string;
  customer_name: string | null;
  customer_phone: string | null;
  stage: string;
  slots: Record<string, unknown>;
  turn_count: number;
  tool_call_count: number;
  retried_count: number;
  blocked_count: number;
  updated_at: string;
  turns: AdminTraceTurn[];
}

/** `POST /api/admin/assistant` — trợ lý số liệu của Chủ shop (số liệu tính tại Backend). */
export type AdminAssistantIntent =
  | "revenue"
  | "top_selling"
  | "overstock"
  | "low_stock"
  | "overview"
  | "help";

export interface AdminAssistantMetric {
  label: string;
  value: number;
  unit: "vnd" | "count";
  change_pct?: number | null;
}

export interface AdminAssistantResponse {
  intent: AdminAssistantIntent;
  question: string;
  answer: string;
  period?: "day" | "week" | "month" | "quarter" | "year" | null;
  period_label?: string | null;
  metrics: AdminAssistantMetric[];
  table: { columns: string[]; rows: (string | number)[][] } | null;
  series: { label: string; value: number }[];
  suggestions: string[];
}
