from urllib.parse import quote


def build_vietqr_url(
    amount: int,
    add_info: str,
    bank_id: str,
    account_no: str,
    account_name: str,
) -> str:
    safe_info = quote(add_info.strip(), safe="")
    safe_name = quote(account_name.strip(), safe="")
    return (
        f"https://img.vietqr.io/image/{bank_id}-{account_no}-compact2.png"
        f"?amount={int(amount)}&addInfo={safe_info}&accountName={safe_name}"
    )
