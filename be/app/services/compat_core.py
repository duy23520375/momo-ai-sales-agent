"""Ống kính tương thích theo máy: suy ra món nào cắm thẳng được vào máy khách đang dùng.

Thuần Python, chỉ đọc `specs` (os_compat, connection, host_port, connector, power_w, ports...)
nên kết quả có thể kiểm thử offline và dùng chung cho API lẫn Agent sau này.
"""

from dataclasses import dataclass
from typing import Any, Literal

CompatStatus = Literal["ok", "warn", "no", "neutral"]

# Hub rẻ nhất có cổng USB-A, gợi ý khi máy chỉ có USB-C mà phụ kiện cần cổng USB-A.
USB_A_ADAPTER_SKU = "HUB-003"


@dataclass(frozen=True)
class Device:
    key: str
    label: str
    os: str
    has_usb_c: bool
    has_usb_a: bool
    has_thunderbolt: bool
    # Tên hệ điều hành khác mà hãng phụ kiện hay ghi cho cùng dòng máy (iPad: "iOS").
    os_aliases: tuple[str, ...] = ()

    def supports(self, os_compat: list[str]) -> bool:
        return any(name in os_compat for name in (self.os, *self.os_aliases))


DEVICES: dict[str, Device] = {
    device.key: device
    for device in (
        Device("macbook", "MacBook (USB-C / Thunderbolt)", "macOS", True, False, True),
        Device("windows-usbc", "Laptop Windows có USB-C", "Windows", True, True, False),
        Device("windows-usba", "Laptop Windows chỉ có USB-A", "Windows", False, True, False),
        Device("ipad", "iPad cổng USB-C", "iPadOS", True, False, False, ("iOS",)),
    )
}


@dataclass(frozen=True)
class CompatVerdict:
    status: CompatStatus
    reason: str
    suggest_sku: str | None = None

    def as_dict(self, sku: str) -> dict[str, Any]:
        return {
            "sku": sku,
            "status": self.status,
            "reason": self.reason,
            "suggest_sku": self.suggest_sku,
        }


def _text_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return [str(item) for item in raw if isinstance(item, str | int | float)]
    return []


def _needs_usb_a(link: str, *, receiver_is_usb_c: bool) -> bool:
    lower = link.lower()
    if "usb-a" in lower:
        return True
    # Receiver 2.4GHz không ghi rõ đầu cắm: coi là USB-A, trừ khi specs ghi "USB-C Receiver".
    return lower.startswith("2.4ghz") and "usb-c" not in lower and not receiver_is_usb_c


def _check_host_port(host_port: str, device: Device) -> CompatVerdict:
    lower = host_port.lower()
    if not device.has_usb_c:
        return CompatVerdict("no", "Máy không có cổng USB-C để cắm hub")
    if lower.startswith("thunderbolt") and not device.has_thunderbolt:
        return CompatVerdict("warn", "Cần cổng Thunderbolt 4/USB4 để chạy đủ tốc độ")
    return CompatVerdict("ok", "Cắm thẳng cổng USB-C của máy")


def _check_connection(links: list[str], device: Device) -> CompatVerdict:
    lowered = [link.lower() for link in links]
    if any("bluetooth" in link for link in lowered):
        return CompatVerdict("ok", "Kết nối Bluetooth, không cần cổng")
    if device.has_usb_c and any(
        "usb-c" in link and "adapter" not in link for link in lowered
    ):
        return CompatVerdict("ok", "Cắm thẳng cổng USB-C")
    if device.has_usb_c and any("adapter usb-c" in link for link in lowered):
        return CompatVerdict("ok", "Có sẵn adapter USB-C đi kèm")
    receiver_is_usb_c = any("receiver" in link and "usb-c" in link for link in lowered)
    if any(_needs_usb_a(link, receiver_is_usb_c=receiver_is_usb_c) for link in links):
        if device.has_usb_a:
            return CompatVerdict("ok", "Cắm cổng USB-A của máy")
        return CompatVerdict(
            "warn", "Cần thêm hub USB-C ra USB-A", suggest_sku=USB_A_ADAPTER_SKU
        )
    if any("aux" in link for link in lowered):
        return CompatVerdict("ok", "Cắm jack 3.5mm")
    if any("usb-c" in link for link in lowered) and not device.has_usb_c:
        return CompatVerdict("no", "Cần cổng USB-C, máy không có")
    return CompatVerdict("neutral", "Chưa đủ thông số kết nối để kết luận")


