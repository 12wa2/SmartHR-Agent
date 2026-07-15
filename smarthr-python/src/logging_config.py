"""Structured logging configuration with session context support."""

import logging
import sys
from contextvars import ContextVar

# Context variables for request-scoped tracing
session_id_ctx: ContextVar[str] = ContextVar("session_id", default="-")
agent_name_ctx: ContextVar[str] = ContextVar("agent_name", default="-")


class ContextFilter(logging.Filter):
    """Inject session_id and agent_name into every log record."""

    def filter(self, record):
        record.session_id = session_id_ctx.get()
        record.agent_name = agent_name_ctx.get()
        return True


def setup_logging(level: str = "INFO"):
    """Configure structured logging with session/agent context."""
    root = logging.getLogger()
    if root.handlers:
        return  # already configured
    handler = logging.StreamHandler(sys.stderr)
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s [sid=%(session_id)s agent=%(agent_name)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(fmt)
    handler.addFilter(ContextFilter())
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))


def set_session_context(session_id: str = "", agent_name: str = ""):
    """Set session/agent context for the current async task."""
    if session_id:
        session_id_ctx.set(session_id)
    if agent_name:
        agent_name_ctx.set(agent_name)
