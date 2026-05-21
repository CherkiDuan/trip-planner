"""
旅行知识库管理 API。
知识库上传、列表、删除、搜索接口。
"""

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from typing import Optional

from ...rag.rag_service import get_travel_rag_service
from ...rag.vector_store import KnowledgeBaseError
from ...utils.logger import logger


router = APIRouter(prefix="/knowledge", tags=["旅行知识库"])


class KnowledgeFileInfo(BaseModel):
    """前端展示知识库文件列表时使用的文件信息。"""

    file_id: str = Field(..., description="文件ID,即文件MD5")
    filename: str = Field(..., description="原始文件名")
    stored_filename: str = Field(..., description="后端保存文件名")
    source_path: str = Field(..., description="源文件路径")
    file_md5: str = Field(..., description="文件MD5")
    file_size: int = Field(..., description="文件大小")
    chunk_count: int = Field(..., description="切分后的文本块数量")
    chunk_ids: list[str] = Field(default_factory=list, description="向量库 chunk IDs")
    vector_store_provider: str = Field(default="chroma", description="入库使用的向量库")
    created_at: str = Field(..., description="入库时间")


class KnowledgeUploadResponse(BaseModel):
    """上传接口的统一响应结构。"""

    success: bool
    duplicated: bool = False
    message: str
    file: Optional[KnowledgeFileInfo] = None


class KnowledgeListResponse(BaseModel):
    """知识库列表响应，同时带上当前向量库状态。"""

    success: bool
    files: list[KnowledgeFileInfo] = Field(default_factory=list)
    vector_store_provider: str
    vector_store_available: bool
    vector_store_error: str = ""
    chroma_available: bool
    chroma_error: str = ""


class KnowledgeDeleteResponse(BaseModel):
    """删除知识文件后的响应结构。"""

    success: bool
    message: str
    file_id: str


class KnowledgeSearchResponse(BaseModel):
    """调试检索接口的响应结构。"""

    success: bool
    query: str
    items: list[dict] = Field(default_factory=list)
    vector_store_provider: str
    vector_store_available: bool
    chroma_available: bool


def _vector_store(provider: Optional[str] = None):
    # API 层只解析 provider 参数，实际 provider 选择和缓存由 RAG service 负责。
    return get_travel_rag_service(provider).vector_store


@router.post("/upload", response_model=KnowledgeUploadResponse, summary="上传旅行知识文件")
async def upload_knowledge_file(
    file: UploadFile = File(...),
    provider: Optional[str] = Query(default=None, description="向量库: chroma/milvus"),
):
    """上传 .txt/.md 知识文件,计算MD5后增量写入当前向量库。"""
    try:
        # FastAPI 上传文件先读成 bytes，再交给 vector_store 完成校验、切块和入库。
        content = await file.read()
        result = _vector_store(provider).upload_file(file.filename or "knowledge.txt", content)
        logger.info("[knowledge api]知识文件上传完成: provider={}, file={}", result["file"].get("vector_store_provider") if result.get("file") else provider, file.filename)
        return KnowledgeUploadResponse(**result)
    except KnowledgeBaseError as exc:
        logger.warning("[knowledge api]知识文件上传失败: {}", exc)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.opt(exception=True).error("[knowledge api]知识文件上传异常: {}", exc)
        raise HTTPException(status_code=503, detail=f"知识库暂不可用: {exc}")


@router.get("/list", response_model=KnowledgeListResponse, summary="查看已入库知识文件")
async def list_knowledge_files(
    provider: Optional[str] = Query(default=None, description="向量库: chroma/milvus"),
):
    """查看已入库的知识文件。"""
    try:
        # 列表接口展示 manifest 中已经成功入库的文件，而不是直接扫描上传目录。
        store = _vector_store(provider)
        return KnowledgeListResponse(
            success=True,
            files=store.list_files(),
            vector_store_provider=store.vector_store_provider,
            vector_store_available=store.vector_store_available,
            vector_store_error=store.vector_store_error,
            chroma_available=store.chroma_available,
            chroma_error=store.chroma_error,
        )
    except KnowledgeBaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/delete/{file_id}", response_model=KnowledgeDeleteResponse, summary="删除知识文件")
async def delete_knowledge_file(
    file_id: str,
    provider: Optional[str] = Query(default=None, description="向量库: chroma/milvus"),
):
    """删除知识源文件及其向量库 chunks。"""
    try:
        # 删除动作由 vector_store 根据 manifest 找到 chunk ids 和源文件路径。
        result = _vector_store(provider).delete_file(file_id)
        return KnowledgeDeleteResponse(**result)
    except KnowledgeBaseError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.opt(exception=True).error("[knowledge api]删除知识文件异常: {}", exc)
        raise HTTPException(status_code=503, detail=f"知识库暂不可用: {exc}")


@router.get("/search", response_model=KnowledgeSearchResponse, summary="调试知识库检索")
async def search_knowledge(
    query: str = Query(..., description="检索问题"),
    provider: Optional[str] = Query(default=None, description="向量库: chroma/milvus"),
):
    """调试向量检索效果。"""
    try:
        # 这个接口主要用于人工检查 RAG 命中情况，不参与 /trip/plan 的响应契约。
        store = _vector_store(provider)
        return KnowledgeSearchResponse(
            success=True,
            query=query,
            items=store.search(query),
            vector_store_provider=store.vector_store_provider,
            vector_store_available=store.vector_store_available,
            chroma_available=store.chroma_available,
        )
    except KnowledgeBaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
