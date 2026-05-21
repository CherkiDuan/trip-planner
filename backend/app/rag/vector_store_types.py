"""RAG 共享异常类型。"""


class KnowledgeBaseError(RuntimeError):
    """知识库管理异常。

    上传、删除、provider 校验、向量库不可用等可预期错误都会用它向 API 层传递。
    """
