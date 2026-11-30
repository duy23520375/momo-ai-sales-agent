from app.config import settings
from app.services.vietqr import build_vietqr_url, checkout_payment_message, payment_qr_artifact


def test_demo_vietqr_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "shop_bank_id", "970422")
    monkeypatch.setattr(settings, "shop_account_no", "0000000000")
    monkeypatch.setattr(settings, "shop_account_name", "TECHDESK DEMO")
    monkeypatch.setenv("ALLOW_DEMO_VIETQR", "true")
    monkeypatch.setattr("app.services.vietqr.settings", type(settings)(_env_file=None))
    demo = payment_qr_artifact(1_203_500, "DH-0025")
    assert demo["is_demo"] is True
    assert demo["account_no"] == "0000000000"
    assert "amount=1203500&addInfo=DH-0025" in demo["url"]
    message = checkout_payment_message("DH-0025", 1_203_500, available=True, is_demo=True)
    assert "Thông tin thanh toán. Vui lòng chuyển tiền." in message

    monkeypatch.setenv("ALLOW_DEMO_VIETQR", "false")
    monkeypatch.setattr("app.services.vietqr.settings", type(settings)(_env_file=None))
    unavailable = payment_qr_artifact(1_203_500, "DH-0025")
    assert unavailable["url"] == "" and "account_no" not in unavailable


def test_build_vietqr_url_encodes_fields():
    url = build_vietqr_url(
        amount=1_890_000,
        add_info="DH-0002 thanh toan",
        bank_id="970422",
        account_no="0123456789",
        account_name="TECHDESK DEMO",
    )
    assert url == (
        "https://img.vietqr.io/image/970422-0123456789-compact2.png"
        "?amount=1890000&addInfo=DH-0002%20thanh%20toan&accountName=TECHDESK%20DEMO"
    )
