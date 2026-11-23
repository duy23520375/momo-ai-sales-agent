from app.agent.tools.aftersale import upsert_support_ticket, verify_and_lookup_order
from app.agent.tools.approvals import request_owner_approval
from app.agent.tools.catalog import search_faq, search_products
from app.agent.tools.customer import save_customer_profile
from app.agent.tools.orders import create_order_with_qr
from app.agent.tools.payments import verify_payment_receipt
from app.agent.tools.pricing import calculate_quote

ALL_TOOLS = [
    search_products,
    search_faq,
    save_customer_profile,
    calculate_quote,
    create_order_with_qr,
    verify_payment_receipt,
    verify_and_lookup_order,
    upsert_support_ticket,
    request_owner_approval,
]

TOOLS_BY_NAME = {tool_fn.name: tool_fn for tool_fn in ALL_TOOLS}
