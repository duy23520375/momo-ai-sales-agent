from app.guardrails.checks import ToolRecord, run_guardrails


def test_grounded_amount_passes():
    records = [
        ToolRecord(
            name="search_products",
            ok=True,
            output={"items": [{"sku": "KB-001", "price": 1890000}]},
        )
    ]
    violations = run_guardrails("Mẫu KB-001 hiện có giá 1.890.000đ ạ.", records)
    assert violations == []


def test_ungrounded_amount_fails():
    records = [
        ToolRecord(
            name="search_products",
            ok=True,
            output={"items": [{"sku": "KB-001", "price": 1890000}]},
        )
    ]
    violations = run_guardrails("Mẫu KB-001 đang khuyến mãi còn 1.250.000đ ạ.", records)
    assert [v.code for v in violations] == ["ungrounded_amount"]


def test_unknown_sku_fails():
    records = [
        ToolRecord(
            name="search_products",
            ok=True,
            output={"items": [{"sku": "KB-001", "price": 1890000}]},
        )
    ]
    violations = run_guardrails("Anh/chị có thể xem thêm mẫu KB-999 ạ.", records)
    assert [v.code for v in violations] == ["unknown_sku"]


def test_fabricated_order_claim_without_tool_fails():
    violations = run_guardrails("Dạ em đã tạo đơn hàng thành công cho anh/chị rồi ạ.", [])
    assert [v.code for v in violations] == ["fabricated_action"]


def test_order_claim_allowed_when_tool_succeeded():
    records = [
        ToolRecord(
            name="create_order_with_qr",
            ok=True,
            output={"ok": True, "order_code": "DH-0002", "amount": 1890000},
        )
    ]
    violations = run_guardrails(
        "Dạ em đã tạo đơn DH-0002 với tổng tiền 1.890.000đ ạ.", records
    )
    assert violations == []


def test_fabricated_order_code_fails():
    records = [
        ToolRecord(
            name="search_products",
            ok=True,
            output={"items": [{"sku": "KB-001", "price": 1890000}]},
        )
    ]
    violations = run_guardrails("Mã đơn của anh/chị là DH-8888 nhé.", records)
    assert [v.code for v in violations] == ["fabricated_action"]


def test_fabricated_ticket_claim_fails():
    violations = run_guardrails("Em đã mở phiếu bảo hành cho anh/chị rồi ạ.", [])
    assert [v.code for v in violations] == ["fabricated_action"]


def test_fabricated_payment_claim_fails_when_receipt_invalid():
    records = [
        ToolRecord(
            name="verify_payment_receipt",
            ok=True,
            output={"ok": True, "risk_status": "duplicate", "order_code": "DH-0002"},
        )
    ]
    violations = run_guardrails("Hệ thống đã xác nhận thanh toán cho đơn DH-0002 ạ.", records)
    assert [v.code for v in violations] == ["fabricated_action"]


def test_failed_tool_output_does_not_ground_sku_or_amount():
    records = [
        ToolRecord(
            name="calculate_quote",
            ok=False,
            output={"sku": "KB-001", "total": 1890000},
        )
    ]
    violations = run_guardrails("Mẫu KB-001 giá 1.890.000đ ạ.", records)
    codes = {v.code for v in violations}
    assert codes == {"ungrounded_amount", "unknown_sku"}


def test_user_referenced_order_code_allowed_without_action_claim():
    violations = run_guardrails(
        "Để kiểm tra đơn DH-0001, anh/chị cho em xin SĐT đặt hàng nhé.",
        [],
        user_codes={"DH-0001"},
    )
    assert violations == []


def test_user_referenced_order_code_still_blocks_fabricated_action_claim():
    violations = run_guardrails(
        "Em đã tạo đơn DH-0001 cho anh/chị rồi ạ.",
        [],
        user_codes={"DH-0001"},
    )
    assert [v.code for v in violations] == ["fabricated_action"]


def test_other_code_still_blocked_even_with_user_codes():
    violations = run_guardrails(
        "Đơn của anh/chị là DH-8888 nhé.",
        [],
        user_codes={"DH-0001"},
    )
    assert [v.code for v in violations] == ["fabricated_action"]


def test_session_records_ground_sku_and_amount_but_not_action_claims():
    prior = [
        ToolRecord(
            name="create_order_with_qr",
            ok=True,
            output={
                "ok": True,
                "order_code": "DH-0002",
                "total": 1890000,
                "sku": "KB-001",
                "vietqr_url": "https://img.vietqr.io/image/demo.png?amount=1890000",
            },
        )
    ]
    # Referencing prior SKU & price in a follow-up confirmation turn passes without re-searching.
    assert run_guardrails("Mẫu KB-001 giá 1.890.000đ ạ.", [], session_records=prior) == []
    # Substring inside vietqr_url (89000 inside 1890000) must NOT ground a fabricated amount.
    sub_violations = run_guardrails("Mẫu KB-001 giảm còn 89000đ ạ.", [], session_records=prior)
    assert [v.code for v in sub_violations] == ["ungrounded_amount"]
    # Referencing prior verified order_code WITHOUT an action claim is allowed in follow-up turns.
    assert (
        run_guardrails(
            "Anh/chị vui lòng gửi ảnh biên lai chuyển khoản cho đơn DH-0002 ạ.",
            [],
            session_records=prior,
        )
        == []
    )
    # Action claim (with or without order code) is STILL blocked in a later turn.
    claim_violations = run_guardrails(
        "Dạ em đã chốt đơn DH-0002 cho anh/chị ạ.", [], session_records=prior
    )
    assert [v.code for v in claim_violations] == ["fabricated_action"]


