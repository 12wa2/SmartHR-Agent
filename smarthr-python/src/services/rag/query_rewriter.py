# -*- coding: utf-8 -*-
"""Query rewriter for multi-query retrieval expansion.

When enabled, uses the LLM to generate alternative phrasings of the user's
query. Each variant is embedded and searched separately, then results are
merged - improving recall when the candidate's answer uses different
vocabulary than the knowledge base documents.

Disabled by default (QUERY_REWRITE_ENABLED=false) to avoid extra LLM latency.
"""

import logging
from typing import List

from src.config import settings
logger = logging.getLogger(__name__)



class QueryRewriter:
    """Generate alternative query phrasings via LLM for broader retrieval recall."""

    @property
    def enabled(self) -> bool:
        return bool(getattr(settings, "query_rewrite_enabled", False))

    def _count(self) -> int:
        return max(1, int(getattr(settings, "query_rewrite_count", 3)))

    async def rewrite(self, query: str) -> List[str]:
        """Return alternative queries (not including the original).

        Returns an empty list when disabled or on any failure, so the caller
        can safely fall back to single-query retrieval.
        """
        if not self.enabled or not query.strip():
            return []

        n = self._count()
        system_prompt = (
            "You are a search query rewriter for an HR knowledge base. "
            f"Given a query, generate {n} alternative phrasings that could "
            "match different documents about the same topic. "
            "Use different vocabulary, synonyms, or perspectives. "
            "Return one query per line. No numbering, no bullets, no explanations."
        )

        try:
            from src.services.llm_service import llm_service

            result = await llm_service.agenerate(
                prompt=f"Query: {query}",
                system_prompt=system_prompt,
            )
            lines = [
                line.strip()
                for line in result.strip().splitlines()
                if line.strip() and line.strip() != query.strip()
            ]
            return lines[:n]
        except Exception as exc:
            logger.warning(f"[query_rewriter] LLM rewrite failed, using original query only: {exc}")
            return []


query_rewriter = QueryRewriter()
