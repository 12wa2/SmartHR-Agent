"""Knowledge base API: document CRUD + search.

Knowledge base API + AI logic.
- MySQL: document metadata (KnowledgeDocument) - replaces Redis doc storage
- Redis: content preview cache (first 10k chars)
- Chroma: vector embeddings for semantic search
- File validation: extension whitelist + magic number
"""

import logging
import json
import os
import tempfile
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, get_current_user, require_role
from src.db.database import get_db
from src.db.models import KnowledgeDocument
from src.response import UnifiedError, success
from src.services.document_processor import document_processor
from src.services.knowledge_retriever import knowledge_retriever
from src.services.redis_service import redis_service
logger = logging.getLogger(__name__)


router = APIRouter(tags=["Knowledge"])

KNOWLEDGE_EXTENSIONS = {"pdf", "docx", "doc", "txt", "md"}
MAGIC_PDF = b"\x25\x50\x44\x46"
MAGIC_ZIP = b"\x50\x4B\x03\x04"
MAGIC_OLE2 = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"

KNOWLEDGE_UPLOAD_DIR = os.path.join(tempfile.gettempdir(), "smarthr-docs")


class KnowledgeSearchRequest(BaseModel):
    query: str
    company_id: Optional[str] = None
    doc_type: Optional[str] = None
    top_k: int = 5


def _validate_file(filename: str, content: bytes) -> None:
    if not filename or not filename.strip():
        raise UnifiedError("File name is empty", code=400)
    dot = filename.rfind(".")
    if dot < 0 or dot == len(filename) - 1:
        raise UnifiedError(f"Unsupported file type, only: {KNOWLEDGE_EXTENSIONS}", code=400)
    ext = filename[dot + 1:].lower()
    if ext not in KNOWLEDGE_EXTENSIONS:
        raise UnifiedError(f"Unsupported file type, only: {KNOWLEDGE_EXTENSIONS}", code=400)
    head = content[:8]
    if ext == "pdf" and not head.startswith(MAGIC_PDF):
        raise UnifiedError("File content does not match extension", code=400)
    if ext == "docx" and not head.startswith(MAGIC_ZIP):
        raise UnifiedError("File content does not match extension", code=400)
    if ext == "doc" and not head.startswith(MAGIC_OLE2) and not head.startswith(MAGIC_ZIP):
        raise UnifiedError("File content does not match extension", code=400)


def _doc_dict(doc: KnowledgeDocument, content: Optional[str] = None) -> dict:
    return {
        "id": doc.id,
        "documentId": doc.document_id,
        "title": doc.title,
        "filename": doc.filename,
        "docType": doc.doc_type,
        "fileType": doc.file_type,
        "filePath": doc.file_path,
        "companyId": doc.company_id,
        "indexedStatus": doc.indexed_status,
        "chunks": doc.chunks,
        "chunkIds": json.loads(doc.chunk_ids) if doc.chunk_ids else [],
        "metadata": json.loads(doc.doc_metadata) if doc.doc_metadata else None,
        "content": content,
        "createdAt": doc.created_at.isoformat() if doc.created_at else None,
    }


