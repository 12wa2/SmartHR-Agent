"""Unified RAG indexing and hybrid retrieval pipeline."""

import hashlib
import json
import logging
import time
import uuid
from typing import Any, Dict, List

from src.config import settings

from src.services.rag.bm25_store import bm25_store
from src.services.rag.embedding_service import embedding_service
from src.services.rag.query_rewriter import query_rewriter
from src.services.rag.reranker_service import reranker_service
from src.services.rag.schemas import RagEvidence, RagIndexRequest, RagIndexResponse, RagSearchRequest, RagSearchResponse, RagSource
from src.services.vector_store import vector_store_service

logger = logging.getLogger(__name__)


class RagPipeline:
    """Index and search documents through vector and keyword retrieval."""

    async def index(self, request: RagIndexRequest) -> RagIndexResponse:
        cleaned_chunks = [chunk.strip() for chunk in request.chunks if chunk and chunk.strip()]
        if not cleaned_chunks:
            return RagIndexResponse(
                status="empty",
                collection=request.collection,
                sourceId=request.sourceId,
                chunkIds=[],
            )

        # 内容去重：计算 content hash，若已有相同内容则复用已有 sourceId（更新而非重复索引）
        content_hash = hashlib.md5("".join(cleaned_chunks).encode("utf-8")).hexdigest()
        if request.metadata is None:
            request.metadata = {}
        request.metadata["content_hash"] = content_hash

        existing = vector_store_service.get_by_metadata(
            request.collection, {"content_hash": content_hash}, limit=1
        )
        if existing:
            existing_sid = str(existing[0].get("metadata", {}).get("source_id", ""))
            if existing_sid and existing_sid != str(request.sourceId):
                request = request.model_copy(update={"sourceId": existing_sid})

        chunk_ids = [
            f"{request.sourceType}:{request.sourceId}:chunk:{idx}"
            for idx, _ in enumerate(cleaned_chunks)
        ]
        metadatas = [
            self._build_metadata(request, chunk_id, idx)
            for idx, chunk_id in enumerate(chunk_ids)
        ]
        embeddings = await embedding_service.embed_documents(cleaned_chunks)

        # Chroma add is not idempotent; delete old source chunks first so reindex works
        # even when the new chunk count is smaller than the previous one.
        vector_store_service.delete_where(
            request.collection,
            {"$and": [{"source_type": request.sourceType}, {"source_id": str(request.sourceId)}]},
        )
        bm25_store.delete_by_source(request.collection, request.sourceType, request.sourceId)
        vector_store_service.delete(request.collection, chunk_ids)
        vector_store_service.add(
            collection_name=request.collection,
            documents=cleaned_chunks,
            embeddings=embeddings,
            ids=chunk_ids,
            metadatas=metadatas,
        )
        bm25_store.add(request.collection, cleaned_chunks, chunk_ids, metadatas)

        return RagIndexResponse(
            status="indexed",
            collection=request.collection,
            sourceId=request.sourceId,
            chunkIds=chunk_ids,
        )

    async def search(self, request: RagSearchRequest) -> RagSearchResponse:
        trace_id = str(uuid.uuid4())
        started = time.time()
        normalized_query = self._normalize_query(request.query)
        filters = self._build_filters(request)
        # Multi-query expansion: generate alternative queries for broader recall
        rewritten = await query_rewriter.rewrite(normalized_query)
        all_queries = [normalized_query] + rewritten
        top_k_fetch = max(request.topK * 3, request.topK)

        if len(all_queries) == 1:
            query_embedding = await embedding_service.embed_query(all_queries[0])
            vector_results = vector_store_service.search(
                collection_name=request.collection,
                query_embedding=query_embedding,
                top_k=top_k_fetch,
                filters=filters,
            )
        else:
            vector_results = await self._multi_query_vector_search(
                request.collection, all_queries, top_k_fetch, filters,
            )

        combined_query = " ".join(all_queries)
        keyword_results = bm25_store.search(
            collection=request.collection,
            query=combined_query,
            top_k=top_k_fetch,
            filters=filters,
        )

        merged = self._merge_results(vector_results, keyword_results, request.sourceTypes)

        # 检索失败告警：向量与关键词检索均无结果时记录告警，便于排查知识库缺失
        retrieval_warning = None
        if not merged:
            retrieval_warning = "no_results"
            logger.warning(
                "RAG retrieval returned no results | collection=%s query=%s "
                "vectorCandidates=%d keywordCandidates=%d",
                request.collection, normalized_query,
                len(vector_results), len(keyword_results),
            )

        # Rerank: if a cross-encoder rerank API is configured, re-score the
        # top candidates for higher precision before returning top_k.
        rerank_used = False
        if reranker_service.enabled and len(merged) > 1:
            rerank_pool = merged[: max(request.topK * 3, request.topK)]
            rerank_docs = [s.content for s in rerank_pool]
            rerank_results = await reranker_service.rerank(
                normalized_query, rerank_docs, top_n=request.topK
            )
            if rerank_results:
                rerank_used = True
                reranked: List[RagSource] = []
                for item in rerank_results:
                    idx = item["index"]
                    if idx < len(rerank_pool):
                        source = rerank_pool[idx]
                        source.rerankScore = round(item["score"], 4)
                        source.score = round(item["score"], 4)
                        reranked.append(source)
                sources = self._diversify_by_source(reranked, request.topK, settings.rag_max_chunks_per_source)
            else:
                sources = self._diversify_by_source(merged, request.topK, settings.rag_max_chunks_per_source)
        else:
            sources = self._diversify_by_source(merged, request.topK, settings.rag_max_chunks_per_source)

        retrieval_scores = {
            "vectorCandidates": len(vector_results),
            "keywordCandidates": len(keyword_results),
            "returned": len(sources),
            "retrievalWarning": retrieval_warning,
            "reranked": rerank_used,
            "diversified": settings.rag_max_chunks_per_source > 0,
            "queryRewritten": len(rewritten),
            "latencyMs": round((time.time() - started) * 1000, 2),
            "collection": request.collection,
            "query": normalized_query,
        }
        rank_scores = [
            {
                "chunkId": source.chunkId,
                "score": source.score,
                "vectorScore": source.vectorScore,
                "keywordScore": source.keywordScore,
                "rerankScore": source.rerankScore,
            }
            for source in sources
        ]
        return RagSearchResponse(
            query=normalized_query,
            sources=sources,
            evidence=[self._to_evidence(source, normalized_query) for source in sources],
            traceId=trace_id,
            retrievalScores=retrieval_scores,
            rankScores=rank_scores,
            retrievalMetrics=retrieval_scores,
            retrievalWarning=retrieval_warning,
        )

    async def _multi_query_vector_search(
        self,
        collection: str,
        queries: List[str],
        top_k: int,
        filters: Dict[str, Any] | None,
    ) -> List[Dict[str, Any]]:
        """Run vector search for each query and merge by best distance per chunk."""
        seen: Dict[str, Dict[str, Any]] = {}
        for q in queries:
            q_embedding = await embedding_service.embed_query(q)
            partial = vector_store_service.search(
                collection_name=collection,
                query_embedding=q_embedding,
                top_k=top_k,
                filters=filters,
            )
            for item in partial:
                cid = item.get("id")
                if not cid:
                    continue
                existing = seen.get(cid)
                if existing is None:
                    seen[cid] = item
                else:
                    old_dist = existing.get("distance")
                    new_dist = item.get("distance")
                    if new_dist is not None and (old_dist is None or new_dist < old_dist):
                        seen[cid] = item
        return list(seen.values())

    def _normalize_query(self, query: str) -> str:
        return " ".join((query or "").strip().split())

    def _to_evidence(self, source: RagSource, query: str) -> RagEvidence:
        return RagEvidence(
            sourceType=source.sourceType,
            sourceId=source.sourceId,
            title=source.title,
            chunkId=source.chunkId,
            score=source.score,
            text=source.content,
            highlight=self._highlight(source.content, query),
            metadata=source.metadata,
        )

    def _highlight(self, text: str, query: str) -> str:
        if not text:
            return ""
        tokens = [token for token in query.split() if len(token) >= 2]
        if not tokens:
            return text[:180]
        lower_text = text.lower()
        for token in tokens:
            idx = lower_text.find(token.lower())
            if idx >= 0:
                start = max(0, idx - 60)
                end = min(len(text), idx + len(token) + 120)
                return text[start:end]
        return text[:180]

    def _build_metadata(self, request: RagIndexRequest, chunk_id: str, idx: int) -> Dict[str, Any]:
        metadata = {
            **request.metadata,
            "companyId": request.companyId,
            "company_id": request.companyId,
            "sourceType": request.sourceType,
            "source_type": request.sourceType,
            "sourceId": request.sourceId,
            "source_id": request.sourceId,
            "chunkId": chunk_id,
            "chunk_id": chunk_id,
            "chunkIndex": idx,
            "title": request.title,
        }
        return {
            key: self._metadata_value(value)
            for key, value in metadata.items()
            if value is not None
        }

    def _metadata_value(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)):
            return value
        return json.dumps(value, ensure_ascii=False, default=str)

    def _build_filters(self, request: RagSearchRequest) -> Dict[str, Any] | None:
        filters = {}
        if request.companyId:
            filters["company_id"] = request.companyId
        return filters or None

    def _merge_results(
        self,
        vector_results: List[Dict[str, Any]],
        keyword_results: List[Dict[str, Any]],
        source_types: List[str],
    ) -> List[RagSource]:
        by_id: Dict[str, Dict[str, Any]] = {}
        for item in vector_results:
            chunk_id = item.get("id")
            if not chunk_id:
                continue
            metadata = item.get("metadata") or {}
            source_type = metadata.get("sourceType") or metadata.get("source_type")
            if source_types and source_type not in source_types:
                continue
            distance = item.get("distance")
            vector_score = max(0.0, 1.0 - float(distance)) if distance is not None else 0.0
            by_id.setdefault(chunk_id, {
                "id": chunk_id,
                "document": item.get("document", ""),
                "metadata": metadata,
                "vectorScore": vector_score,
                "keywordScore": 0.0,
            })
        max_keyword = max([item.get("keywordScore", 0.0) for item in keyword_results] or [0.0])
        for item in keyword_results:
            chunk_id = item.get("id")
            if not chunk_id:
                continue
            metadata = item.get("metadata") or {}
            source_type = metadata.get("sourceType") or metadata.get("source_type")
            if source_types and source_type not in source_types:
                continue
            normalized_keyword = (item.get("keywordScore", 0.0) / max_keyword) if max_keyword > 0 else 0.0
            current = by_id.setdefault(chunk_id, {
                "id": chunk_id,
                "document": item.get("document", ""),
                "metadata": metadata,
                "vectorScore": 0.0,
                "keywordScore": 0.0,
            })
            current["keywordScore"] = max(current.get("keywordScore", 0.0), normalized_keyword)

        sources = []
        for item in by_id.values():
            metadata = item.get("metadata") or {}
            vector_score = float(item.get("vectorScore") or 0.0)
            keyword_score = float(item.get("keywordScore") or 0.0)
            score = 0.7 * vector_score + 0.3 * keyword_score
            sources.append(RagSource(
                sourceType=metadata.get("sourceType") or metadata.get("source_type") or "unknown",
                sourceId=str(metadata.get("sourceId") or metadata.get("source_id") or ""),
                chunkId=str(metadata.get("chunkId") or metadata.get("chunk_id") or item.get("id")),
                title=str(metadata.get("title") or metadata.get("filename") or ""),
                content=item.get("document", ""),
                text=item.get("document", ""),
                highlight=self._highlight(item.get("document", ""), " ".join(source_types)),
                score=round(score, 4),
                vectorScore=round(vector_score, 4),
                keywordScore=round(keyword_score, 4),
                metadata=metadata,
            ))
        sources.sort(key=lambda source: source.score, reverse=True)
        return sources



    def _diversify_by_source(
        self,
        sources: List[RagSource],
        top_k: int,
        max_per_source: int,
    ) -> List[RagSource]:
        """Limit chunks per source document so topK spans multiple documents.

        Greedily walks the score-sorted list and caps each sourceId at
        ``max_per_source`` chunks, improving result diversity. Set
        ``max_per_source <= 0`` to disable.
        """
        if max_per_source <= 0 or not sources:
            return sources[:top_k]
        result: List[RagSource] = []
        source_counts: Dict[str, int] = {}
        for source in sources:
            sid = source.sourceId or source.chunkId
            if source_counts.get(sid, 0) < max_per_source:
                result.append(source)
                source_counts[sid] = source_counts.get(sid, 0) + 1
            if len(result) >= top_k:
                break
        return result[:top_k]

rag_pipeline = RagPipeline()
