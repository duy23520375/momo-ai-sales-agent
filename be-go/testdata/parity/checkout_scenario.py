"""Kịch bản K5 chốt đơn 2 bước với model kịch bản cố định: graph LangGraph (Python) vs Runner (Go).

Hai bên nhận cùng chuỗi tin nhắn + cùng kịch bản LLM; so tool_records (ok/error/output chính),
câu trả lời đã qua Guardrail và kết quả guardrail. Chạy trong be/ (PYTHONPATH=.).
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import sys
from typing import Any
from uuid import uuid4

import httpx
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import text

from app.agent.graph import _fetch_live_draft_discounts, _fetch_live_order_statuses, build_graph
from app.agent.tools import TOOLS_BY_NAME
from app.db import SessionLocal
from app.services.account_store import load_customer_context

GO = "http://127.0.0.1:8002"
RESULTS: list[bool] = []


class ScriptedLLM:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []

    async def ainvoke(self, _messages: list[Any]) -> AIMessage:
        if not self.steps:
            return AIMessage(content="[SCRIPT] hết kịch bản")
        step = self.steps.pop(0)
        return AIMessage(content=step.get("text", ""), tool_calls=[
            {"name": tc["name"], "args": tc["args"], "id": f"call_{uuid4().hex[:8]}_{i}"}
            for i, tc in enumerate(step.get("tool_calls", []))
        ])


_DYN = {"created_at", "id", "remaining_stock", "vietqr_url", "url", "add_info", "turn_id", "tool_call_id",
        "related", "customer_name"}


def norm(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: norm(x) for k, x in sorted(v.items()) if k not in _DYN}
    if isinstance(v, list):
        return [norm(x) for x in v]
    if isinstance(v, str):
        return re.sub(r"\b(DH|AP|BH)-\d{4,}\b", r"\1-X", v)
    return v


def check(name: str, py: Any, go: Any) -> None:
    ok = norm(py) == norm(go)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        print("   py:", json.dumps(norm(py), ensure_ascii=False)[:1400])
        print("   go:", json.dumps(norm(go), ensure_ascii=False)[:1400])


async def main() -> int:
    async with SessionLocal() as s:
        sku, price = (await s.execute(text(
            "SELECT sku, price FROM products WHERE stock >= 20 AND price < 700000 ORDER BY sku LIMIT 1"))).one()
    total = price * 2
    vnd = f"{total:,}".replace(",", ".")
    phone = "09" + "".join(random.choice("0123456789") for _ in range(8))
    items = [{"sku": sku, "qty": 2}]
    order_args = {"name": "Nguyễn An", "phone": phone, "address": "12 Lê Lợi, Quận 1, TP.HCM", "items": items,
                  "payment_method": "vietqr", "confirmed_by_user": True}
    summary = (f"Dạ em tóm tắt đơn: 2 x {sku}, tổng {vnd}₫. Người nhận Nguyễn An, SĐT {phone}, "
               f"địa chỉ 12 Lê Lợi, Quận 1, TP.HCM, thanh toán chuyển khoản VietQR. Anh/chị xác nhận giúp em nhé?")
    conversation = [
        ("chốt luôn 2 cái " + sku, [{"tool_calls": [{"name": "create_order_with_qr", "args": order_args}]},
                                    {"text": "Dạ em chưa tạo đơn được, em gửi tóm tắt trước ạ."}]),
        (f"báo giá 2 cái {sku}, giao 12 Lê Lợi Q1 HCM, tên Nguyễn An, sđt {phone}, chuyển khoản",
         [{"tool_calls": [{"name": "calculate_quote", "args": {"items": items}}]}, {"text": summary}]),
        ("ok chốt", [{"tool_calls": [{"name": "create_order_with_qr", "args": order_args}]},
                     {"text": "Em đã tạo đơn rồi ạ."}]),
        ("chốt", [{"tool_calls": [{"name": "create_order_with_qr", "args": order_args}]},
                  {"text": "Dạ đơn trước đã được tạo rồi ạ."}]),
        ("giá bao nhiêu vậy", [{"text": "Dạ giá 99.999₫ ạ."}, {"text": "Dạ giá 88.888₫ ạ."}]),
        ("cho xem đơn", [{"tool_calls": [{"name": "verify_and_lookup_order",
                                          "args": {"order_code": "DH-0001", "phone": "0900000000"}}]},
                         {"text": "Dạ em chưa xác thực được đơn ạ."}]),
        ("xin giảm 15% cho giỏ này", [{"tool_calls": [{"name": "request_owner_approval",
                                                       "args": {"kind": "b2b_discount", "summary": "Khách xin 15%",
                                                                "requested_discount_pct": 15}}]},
                                      {"text": "Dạ em đã gửi yêu cầu chủ shop ạ."}]),
        ("lỗi phím", [{"tool_calls": [{"name": "upsert_support_ticket",
                                       "args": {"summary": "Phím bị kẹt", "priority": "cao"}}]},
                      {"text": "Dạ em rất tiếc, em đã tạo phiếu BH-9999 ạ."}]),
        ("6 lần tìm", [{"tool_calls": [{"name": "search_faq", "args": {"query": f"q{i}"}} for i in range(4)]},
                       {"tool_calls": [{"name": "search_faq", "args": {"query": "x"}}]},
                       {"tool_calls": [{"name": "search_faq", "args": {"query": "y"}}]},
                       {"tool_calls": [{"name": "search_faq", "args": {"query": "z"}}]},
                       {"text": "Dạ em tổng hợp ạ."}]),
    ]

    llm = ScriptedLLM()
    graph = build_graph(llm=llm, tools_by_name=TOOLS_BY_NAME, checkpointer=MemorySaver(),
                        order_status_fetcher=_fetch_live_order_statuses, customer_fetcher=load_customer_context,
                        draft_discount_fetcher=_fetch_live_draft_discounts)
    tag = random.randint(10**6, 10**7)
    sid_py, sid_go = f"k5co-py-{tag}", f"k5co-go-{tag}"
    async with httpx.AsyncClient(timeout=60) as c:
        for i, (msg, script) in enumerate(conversation):
            llm.steps = json.loads(json.dumps(script))
            turn_id = uuid4().hex
            state = await graph.ainvoke(
                {"messages": [HumanMessage(content=msg)], "turn_id": turn_id, "guard_retries": 0},
                config={"configurable": {"thread_id": sid_py, "customer_id": None, "password_tag": None},
                        "recursion_limit": 25})
            py_recs = [{"name": r["name"], "ok": r["ok"], "output": r["output"]}
                       for r in state["tool_records"] if r["turn_id"] == turn_id]
            gr = state.get("guard_result", {})
            py = {"text": state["messages"][-1].content, "records": py_recs,
                  "guardrail": {k: gr.get(k) for k in ("passed", "violations", "retried")}}
            go_raw = (await c.post(f"{GO}/api/_spike/scripted",
                                   json={"session_id": sid_go, "message": msg, "script": script})).json()
            go = {"text": go_raw["text"], "guardrail": go_raw["guardrail"],
                  "records": [{"name": r["name"], "ok": r["ok"], "output": r["output"]} for r in go_raw["records"]]}
            if i == 8:  # D16: Go chặn call thứ 7 trước khi chạy; Python chạy hết batch.
                py["records"] = py["records"][:6]
                go["records"] = go["records"][:6]
            check(f"lượt {i + 1}: {msg[:40]}", py, go)
            print("     →", [(r["name"], r["ok"], r["output"].get("error") or r["output"].get("order_code") or r["output"].get("code")) for r in go["records"]], go["text"][:90])
    print(f"{sum(RESULTS)}/{len(RESULTS)} PASS")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
