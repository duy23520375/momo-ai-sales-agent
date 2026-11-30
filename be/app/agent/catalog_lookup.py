import re
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage

from app.rag.sku import normalize_product_sku, product_skus_in

# These requests need the regular agent so it can quote, compare or handle after-sales.
_OTHER_INTENT = re.compile(
    r"\b(so sanh|thay the|tuong duong|tuong thich|dung voi|goi y|phu kien|mua kem|"
    r"kem theo|bao gia|tra gop|dat hang|dat mua|tao don|len don|chot|mua|"
    r"thanh toan|giam gia|chiet khau|bien lai|theo doi|tra cuu don|kiem tra don|"
    r"doi tra|doi san pham|hoan tien|"
    r"yeu cau bao hanh|gui bao hanh|can bao hanh|bi loi|don hang|ngan sach|"
    r"duoi|tren muc)\b"
)
_LOOKUP = re.compile(
    r"\b(thong tin|chi tiet|tu van|ma san pham|xem|tim|gioi thieu|hinh anh|"
    r"la (?:gi|san pham nao)|co gi|co khong|gia|bao nhieu|con hang|het hang|ton kho|"
    r"thong so|dac diem|bao hanh)\b"
)


def requested_product_sku(folded_text: str) -> str | None:
    clean = folded_text.strip().rstrip("?.!")
    bare = re.sub(r"^(?:ma(?: san pham)?|sku|(?:hinh )?anh)\s*[: ]\s*", "", clean)
    sku = normalize_product_sku(bare)
    if sku:
        return sku
    if _OTHER_INTENT.search(clean) or not _LOOKUP.search(clean):
        return None
    skus = product_skus_in(clean)
    return next(iter(skus)) if len(skus) == 1 else None


def exact_catalog_reply(sku: str, result: dict[str, Any] | None) -> AIMessage:
    if result is None:
        return AIMessage(content="", tool_calls=[
            {"name": "search_products", "args": {"query": sku}, "id": uuid4().hex}
        ])
    if not result.get("ok"):
        return AIMessage(content="Dạ em chưa tra cứu được sản phẩm lúc này, anh/chị thử lại nhé.")
    item = next((item for item in result.get("items", []) if item.get("sku") == sku), None)
    if item is None:
        return AIMessage(
            content="Dạ em chưa tìm thấy mã sản phẩm anh/chị vừa hỏi. Anh/chị kiểm tra lại mã nhé."
        )

    price = f"{item['price']:,}".replace(",", ".")
    stock = item["stock"]
    availability = f"Còn {stock} sản phẩm" if stock > 0 else "Tạm hết hàng"
    lines = [f"**{item['name']} ({sku})**", f"Giá bán: **{price}₫**", f"Tồn kho: {availability}"]
    if item.get("warranty_months"):
        lines.append(f"Bảo hành: {item['warranty_months']} tháng")
    description = item.get("description")
    if description and not (product_skus_in(description) - {sku}):
        lines.append(description)
    return AIMessage(content="\n\n".join(lines))
