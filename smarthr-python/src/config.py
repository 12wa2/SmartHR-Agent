# SmartHR Python 服务配置

import logging
import os
from pydantic_settings import BaseSettings
from typing import Optional
logger = logging.getLogger(__name__)



def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseSettings):
    # 应用配置
    app_name: str = "SmartHR Python AI 服务"
    environment: str = os.getenv("ENVIRONMENT", "development")
    debug: bool = env_bool("DEBUG", os.getenv("ENVIRONMENT", "development").lower() != "production")
    host: str = "0.0.0.0"
    port: int = 8001

    # CORS：Python 服务不直接面向浏览器，默认不放行任何跨域来源。
    # 如确需放行，用逗号分隔在 PYTHON_CORS_ORIGINS 中配置具体来源（不要使用 *）。
    cors_allow_origins: str = os.getenv("PYTHON_CORS_ORIGINS", "")

    @property
    def cors_origin_list(self) -> list:
        """将逗号分隔的 CORS 来源解析为列表（去空白、去空项）。"""
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    # LLM 配置 - 统一接口
    llm_provider: str = os.getenv("LLM_PROVIDER", "deepseek")
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4-turbo-preview")

    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-3-sonnet-20240229")

    # LLM 调用超时与重试（交互式调用默认 20s 快速降级；报告生成等非交互调用传更长超时）
    llm_request_timeout: int = int(os.getenv("LLM_REQUEST_TIMEOUT", "20"))
    llm_max_retries: int = int(os.getenv("LLM_MAX_RETRIES", "1"))

    # Embedding / rerank 配置。生产演示必须使用本地 BGE，mock 仅允许开发模式显式启用。
    embedding_provider: str = os.getenv("EMBEDDING_PROVIDER", "mock")
    embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "")
    embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", "")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "bge-base-zh-v1.5")
    embedding_dimensions: int = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))
    local_bge_model_path: str = os.getenv("LOCAL_BGE_MODEL_PATH", "/opt/smarthr/models/bge-base-zh-v1.5")
    allow_mock_embedding: bool = env_bool(
        "ALLOW_MOCK_EMBEDDING",
        os.getenv("ENVIRONMENT", "development").lower() != "production",
    )
    rerank_provider: str = os.getenv("RERANK_PROVIDER", "hybrid")
    rerank_api_key: str = os.getenv("RERANK_API_KEY", "")
    rerank_base_url: str = os.getenv("RERANK_BASE_URL", "")
    rerank_model: str = os.getenv("RERANK_MODEL", "bge-reranker-v2-m3")
    rerank_top_n: int = int(os.getenv("RERANK_TOP_N", "20"))
    # Query rewrite (multi-query expansion) for broader retrieval recall.
    # Disabled by default to avoid extra LLM latency; enable when recall matters.
    query_rewrite_enabled: bool = env_bool("QUERY_REWRITE_ENABLED", False)
    query_rewrite_count: int = int(os.getenv("QUERY_REWRITE_COUNT", "3"))

    # RAG 评测配置。默认使用本地启发式评测；完整 RAGas 需要手动选择或设置 RAGAS_MODE=ragas。
    ragas_mode: str = os.getenv("RAGAS_MODE", "heuristic")
    ragas_threshold: float = float(os.getenv("RAGAS_THRESHOLD", "0.70"))
    ragas_llm_provider: str = os.getenv("RAGAS_LLM_PROVIDER", os.getenv("LLM_PROVIDER", "deepseek"))
    ragas_llm_api_key: str = os.getenv("RAGAS_LLM_API_KEY", "")
    ragas_llm_base_url: str = os.getenv("RAGAS_LLM_BASE_URL", "")
    ragas_llm_model: str = os.getenv("RAGAS_LLM_MODEL", "")
    ragas_timeout_seconds: float = float(os.getenv("RAGAS_TIMEOUT_SECONDS", "120"))

    # 可选 MCP HTTP 网关配置；未启用时内部 tools/skills 继续工作
    mcp_enabled: bool = os.getenv("MCP_ENABLED", "false").lower() == "true"
    mcp_gateway_url: str = os.getenv("MCP_GATEWAY_URL", "")
    mcp_timeout_seconds: float = float(os.getenv("MCP_TIMEOUT_SECONDS", "3"))
    expose_internal_rag_tools: bool = env_bool("EXPOSE_INTERNAL_RAG_TOOLS", False)

    # Chroma 向量数据库
    chroma_host: str = os.getenv("CHROMA_HOST", "localhost")
    chroma_port: int = int(os.getenv("CHROMA_PORT", "8000"))
    chroma_persist_directory: str = os.getenv("CHROMA_PERSIST_DIR", "./chroma_data")

    # RAG 分块配置（字符级，结构感知切分）
    rag_chunk_size: int = int(os.getenv("RAG_CHUNK_SIZE", "1000"))
    rag_chunk_overlap: int = int(os.getenv("RAG_CHUNK_OVERLAP", "100"))
    rag_max_chunks_per_source: int = int(os.getenv("RAG_MAX_CHUNKS_PER_SOURCE", "3"))
    ragas_generate_answers: bool = env_bool("RAGAS_GENERATE_ANSWERS", True)

    # Redis 配置
    redis_host: str = os.getenv("REDIS_HOST", "localhost")
    redis_port: int = int(os.getenv("REDIS_PORT", "6379"))
    redis_db: int = int(os.getenv("REDIS_DB", "0"))


    # MySQL database
    db_host: str = os.getenv('DB_HOST', 'localhost')
    db_port: int = int(os.getenv('DB_PORT', '3306'))
    db_user: str = os.getenv('DB_USER', 'smarthr')
    db_password: str = os.getenv('DB_PASSWORD', 'smarthr123')
    db_name: str = os.getenv('DB_NAME', 'smarthr')

    @property
    def database_url(self) -> str:
        return f'mysql+aiomysql://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4'

    # JWT config (HS256 + userId/role/companyId claims)
    jwt_secret: str = os.getenv('JWT_SECRET', '')
    jwt_expiration_seconds: int = int(os.getenv('JWT_EXPIRATION', '86400'))

    # LangSmith 可观测性配置(可选;在 https://smith.langchain.com 注册获取 API Key)
    langsmith_api_key: str = os.getenv("LANGSMITH_API_KEY", "")
    langsmith_project: str = os.getenv("LANGSMITH_PROJECT", "smarthr")
    langsmith_tracing: bool = env_bool("LANGSMITH_TRACING", False)
    langsmith_endpoint: str = os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"

settings = Settings()

# 将 LangSmith 配置注入 OS 环境变量，供 LangChain / LangGraph 自动采集 trace
if settings.langsmith_tracing and settings.langsmith_api_key:
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"] = settings.langsmith_api_key
    os.environ["LANGCHAIN_PROJECT"] = settings.langsmith_project
    os.environ["LANGCHAIN_ENDPOINT"] = settings.langsmith_endpoint
    logger.info(f"[config] LangSmith tracing enabled, project={settings.langsmith_project}")

