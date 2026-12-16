import os


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


JWT_SECRET = env("JWT_SECRET")
JWT_ISS = "vin-day28"
JWT_TTL = 3600
USERS = {"analyst": env("ANALYST_PASSWORD"), "viewer": env("VIEWER_PASSWORD")}

LITELLM_URL = env("LITELLM_URL", "http://litellm:4000").rstrip("/")
LITELLM_AGENT_KEY = env("LITELLM_AGENT_KEY")
LLM_ALIAS = env("LLM_ALIAS", "llm")
LLM_MAX_TOKENS = int(env("LLM_MAX_TOKENS", "2048"))  # >= 1024: tránh content rỗng do suy luận ẩn

MCP_MODE = env("MCP_MODE", "litellm")  # litellm | direct
MCP_URLS = {
    "data": env("MCP_DATA_URL", "http://mcp-data:8000/mcp"),
    "knowledge": env("MCP_KNOWLEDGE_URL", "http://mcp-knowledge:8000/mcp"),
    "actions": env("MCP_ACTIONS_URL", "http://mcp-actions:8000/mcp"),
}
LITELLM_MCP_URL = env("LITELLM_MCP_URL", f"{LITELLM_URL}/mcp")
# Header chuyển tiếp JWT người dùng tới từng MCP server qua LiteLLM (Gateway chốt ở docs/CONTRACTS.md mục 4)
LITELLM_MCP_AUTH_HEADER = env("LITELLM_MCP_AUTH_HEADER", "x-mcp-{server}-authorization")

RESEARCH_URL = env("RESEARCH_AGENT_URL", "http://research-agent:8000").rstrip("/")
A2A_TOKEN = env("A2A_TOKEN")
SANDBOX_URL = env("SANDBOX_URL", "http://sandbox-runner:8000").rstrip("/")
SANDBOX_TOKEN = env("SANDBOX_TOKEN")
AGENT_DB_URL = env("AGENT_DB_URL")

LANGFUSE_ON = bool(env("LANGFUSE_PUBLIC_KEY") and env("LANGFUSE_SECRET_KEY"))
RECURSION_LIMIT = int(env("RECURSION_LIMIT", "30"))
PROPAGATE_TRACEPARENT = env("PROPAGATE_TRACEPARENT", "0") == "1"