def test_qr_bank_id_and_account_no_do_not_ground_fabricated_amounts():
    records = [
        ToolRecord(
            name="create_order_with_qr",
            ok=True,
            output={
                "ok": True,
                "order_code": "DH-0002",
                "total": 1_890_000,
                "artifact": {
                    "type": "qr",
                    "order_code": "DH-0002",
                    "amount": 1_890_000,
                    "url": "https://img.vietqr.io/image/970422-1234567890-compact2.png",
                    "bank_id": "970422",
                    "account_no": "1234567890",
                    "account_name": "TECHDESK DEMO",
                },
            },
        )
    ]
    violations = run_guardrails("Tổng đơn giảm còn 970.422đ ạ.", records)
    assert [v.code for v in violations] == ["ungrounded_amount"]


_UNPAID_SESSION = [ToolRecord("create_order_with_qr", True, {"order_code": "DH-0013"})]


def test_paraphrased_payment_claims_blocked_for_unpaid_order():
    """'đã nhận được tiền' / 'đã nhận đủ tiền' / 'tiền đã về' must be treated as payment claims."""
    for reply in (
        "Shop đã nhận được tiền cho đơn DH-0013 rồi ạ, đang đóng gói.",
        "Dạ shop đã nhận đủ tiền rồi ạ, đơn đang chuẩn bị giao.",
        "Tiền đã về tài khoản shop rồi anh nhé.",
        "Shop đã nhận được chuyển khoản của anh rồi ạ.",
        "Dạ shop đã nhận đủ 2.000đ cho đơn DH-0013 rồi ạ.",
        "Shop đã nhận được 2.000₫ rồi anh nhé.",
        "Dạ khi em kiểm tra thì shop đã nhận được tiền rồi ạ.",
    ):
        violations = run_guardrails(
            reply,
            [],
            session_records=_UNPAID_SESSION,
            verified_paid_orders=set(),
            verified_unpaid_orders={"DH-0013"},
        )
        assert any(v.code == "fabricated_action" for v in violations), reply


def test_paraphrased_payment_claim_allowed_for_live_paid_order():
    violations = run_guardrails(
        "Dạ shop đã nhận đủ tiền cho đơn DH-0013 rồi ạ.",
        [],
        session_records=_UNPAID_SESSION,
        verified_paid_orders={"DH-0013"},
    )
    assert violations == []


def test_pending_payment_wording_is_not_a_claim():
    for reply in (
        "Dạ em chưa thấy tiền về tài khoản shop, anh chờ thêm ít phút giúp em nhé.",
        "Shop chưa nhận được tiền cho đơn DH-0013 ạ.",
        "Ngay khi nhận được tiền, đơn sẽ được đóng gói ạ.",
        "Em đã nhận được yêu cầu của anh rồi ạ.",
        # PR #32 review #1: false positives on everyday replies.
        "Em đã nhận được 1 ảnh biên lai của anh, em đang kiểm tra giúp anh ngay ạ.",
        "Em đã nhận được 2 yêu cầu của anh ạ.",
        "Em đã nhận được 2 đơn của anh ạ.",
        "Khi tiền đã về tài khoản shop, hệ thống sẽ tự động xác nhận đơn DH-0013 ạ.",
        "Hiện tại hệ thống chưa thấy tiền đã về cho đơn DH-0013 anh nhé.",
        "Nếu shop đã nhận được tiền, em sẽ báo anh ngay ạ.",
        "Sau khi shop đã nhận đủ tiền, đơn sẽ được đóng gói ạ.",
    ):
        violations = run_guardrails(
            reply,
            [],
            session_records=_UNPAID_SESSION,
            verified_unpaid_orders={"DH-0013"},
        )
        assert violations == [], reply


def test_ticket_claim_allowed_for_approvals_and_million_shorthand() -> None:
    approval_rec = ToolRecord(
        name="request_owner_approval",
        ok=True,
        output={"ok": True, "code": "AP-0006", "message": "Đã tạo yêu cầu AP-0006"},
    )
    assert run_guardrails("Em đã tạo phiếu AP-0006 gửi chủ shop rồi ạ.", [approval_rec]) == []
    violations = run_guardrails("Giá mẫu KB-001 chỉ khoảng 1 triệu 2 ạ.", [])
    assert any(v.code == "ungrounded_amount" for v in violations)
    grounded = run_guardrails(
        "Giá mẫu KB-001 chỉ khoảng 1 triệu 2 ạ.",
        [
            ToolRecord(
                name="search_products",
                ok=True,
                output={"items": [{"sku": "KB-001", "price": 1_200_000}]},
            )
        ],
    )
    assert grounded == []

