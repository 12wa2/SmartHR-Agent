# -*- coding: utf-8 -*-
"""Reranker service for cross-encoder re-scoring of retrieval candidates.

Supports any Cohere/Jina-compatible rerank API. When RERANK_PROVIDER is
"none" or "hybrid" (the default), reranking is skipped and the caller
falls back to the original hybrid fusion scores.
"""

import logging
import httpx
from typing import Any, Dict, List, Optional

from src.config import settings
logger = logging.getLogger(__name__)



class RerankerService:
    """Re-rank retrieved documents by query relevance via a cross-encoder API."""

    def __init__(self):
        self._enabled: Optional[bool] = None

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        provider = str(getattr(settings, "rerank_provider", "none") or "none").lower()
        self._enabled = provider not in ("", "none", "hybrid", "off", "false")
        return self._enabled

    def _api_key(self) -> str:
        return (
            getattr(settings, "rerank_api_key", "")
            or getattr(settings, "embedding_api_key", "")
            or getattr(settings, "deepseek_api_key", "")
        )

    def _base_url(self) -> str:
        return str(getattr(settings, "rerank_base_url", "") or "")

    def _model(self) -> str:
        return str(getattr(settings, "rerank_model", "") or "")

    async def rerank(
        self,
        query: str,
        documents: List[str],
        top_n: Optional[int] = None,
    ) -> Optional[List[Dict[str, Any]]]:
        """Rerank *documents* by relevance to *query*.

        Returns a list of ``{"index": int, "score": float}`` sorted by
        relevance (most relevant first), or ``None`` when reranking is
        disabled or fails — the caller should then keep original scores.
        """
        if not self.enabled or not documents or not query:
            return None

        base_url = self._base_url()
        api_key = self._api_key()
        if not base_url or not api_key:
            return None

        top_n = top_n or len(documents)
        payload = {
            "model": self._model(),
            "query": query,
            "documents": documents,
            "top_n": top_n,
            "return_documents": False,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    base_url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()

            results = self._extract_results(data)
            if not results:
                return None

            return [
                {"index": r["index"], "score": float(r["relevance_score"])}
                for r in results
            ]
        except Exception as exc:
            logger.warning(f"[reranker] rerank API failed, falling back to hybrid scores: {exc}")
            return None

    @staticmethod
    def _extract_results(data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract result list from various rerank API response shapes."""
        # Cohere / Jina style: {"results": [{"index": 0, "relevance_score": 0.9}]}
        results = data.get("results")
        if isinstance(results, list):
            return results

        # DashScope style: {"output": {"results": [...]}}
        output = data.get("output")
        if isinstance(output, dict):
            results = output.get("results")
            if isinstance(results, list):
                return results

        # Fallback: top-level list
        if isinstance(data, list):
            return data

        return []


reranker_service = RerankerService()