@router.post("/documents")
async def upload_document(
    file: UploadFile = File(...),
    docType: str = Form(...),
    title: Optional[str] = Form(None),
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    content = await file.read()
    filename = file.filename or "unknown"
    _validate_file(filename, content)

    document_id = str(uuid.uuid4())
    company_id = str(user.company_id) if user.company_id else "default"

    dot = filename.rfind(".")
    ext = filename[dot:] if dot >= 0 else ""
    os.makedirs(KNOWLEDGE_UPLOAD_DIR, exist_ok=True)
    file_path = os.path.join(KNOWLEDGE_UPLOAD_DIR, document_id + ext)
    with open(file_path, "wb") as f:
        f.write(content)

    doc_title = title if title and title.strip() else (filename[:dot] if dot >= 0 else "Untitled")

    indexed_status = "PENDING"
    chunks = 0
    chunk_ids: List[str] = []
    text = None

    try:
        text = document_processor.extract_text_from_bytes(content, filename)
        chunks_list = document_processor.chunk_text(text)
        chunk_ids = await document_processor.vectorize_chunks(chunks_list, {
            "doc_id": document_id,
            "filename": filename,
            "title": doc_title,
            "company_id": company_id,
            "doc_type": docType,
            "collection": "knowledge_base",
            "source_type": "knowledge",
        })
        indexed_status = "INDEXED"
        chunks = len(chunk_ids)
    except Exception as e:
        indexed_status = "FAILED"
        logger.warning(f"[knowledge] process error: {e}")

    if text:
        preview_key = f"doc_preview:{company_id}:{document_id}"
        try:
            redis_service.set(preview_key, {"content": text[:10000], "filename": filename}, expire=None)
        except Exception as e:
            logger.warning(f"[knowledge] preview save error: {e}")

    doc = KnowledgeDocument(
        document_id=document_id,
        title=doc_title,
        filename=filename,
        file_path=file_path,
        doc_type=docType,
        file_type=ext.lstrip("."),
        indexed_status=indexed_status,
        chunks=chunks,
        chunk_ids=json.dumps(chunk_ids),
        company_id=user.company_id,
    )
    db.add(doc)
    await db.flush()
    await db.refresh(doc)

    return success(_doc_dict(doc), "Document uploaded")


@router.get("/documents")
async def list_documents(
    companyId: Optional[int] = None,
    docType: Optional[str] = None,
    page: int = 0,
    size: int = 20,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    query = select(KnowledgeDocument)
    count_query = select(func.count(KnowledgeDocument.id))

    effective_company = companyId if companyId is not None else user.company_id
    if effective_company is not None:
        query = query.where(KnowledgeDocument.company_id == effective_company)
        count_query = count_query.where(KnowledgeDocument.company_id == effective_company)
    if docType:
        query = query.where(KnowledgeDocument.doc_type == docType)
        count_query = count_query.where(KnowledgeDocument.doc_type == docType)

    total = (await db.execute(count_query)).scalar() or 0
    query = query.order_by(KnowledgeDocument.id.desc()).offset(page * size).limit(size)
    result = await db.execute(query)
    docs = result.scalars().all()

    return success({
        "content": [_doc_dict(d) for d in docs],
        "totalElements": total,
        "totalPages": (total + size - 1) // size if size > 0 else 0,
        "page": page,
        "size": size,
    })


@router.get("/documents/{doc_id}")
async def get_document(
    doc_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise UnifiedError("Document not found", code=404)

    content = None
    company_id = str(doc.company_id) if doc.company_id else "default"
    preview_key = f"doc_preview:{company_id}:{doc.document_id}"
    preview_data = redis_service.get(preview_key)
    if preview_data and isinstance(preview_data, dict):
        content = preview_data.get("content")

    return success(_doc_dict(doc, content))


@router.delete("/documents/{doc_id}")
async def delete_document(
    doc_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise UnifiedError("Document not found", code=404)

    chunk_ids = json.loads(doc.chunk_ids) if doc.chunk_ids else []
    if chunk_ids:
        try:
            from src.services.vector_store import vector_store_service
            vector_store_service.delete("knowledge_base", chunk_ids)
        except Exception as e:
            logger.warning(f"[knowledge] vector delete failed: {e}")

    company_id = str(doc.company_id) if doc.company_id else "default"
    redis_service.delete(f"doc:{company_id}:{doc.document_id}")
    redis_service.delete(f"doc_preview:{company_id}:{doc.document_id}")

    await db.delete(doc)
    await db.flush()
    return success(None, "Document deleted")


@router.post("/documents/{doc_id}/reindex")
async def reindex_document(
    doc_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise UnifiedError("Document not found", code=404)

    company_id = str(doc.company_id) if doc.company_id else "default"
    preview_key = f"doc_preview:{company_id}:{doc.document_id}"
    preview_data = redis_service.get(preview_key)
    content = preview_data.get("content") if isinstance(preview_data, dict) else None
    if not content:
        raise UnifiedError("Document preview content not found, please re-upload", code=400)

    try:
        chunks_list = document_processor.chunk_text(content)
        chunk_ids = await document_processor.vectorize_chunks(chunks_list, {
            "doc_id": doc.document_id,
            "filename": doc.filename or "",
            "title": doc.title,
            "company_id": company_id,
            "doc_type": doc.doc_type,
            "collection": "knowledge_base",
            "source_type": "knowledge",
        })
        doc.indexed_status = "INDEXED"
        doc.chunks = len(chunk_ids)
        doc.chunk_ids = json.dumps(chunk_ids)
        await db.flush()
    except Exception as e:
        doc.indexed_status = "FAILED"
        await db.flush()
        raise UnifiedError(f"Document reindex failed: {e}", code=500)

    return success({"status": doc.indexed_status, "chunks": doc.chunks, "chunkIds": json.loads(doc.chunk_ids) if doc.chunk_ids else []}, "Reindex started")


@router.post("/search")
async def search_knowledge(
    request: KnowledgeSearchRequest,
    user: CurrentUser = Depends(get_current_user),
):
    company_id = request.company_id or (str(user.company_id) if user.company_id else "default")
    try:
        results = await knowledge_retriever.search_by_company(
            company_id=company_id,
            query=request.query,
            top_k=request.top_k,
        )
        formatted = []
        for r in results:
            metadata = r.get("metadata", {})
            distance = r.get("distance", 0)
            similarity = max(0, 1 - distance) if distance else 0.85
            formatted.append({
                "content": r.get("document", ""),
                "source": metadata.get("filename", "Unknown"),
                "docType": metadata.get("doc_type", "UNKNOWN"),
                "similarity": round(similarity, 3),
            })
        return success({"query": request.query, "results": formatted, "total": len(formatted)})
    except Exception as e:
        raise UnifiedError(f"Search failed: {e}", code=500)


@router.get("/search")
async def search_knowledge_get(
    query: str,
    company_id: Optional[str] = None,
    doc_type: Optional[str] = None,
    top_k: int = 5,
    user: CurrentUser = Depends(get_current_user),
):
    req = KnowledgeSearchRequest(query=query, company_id=company_id, doc_type=doc_type, top_k=top_k)
    return await search_knowledge(req, user)
