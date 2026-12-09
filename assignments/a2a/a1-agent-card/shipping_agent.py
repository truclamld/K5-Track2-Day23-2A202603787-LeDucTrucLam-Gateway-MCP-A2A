"""BÀI A1 — Agent Card & task một lượt: AGENT VẬN CHUYỂN của team Logistics.

Bối cảnh: agent CSKH cần tra cứu vận đơn. Team Logistics công bố "shipping-agent" qua A2A.
Agent khác không thấy code hay dữ liệu bên trong — chỉ thấy Agent Card và trạng thái task.

Việc cần làm (tìm các chỗ TODOOO):
  1. make_agent_card(base_url)   khai báo Agent Card đúng hợp đồng trong README
  2. ShippingExecutor.execute()  xử lý MỘT yêu cầu tra cứu, kết thúc task ở đúng trạng thái

Chạy thử:  python shipping_agent.py           → http://127.0.0.1:9101/.well-known/agent-card.json
Tự chấm:   pytest -v                           (trong thư mục này)
"""

from __future__ import annotations

import re

import uvicorn
from a2a.helpers import get_message_text, new_data_part, new_task_from_user_message, new_text_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentProvider, AgentSkill, TaskState
from starlette.applications import Starlette

PORT = 9101
TRACKING_RE = re.compile(r"VD-\d+")

# "Database" của team Logistics — agent bên ngoài không đọc trực tiếp được
SHIPMENTS: dict[str, dict[str, str]] = {
    "VD-1001": {"status": "in_transit", "location": "Kho Bắc Ninh", "eta": "2026-12-10"},
    "VD-1002": {"status": "delivered", "location": "Q.1, TP.HCM", "eta": "2026-12-05"},
    "VD-1003": {"status": "pending_pickup", "location": "Shop Hà Đông", "eta": "2026-12-12"},
}


def make_agent_card(base_url: str) -> AgentCard:
    """Hợp đồng công khai của agent. Xem bảng yêu cầu trong README (mục A1).

    Gợi ý: so sánh với AGENT_CARD trong 04-platform/4d-a2a/refund_agent.py — cần thêm
    provider, output mode JSON và một skill "shipping.track".
    """
    # DONE A1.1: trả về AgentCard(...) với name="shipping-agent", version semver, provider,
    #            default_input_modes / default_output_modes, capabilities, supported_interfaces
    #            (JSONRPC, url=base_url, protocol_version="1.0") và skill "shipping.track".
    return AgentCard(
        name="shipping-agent",
        description="Tra cứu trạng thái, vị trí và ngày giao dự kiến của vận đơn",
        version="1.2.0",
        provider=AgentProvider(organization="Logistics", url="https://logistics.example.com"),
        default_input_modes = ["text/plain"],
        default_output_modes = ["text/plain", "application/json"],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[AgentInterface(protocol_binding="JSONRPC", url=base_url, protocol_version="1.0")],
        skills=[
            AgentSkill(
                id="shipping.track",
                name="Tra cứu vận đơn",
                description="Tra cứu vận đơn cho 1 đơn hàng",
                tags=["shipping","tracking"],
                examples=["Đơn hàng VD-001 đang vận chuyển"]
            )
        ]
    )


class ShippingExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        text = get_message_text(context.message)
        task = context.current_task
        if task is None:
            task = new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue=event_queue, task_id=task.id, context_id=task.context_id)

        def reply(msg: str):
            return new_text_message(msg, context_id=task.context_id, task_id=task.id)

        # DONE A1.2: hoàn thành luồng xử lý, mỗi nhánh kết thúc task bằng MỘT trạng thái cuối:
        #   - text không có mã vận đơn (TRACKING_RE)  → updater.reject(...)   (ngoài skill)
        #   - có mã nhưng không có trong SHIPMENTS     → updater.failed(...)  (nêu mã trong thông báo)
        #   - tìm thấy → updater.add_artifact(name="shipment", parts=[data part JSON, text part tóm tắt])
        #               rồi updater.complete(...)
        #   Data part: {"tracking_id": ..., "status": ..., "location": ..., "eta": ...}
        #   Hàm hữu ích: new_data_part(dict, media_type="application/json"), new_text_part(text=...)
        have_tracking_id = TRACKING_RE.search(text)
        #Not found in text
        if have_tracking_id is None:
            await updater.reject(reply("Vui lòng cung cấp mã vận đơn dạng VD-1001."))
            return
        tracking_id = have_tracking_id.group()
        #Found but not assigned to any shipments
        shipment = SHIPMENTS.get(tracking_id)
        if shipment is None:
            await updater.failed(reply(f"Không tìm thấy vận đơn {tracking_id}."))
            return
        #Found shipment
        shipment_data = new_data_part(
            {"tracking_id": tracking_id, **shipment}, media_type="application/json"
        )
        shipment_text = new_text_part(
            text=(
                f"Vận đơn {tracking_id} có trạng thái {shipment['status']}, "
                f"vị trí ghi nhận là {shipment['location']}, "
                f"dự kiến giao ngày {shipment['eta']}."
            )
        )
        await updater.add_artifact(name="shipment", parts=[shipment_data, shipment_text])
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("Task một lượt, không hỗ trợ huỷ")


# ---- Phần khung, không cần sửa ---------------------------------------------------------
def build_app(base_url: str = f"http://127.0.0.1:{PORT}") -> Starlette:
    card = make_agent_card(base_url)
    handler = DefaultRequestHandler(agent_executor=ShippingExecutor(), task_store=InMemoryTaskStore(),
                                    agent_card=card)
    return Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])


if __name__ == "__main__":
    uvicorn.run(build_app(), host="127.0.0.1", port=PORT, log_level="warning")
