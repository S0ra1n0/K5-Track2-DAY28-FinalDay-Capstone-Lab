"""Langfuse (trace `agent-chat`, session `<sub>:<thread>`). Mọi lỗi Langfuse bị nuốt: không được làm hỏng /chat."""
import contextlib
import logging

from . import config

log = logging.getLogger("obs")
_lf = None


class _T:
    """Kết quả trả cho agent: header traceparent, config (callbacks), done(out)."""
    def __init__(self):
        self.headers, self.config, self._span = None, {}, None

    def done(self, out: dict):
        try:
            if self._span is not None:
                self._span.update(output={"status": out.get("status"), "tool_calls": out.get("tool_calls"),
                                          "denied_tools": out.get("denied_tools")})
        except Exception:  # noqa: BLE001
            pass


def init():
    global _lf
    if not config.LANGFUSE_ON:
        log.info("Langfuse tắt (thiếu khóa)")
        return
    try:
        from langfuse import Langfuse
        _lf = Langfuse(timeout=5)
    except Exception as e:  # noqa: BLE001
        log.warning("Langfuse init lỗi: %s", type(e).__name__)


def flush():
    try:
        if _lf:
            _lf.flush()
    except Exception:  # noqa: BLE001
        pass


def shutdown():
    try:
        if _lf:
            _lf.flush()
    except Exception:  # noqa: BLE001
        pass


@contextlib.contextmanager
def trace_chat(user, thread_id: str, message: str):
    t = _T()
    stack = contextlib.ExitStack()
    try:
        if _lf is not None:
            from langfuse import propagate_attributes
            from langfuse.langchain import CallbackHandler
            from opentelemetry import trace as ot
            stack.enter_context(propagate_attributes(
                trace_name="agent-chat", session_id=f"{user.sub}:{thread_id}", user_id=user.sub,
                metadata={"role": user.role}))
            t._span = stack.enter_context(_lf.start_as_current_observation(
                name="chat", as_type="span", input={"message": message[:2000]}))
            t.config = {"callbacks": [CallbackHandler()]}
            ctx = ot.get_current_span().get_span_context()
            # LiteLLM nối span vào cùng trace nhưng ghi đè tên trace thành `litellm-acompletion`; mặc định TẮT
            # để trace luôn tên `agent-chat` (bật bằng PROPAGATE_TRACEPARENT=1 nếu muốn gộp trace).
            if ctx.is_valid and config.PROPAGATE_TRACEPARENT:
                t.headers = {"traceparent": f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-01"}
    except Exception as e:  # noqa: BLE001
        log.warning("Langfuse trace lỗi: %s", type(e).__name__)
        t.config, t.headers = {}, None
    try:
        yield t
    finally:
        try:
            stack.close()
        except Exception:  # noqa: BLE001
            pass
