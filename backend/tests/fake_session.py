"""In-memory AsyncSession double for offline Phase 2 auth, RBAC, and ingestion tests."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.db.models import (
    AuditLog,
    ChatSession,
    Document,
    DocumentChunk,
    ProductLcaMetric,
    RefreshToken,
    User,
)


class _ScalarResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class InMemoryAsyncSession:
    """Lightweight async DB session double supporting ORM add/delete/select/update."""

    def __init__(self) -> None:
        self.users: list[User] = []
        self.refresh_tokens: list[RefreshToken] = []
        self.audit_logs: list[AuditLog] = []
        self.documents: list[Document] = []
        self.document_chunks: list[DocumentChunk] = []
        self.lca_metrics: list[ProductLcaMetric] = []
        self.chat_sessions: list[ChatSession] = []

    def add(self, obj: Any) -> None:
        now = datetime.now(UTC)
        if isinstance(obj, User):
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now
            if obj not in self.users:
                self.users.append(obj)
        elif isinstance(obj, RefreshToken):
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now
            if obj not in self.refresh_tokens:
                self.refresh_tokens.append(obj)
        elif isinstance(obj, AuditLog):
            if obj.id is None:
                obj.id = uuid4()
            if obj.timestamp is None:
                obj.timestamp = now
            if obj.details is None:
                obj.details = {}
            self.audit_logs.append(obj)
        elif isinstance(obj, Document):
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now
            if obj not in self.documents:
                self.documents.append(obj)
        elif isinstance(obj, DocumentChunk):
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now
            self.document_chunks.append(obj)
        elif isinstance(obj, ProductLcaMetric):
            if obj.id is None:
                obj.id = uuid4()
            if obj.created_at is None:
                obj.created_at = now
            if obj not in self.lca_metrics:
                self.lca_metrics.append(obj)
        elif isinstance(obj, ChatSession):
            if obj.thread_id is None:
                obj.thread_id = uuid4()
            if obj.is_active is None:
                obj.is_active = True
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now
            if obj not in self.chat_sessions:
                self.chat_sessions.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: Any) -> None:
        return None

    async def delete(self, obj: Any) -> None:
        if isinstance(obj, Document) and obj in self.documents:
            self.documents.remove(obj)
            self.document_chunks = [c for c in self.document_chunks if c.document_id != obj.id]
            self.lca_metrics = [m for m in self.lca_metrics if m.document_id != obj.id]

    def _query_rows(self, statement: Any) -> list[Any]:
        col_desc = statement.column_descriptions[0]
        entity = col_desc.get("entity")
        params = statement.compile().params

        if col_desc.get("name") == "count":
            sql_text = str(statement)
            if "FROM users" in sql_text:
                return [len(self.users)]
            if "FROM documents" in sql_text:
                return [len(self.documents)]
            if "FROM document_chunks" in sql_text:
                doc_id = params.get("document_id_1")
                if doc_id is not None:
                    return [sum(1 for c in self.document_chunks if c.document_id == doc_id)]
                return [len(self.document_chunks)]
            if "FROM product_lca_metrics" in sql_text:
                doc_id = params.get("document_id_1")
                if doc_id is not None:
                    return [sum(1 for m in self.lca_metrics if m.document_id == doc_id)]
                return [len(self.lca_metrics)]
            if "FROM chat_sessions" in sql_text:
                return [len(self.chat_sessions)]
            return [0]

        if entity is User:
            rows = list(self.users)
            if "email_1" in params:
                rows = [u for u in rows if u.email == params["email_1"]]
            if "id_1" in params:
                rows = [u for u in rows if u.id == params["id_1"]]
            return rows

        if entity is RefreshToken:
            rows_rt = list(self.refresh_tokens)
            if "token_hash_1" in params:
                rows_rt = [t for t in rows_rt if t.token_hash == params["token_hash_1"]]
            return rows_rt

        if entity is Document:
            rows_doc = list(self.documents)
            if "file_sha256_1" in params:
                rows_doc = [d for d in rows_doc if d.file_sha256 == params["file_sha256_1"]]
            if "id_1" in params:
                rows_doc = [d for d in rows_doc if d.id == params["id_1"]]
            return sorted(rows_doc, key=lambda d: d.created_at, reverse=True)

        if entity is ProductLcaMetric:
            rows_lca = list(self.lca_metrics)
            if "document_id_1" in params:
                rows_lca = [m for m in rows_lca if m.document_id == params["document_id_1"]]
            if "model_name_1" in params:
                target_models = params["model_name_1"]
                if isinstance(target_models, (list, tuple, set)):
                    rows_lca = [m for m in rows_lca if m.model_name in target_models]
                else:
                    rows_lca = [m for m in rows_lca if m.model_name == target_models]
            if "release_year_1" in params:
                target_years = params["release_year_1"]
                if isinstance(target_years, (list, tuple, set)):
                    rows_lca = [m for m in rows_lca if m.release_year in target_years]
                else:
                    rows_lca = [m for m in rows_lca if m.release_year == target_years]
            if "storage_gb_1" in params:
                rows_lca = [m for m in rows_lca if m.storage_gb == params["storage_gb_1"]]
            return sorted(rows_lca, key=lambda m: m.storage_gb)

        if entity is AuditLog:
            return sorted(self.audit_logs, key=lambda a: a.timestamp, reverse=True)[:50]

        if entity is ChatSession:
            sql_text_cs = str(statement)
            rows_cs = list(self.chat_sessions)
            if "thread_id_1" in params:
                rows_cs = [c for c in rows_cs if c.thread_id == params["thread_id_1"]]
            if "user_id_1" in params:
                rows_cs = [c for c in rows_cs if c.user_id == params["user_id_1"]]
            if "is_active_1" in params:
                rows_cs = [c for c in rows_cs if c.is_active == params["is_active_1"]]
            if "is_active IS true" in sql_text_cs:
                rows_cs = [c for c in rows_cs if c.is_active]
            elif "is_active IS false" in sql_text_cs:
                rows_cs = [c for c in rows_cs if not c.is_active]
            return sorted(rows_cs, key=lambda c: c.updated_at, reverse=True)

        return []

    async def scalar(self, statement: Any) -> Any:
        rows = self._query_rows(statement)
        return rows[0] if rows else None

    async def scalars(self, statement: Any) -> _ScalarResult:
        return _ScalarResult(self._query_rows(statement))

    async def execute(self, statement: Any) -> None:
        if getattr(statement, "is_update", False):
            params = statement.compile().params
            sql_text = str(statement)
            if "UPDATE chat_sessions" in sql_text:
                user_id = params.get("user_id_1")
                is_active_val = params.get("is_active")
                for cs in self.chat_sessions:
                    if cs.user_id == user_id and cs.is_active:
                        cs.is_active = bool(is_active_val)
                return

            revoked_at = params.get("revoked_at")
            family_id = params.get("family_id_1")
            user_id = params.get("user_id_1")
            for token in self.refresh_tokens:
                if token.revoked_at is not None:
                    continue
                if (family_id is not None and token.family_id == family_id) or (
                    user_id is not None and token.user_id == user_id
                ):
                    token.revoked_at = revoked_at
