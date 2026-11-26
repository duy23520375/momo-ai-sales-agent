from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import Customer
from app.schemas import (
    AuthResponse,
    ChangePasswordRequest,
    CustomerOrdersResponse,
    CustomerOut,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
)
from app.services.account_store import (
    PROFILE_TEXT_FIELDS,
    list_customer_orders,
    serialize_customer,
)
from app.services.auth_core import (
    customer_id_from_header,
    hash_password,
    issue_token,
    validate_password,
    verify_password,
)
from app.services.customer_core import EMAIL_RE, normalize_customer_type, normalize_vn_phone
from app.services.demo_protection import client_ip, enforce_rate

router = APIRouter(prefix="/api/auth", tags=["auth"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
_BAD_LOGIN = "Số điện thoại hoặc mật khẩu chưa đúng."
# Băm giả để nhánh "không có tài khoản" tốn thời gian như nhánh sai mật khẩu (chống dò SĐT).
_DUMMY_HASH = hash_password("techdesk-dummy-password")


def limit_auth_attempts(request: Request) -> None:
    """Chống dò mật khẩu: giới hạn số lần đăng ký/đăng nhập/đổi mật khẩu theo IP."""
    enforce_rate(
        request.app.state.demo_rate_limiter,
        ("auth", "ip", client_ip(request.scope)),
        settings.auth_rate_per_ip,
    )


async def current_customer(
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Customer:
    customer_id = customer_id_from_header(authorization)
    customer = await session.get(Customer, customer_id) if customer_id else None
    if customer is None or not customer.password_hash:
        raise HTTPException(
            status_code=401, detail="Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại."
        )
    return customer


CurrentCustomer = Annotated[Customer, Depends(current_customer)]


def _clean_email(raw: str | None) -> str | None:
    email = (raw or "").strip()
    if not email:
        return None
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Email chưa đúng định dạng.")
    return email


def _require_phone(raw: str) -> str:
    phone = normalize_vn_phone(raw)
    if phone is None:
        raise HTTPException(
            status_code=422,
            detail="Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
        )
    return phone


def _auth_response(customer: Customer) -> AuthResponse:
    return AuthResponse(
        token=issue_token(customer.id), customer=CustomerOut(**serialize_customer(customer))
    )


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=201,
    dependencies=[Depends(limit_auth_attempts)],
)
async def register(req: RegisterRequest, session: SessionDep) -> AuthResponse:
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Vui lòng nhập họ tên.")
    phone = _require_phone(req.phone)
    if (password_error := validate_password(req.password)) is not None:
        raise HTTPException(status_code=422, detail=password_error)
    email = _clean_email(req.email)
    address = (req.address or "").strip() or None

    async with session.begin():
        customer = (
            await session.execute(
                select(Customer).where(Customer.phone == phone).with_for_update()
            )
        ).scalars().first()
        if customer is not None and customer.password_hash:
            raise HTTPException(
                status_code=409,
                detail="Số điện thoại này đã có tài khoản. Anh/chị đăng nhập giúp em nhé.",
            )
        if customer is None:
            customer = Customer(name=name, phone=phone, customer_type="retail", profile={})
            session.add(customer)
        # Hồ sơ đã có từ chat (chưa có mật khẩu): giữ lịch sử đơn và gắn mật khẩu vào.
        customer.name = name
        if email is not None:
            customer.email = email
        profile = dict(customer.profile or {})
        if address is not None:
            profile["address"] = address
        customer.profile = profile
        customer.password_hash = hash_password(req.password)
        await session.flush()
    return _auth_response(customer)


@router.post("/login", response_model=AuthResponse, dependencies=[Depends(limit_auth_attempts)])
async def login(req: LoginRequest, session: SessionDep) -> AuthResponse:
    phone = normalize_vn_phone(req.phone)
    customer = (
        (await session.execute(select(Customer).where(Customer.phone == phone))).scalars().first()
        if phone
        else None
    )
    stored_hash = customer.password_hash if customer is not None else None
    if not verify_password(req.password, stored_hash or _DUMMY_HASH) or not stored_hash:
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)
    return _auth_response(customer)


@router.get("/me", response_model=CustomerOut)
async def get_me(customer: CurrentCustomer) -> CustomerOut:
    return CustomerOut(**serialize_customer(customer))


@router.patch("/me", response_model=CustomerOut)
async def update_me(
    req: ProfileUpdateRequest, customer: CurrentCustomer, session: SessionDep
) -> CustomerOut:
    if req.name is not None:
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Họ tên không được để trống.")
        customer.name = name
    if req.email is not None:
        customer.email = _clean_email(req.email)
    if req.customer_type is not None:
        try:
            customer.customer_type = normalize_customer_type(req.customer_type) or "retail"
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="Loại khách hàng chỉ gồm cá nhân hoặc doanh nghiệp."
            ) from exc

    profile = dict(customer.profile or {})
    for field in PROFILE_TEXT_FIELDS:
        raw = getattr(req, field)
        if raw is None:
            continue
        value = raw.strip()
        if value:
            profile[field] = value
        else:
            profile.pop(field, None)
    customer.profile = profile
    await session.commit()
    await session.refresh(customer)
    return CustomerOut(**serialize_customer(customer))


@router.post("/me/password", status_code=204, dependencies=[Depends(limit_auth_attempts)])
async def change_password(
    req: ChangePasswordRequest, customer: CurrentCustomer, session: SessionDep
) -> None:
    if not verify_password(req.current_password, customer.password_hash):
        raise HTTPException(status_code=400, detail="Mật khẩu hiện tại chưa đúng.")
    if (password_error := validate_password(req.new_password)) is not None:
        raise HTTPException(status_code=422, detail=password_error)
    customer.password_hash = hash_password(req.new_password)
    await session.commit()


@router.get("/me/orders", response_model=CustomerOrdersResponse)
async def my_orders(customer: CurrentCustomer, session: SessionDep) -> CustomerOrdersResponse:
    return CustomerOrdersResponse(items=await list_customer_orders(session, customer.id))
