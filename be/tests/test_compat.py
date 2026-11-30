import json
from pathlib import Path

import pytest

from app.services.compat_core import DEVICES, check_product, device_from_text

PRODUCTS = {
    p["sku"]: p
    for p in json.loads(
        (Path(__file__).resolve().parent.parent / "data" / "products.json").read_text("utf-8")
    )
}


def _verdict(sku: str, device: str):
    return check_product(PRODUCTS[sku]["specs"], DEVICES[device])


@pytest.mark.parametrize(
    ("sku", "device", "status"),
    [
        ("KB-001", "macbook", "ok"),  # Bluetooth
        ("KB-002", "ipad", "no"),  # hãng không ghi iPadOS
        ("HUB-001", "macbook", "ok"),
        ("HUB-001", "windows-usba", "no"),  # máy không có USB-C
        ("HUB-004", "windows-usbc", "warn"),  # cần Thunderbolt 4/USB4
        ("HUB-004", "macbook", "ok"),
        ("CAM-002", "macbook", "warn"),  # chỉ USB-A, MacBook chỉ có USB-C
        ("CAM-002", "windows-usbc", "ok"),
        ("CAM-001", "macbook", "ok"),  # có adapter USB-C đi kèm
        ("CBL-001", "windows-usba", "no"),
        ("CHG-003", "macbook", "ok"),
        ("CHG-003", "windows-usba", "warn"),
        ("ST-001", "macbook", "ok"),
        ("ORG-001", "macbook", "neutral"),
        ("MIC-002", "macbook", "ok"),  # receiver USB-C
        ("MIC-002", "windows-usba", "no"),  # receiver USB-C, máy chỉ có USB-A
        ("MS-001", "macbook", "ok"),  # Bluetooth dù receiver là USB-A
        ("HP-004", "windows-usba", "ok"),  # còn jack 3.5mm
        ("HP-001", "ipad", "ok"),  # hãng ghi "iOS" cho thiết bị Apple di động
        ("HP-002", "ipad", "ok"),
        ("MIC-002", "ipad", "ok"),  # os_compat có "iOS", receiver USB-C
        ("MS-002", "ipad", "warn"),  # chỉ ghi macOS/Windows nhưng có Bluetooth
        ("CAM-002", "ipad", "no"),  # chỉ USB-A có dây, hãng không hỗ trợ iPad
    ],
)
def test_compatibility_rules_follow_specs(sku: str, device: str, status: str) -> None:
    assert _verdict(sku, device).status == status


def test_usb_a_only_accessory_suggests_hub_for_usb_c_only_laptop() -> None:
    verdict = _verdict("CAM-002", "macbook")
    assert verdict.suggest_sku == "HUB-003"
    assert "USB-A" in verdict.reason
    # Gợi ý phải là hub thật có cổng USB-A và cắm được vào MacBook.
    assert any("USB-A" in port for port in PRODUCTS["HUB-003"]["specs"]["ports"])
    assert _verdict("HUB-003", "macbook").status == "ok"


def test_every_product_gets_a_verdict_for_every_device() -> None:
    for product in PRODUCTS.values():
        for device in DEVICES.values():
            verdict = check_product(product["specs"], device)
            assert verdict.status in {"ok", "warn", "no", "neutral"}
            assert verdict.reason


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MacBook Air M2", "macbook"),
        ("iPad Pro M4", "ipad"),
        ("ThinkPad X1 Carbon", "windows-usbc"),
        ("Dell XPS 13", "windows-usbc"),
        ("", None),
        (None, None),
        ("Máy bàn tự ráp", None),
        ("Laptop Windows chỉ có USB-A", "windows-usba"),
        ("ASUS Vivobook cũ USB-A", "windows-usba"),
        ("Dell Latitude không có USB-C", "windows-usba"),
        ("ThinkPad có cả USB-C và USB-A", "windows-usbc"),
        ("Surface Laptop 5", "windows-usbc"),
    ],
)
def test_device_from_profile_text(text: str | None, expected: str | None) -> None:
    assert device_from_text(text) == expected


async def test_compatibility_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from app.main import app

    class _Rows:
        def all(self):
            return [(sku, PRODUCTS[sku]["specs"]) for sku in ("CAM-002", "KB-001")]

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc: object) -> bool:
            return False

        async def execute(self, stmt: object) -> _Rows:
            return _Rows()

    monkeypatch.setattr("app.api.products.ReadSessionLocal", _Session)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        by_text = await client.get(
            "/api/products/compatibility", params={"device_text": "MacBook Air M2"}
        )
        unknown = await client.get("/api/products/compatibility", params={"device": "nokia"})

    assert by_text.status_code == 200
    body = by_text.json()
    assert body["device"]["key"] == "macbook"
    assert {d["key"] for d in body["devices"]} == set(DEVICES)
    cam = next(item for item in body["items"] if item["sku"] == "CAM-002")
    assert cam["status"] == "warn" and cam["suggest_sku"] == "HUB-003"
    assert unknown.status_code == 422


def test_usb_a_only_profile_never_gets_usb_c_ok_labels() -> None:
    device = DEVICES[device_from_text("Laptop Windows chỉ có USB-A") or ""]
    for sku in ("HUB-001", "HUB-002", "HUB-003", "HUB-004", "HUB-005", "CBL-001", "CBL-002"):
        assert check_product(PRODUCTS[sku]["specs"], device).status == "no", sku
