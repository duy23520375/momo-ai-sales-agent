import re

_SKU = re.compile(r"\b([A-Za-z]{2,4})-?(\d{3})\b", re.ASCII)
_NON_PRODUCT_PREFIXES = {"AP", "BH", "DH"}


def normalize_product_sku(value: str) -> str | None:
    match = _SKU.fullmatch(value.strip())
    if match and match[1].upper() not in _NON_PRODUCT_PREFIXES:
        return f"{match[1].upper()}-{match[2]}"
    return None


def product_skus_in(text: str) -> set[str]:
    return {
        f"{match[1].upper()}-{match[2]}"
        for match in _SKU.finditer(text)
        if match[1].upper() not in _NON_PRODUCT_PREFIXES
    }
