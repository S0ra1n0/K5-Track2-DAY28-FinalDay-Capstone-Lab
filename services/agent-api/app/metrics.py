from prometheus_client import Counter, Histogram

CHATS = Counter("day28_agent_chats_total", "Số lượt chat theo kết quả", ["outcome"])
CHAT_SECONDS = Histogram("day28_agent_chat_seconds", "Thời gian xử lý một lượt chat",
                         buckets=(1, 2, 5, 10, 20, 30, 60, 120))
DENIED = Counter("day28_agent_tool_denied_total", "Công cụ bị từ chối theo vai trò", ["tool", "role"])
TOOL_CALLS = Counter("day28_agent_tool_calls_total", "Số lần gọi công cụ", ["tool", "outcome"])
