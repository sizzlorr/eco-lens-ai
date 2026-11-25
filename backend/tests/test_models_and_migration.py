"""Unit tests validating ORM metadata, indexes, constraints, and initial Alembic migration."""

import importlib.util
from pathlib import Path

from app.db import models  # noqa: F401
from app.db.base import Base


def test_metadata_contains_all_required_tables() -> None:
    expected = {
        "users",
        "refresh_tokens",
        "audit_logs",
        "documents",
        "document_chunks",
        "product_lca_metrics",
        "chat_sessions",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))


def test_document_chunks_indexes_and_constraints() -> None:
    chunks_table = Base.metadata.tables["document_chunks"]
    index_names = {idx.name for idx in chunks_table.indexes}
    assert "ix_document_chunks_embedding_hnsw" in index_names
    assert "ix_document_chunks_fts_gin" in index_names

    constraint_names = {c.name for c in chunks_table.constraints if c.name is not None}
    assert "document_page_chunk_unique" in constraint_names


def test_lca_metrics_and_documents_unique_constraints() -> None:
    docs_constraints = {
        c.name for c in Base.metadata.tables["documents"].constraints if c.name is not None
    }
    assert any("file_sha256" in name for name in docs_constraints)

    lca_constraints = {
        c.name
        for c in Base.metadata.tables["product_lca_metrics"].constraints
        if c.name is not None
    }
    assert "model_storage_unique" in lca_constraints


def test_initial_migration_loads_cleanly() -> None:
    migration_path = (
        Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0001_initial_schema.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0001", migration_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0001_initial_schema"
    assert callable(module.upgrade)
    assert callable(module.downgrade)