def check_product(specs: dict[str, Any] | None, device: Device) -> CompatVerdict:
    """Một nhãn tương thích ngắn cho một sản phẩm với một loại máy."""
    specs = specs if isinstance(specs, dict) else {}

    os_compat = _text_list(specs.get("os_compat"))
    if os_compat and not device.supports(os_compat):
        links = [link.lower() for link in _text_list(specs.get("connection"))]
        # iPadOS nhận phím/chuột/tai nghe Bluetooth chuẩn dù hãng không liệt kê: chỉ cảnh báo.
        if device.key == "ipad" and any("bluetooth" in link for link in links):
            return CompatVerdict("warn", "Hãng chưa xác nhận iPadOS, thường vẫn dùng qua Bluetooth")
        return CompatVerdict("no", f"Hãng chưa hỗ trợ {device.os}")

    host_port = specs.get("host_port")
    if isinstance(host_port, str) and host_port.strip():
        return _check_host_port(host_port, device)

    connector = specs.get("connector")
    if isinstance(connector, str) and connector.lower().startswith("usb-c to usb-c"):
        if not device.has_usb_c:
            return CompatVerdict("no", "Máy không có cổng USB-C")
        power = specs.get("power_w")
        reason = f"Sạc & truyền dữ liệu USB-C {power}W" if power else "Dùng cổng USB-C"
        return CompatVerdict("ok", reason)

    power_w = specs.get("power_w")
    ports = _text_list(specs.get("ports"))
    if isinstance(power_w, int) and any("usb-c pd" in port.lower() for port in ports):
        if not device.has_usb_c:
            return CompatVerdict("warn", "Máy sạc bằng adapter riêng, chỉ sạc được phụ kiện")
        return CompatVerdict("ok", f"Sạc nhanh PD {power_w}W cho máy")

    links = _text_list(specs.get("connection"))
    if links:
        return _check_connection(links, device)

    max_inch = specs.get("max_laptop_inch")
    if isinstance(max_inch, int):
        if device.key == "ipad":
            return CompatVerdict("neutral", f"Thiết kế cho laptop tới {max_inch} inch")
        return CompatVerdict("ok", f"Đỡ laptop tới {max_inch} inch")

    return CompatVerdict("neutral", "Dùng độc lập, không phụ thuộc máy")


_USB_C_WORDS = ("usb-c", "usb c", "type-c", "type c", "thunderbolt", "usb4")
_NO_USB_C_PHRASES = ("không có usb-c", "không có usb c", "không có type-c", "không có cổng c")
_USB_A_WORDS = ("usb-a", "usb a")


def device_from_text(raw: str | None) -> str | None:
    """Đoán loại máy từ ô "thiết bị đang dùng" trong hồ sơ (vd "MacBook Air M2" → macbook)."""
    text = f" {' '.join((raw or '').lower().split())} "
    if not text.strip():
        return None
    if "ipad" in text:
        return "ipad"
    if any(word in text for word in ("macbook", " mac ", "imac")):
        return "macbook"
    # Ghi rõ máy chỉ có USB-A (hoặc không có USB-C): không được gắn nhãn "cắm thẳng USB-C".
    if any(phrase in text for phrase in _NO_USB_C_PHRASES) or (
        any(word in text for word in _USB_A_WORDS)
        and not any(word in text for word in _USB_C_WORDS)
    ):
        return "windows-usba"
    windows_words = (
        "windows", "thinkpad", " dell", " hp ", "asus", "lenovo", "acer", " msi", "laptop",
        "surface", " pc ",
    )
    if any(word in text for word in windows_words):
        return "windows-usbc"
    return None
