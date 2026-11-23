from app.services.vietqr import build_vietqr_url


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
