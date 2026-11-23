import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    turn_id: str
    tool_records: Annotated[list[dict[str, Any]], operator.add]
    guard_retries: int
    guard_result: dict[str, Any]
