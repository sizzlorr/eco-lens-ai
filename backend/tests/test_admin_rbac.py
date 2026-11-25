"""Tests for deterministic Admin RBAC enforcement, document endpoints, and user management."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pymupdf
from httpx import ASGITransport, AsyncClient

from app.api.v1.admin import get_ingestion_service
from app.auth.jwt import create_access_token, hash_refresh_token
from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.db.models import RefreshToken, User
from app.db.session import get_db_session
from app.ingestion.schemas import ExtractedLcaRow, ExtractedPageSection, ExtractedPerDocument
from app.ingestion.service import IngestionService
from app.main import create_app
from tests.fake_session import InMemoryAsyncSession


class _FakeExtractor:
    async def extract(self, raw_bytes: bytes, track_a: list) -> ExtractedPerDocument:
        del raw_bytes, track_a
        return ExtractedPerDocument(
            title="iPhone 16 Product Environmental Report",
            model_name="iPhone 16",
            release_year=2024,
            lca_metrics=[
                ExtractedLcaRow(
                    storage_gb=128,
                    total_co2e_kg=56.0,
                    production_pct=81.0,
                    transport_pct=3.0,
                    use_pct=15.0,
                    end_of_life_pct=1.0,
                    recycled_total_pct=30.0,
                    fiber_packaging_pct=100.0,
                    source_page=1,
                )
            ],
            sections=[
                ExtractedPageSection(
                    page_number=1,
                    section_title="Climate Change",
                    section_type="narrative",
                    markdown_content="Total carbon footprint for iPhone 16 (128GB) is 56 kg CO2e.",
                )
            ],
        )


class _FakeEmbedder:
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * 767 for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        del text
        return [1.0] + [0.0] * 767


def _sample_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Apple iPhone 16 PER")
    data = doc.tobytes()
    doc.close()
    return data


def _setup_admin_test() -> tuple[AsyncClient, InMemoryAsyncSession, str, str, User, User]:
    db = InMemoryAsyncSession()
    settings = Settings(
        app_env="test",
        log_level="WARNING",
        jwt_secret_key="test-secret-key-at-least-thirty-two-characters",
        ip_hash_salt="test-salt",
    )

    admin_user = User(
        id=uuid4(),
        email="admin@local.dev",
        hashed_password=hash_password("AdminPass123!"),
        role="admin",
        is_active=True,
    )
    regular_user = User(
        id=uuid4(),
        email="user@local.dev",
        hashed_password=hash_password("UserPass123!"),
        role="user",
        is_active=True,
    )
    db.add(admin_user)
    db.add(regular_user)
    db.add(
        RefreshToken(
            user_id=regular_user.id,
            token_hash=hash_refresh_token("user-active-refresh-token"),
            family_id=uuid4(),
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )

    app = create_app(settings)

    async def _override_session() -> AsyncGenerator[InMemoryAsyncSession, None]:
        yield db

    fake_ingestion = IngestionService(
        extractor=_FakeExtractor(),
        embedder=_FakeEmbedder(),
        settings=settings,
    )
    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_ingestion_service] = lambda: fake_ingestion

    admin_token, _ = create_access_token(
        user_id=admin_user.id, role=admin_user.role, settings=settings
    )
    user_token, _ = create_access_token(
        user_id=regular_user.id, role=regular_user.role, settings=settings
    )
    client = AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    )
    return client, db, admin_token, user_token, admin_user, regular_user


async def test_non_admin_is_blocked_with_403_across_admin_routes() -> None:
    client, _db, _admin_token, user_token, _admin, regular_user = _setup_admin_test()
    headers = {"Authorization": f"Bearer {user_token}"}
    async with client:
        assert (await client.get("/api/v1/admin/documents", headers=headers)).status_code == 403
        assert (await client.get("/api/v1/admin/users", headers=headers)).status_code == 403
        assert (await client.get("/api/v1/admin/metrics", headers=headers)).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/admin/users/{regular_user.id}",
                headers=headers,
                json={"role": "admin"},
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/admin/documents",
                headers=headers,
                files={"file": ("per.pdf", _sample_pdf(), "application/pdf")},
            )
        ).status_code == 403


async def test_admin_document_lifecycle_user_patch_and_metrics() -> None:
    client, db, admin_token, _user_token, admin_user, regular_user = _setup_admin_test()
    headers = {"Authorization": f"Bearer {admin_token}"}
    pdf_bytes = _sample_pdf()

    async with client:
        upload = await client.post(
            "/api/v1/admin/documents",
            headers=headers,
            files={"file": ("iphone16.pdf", pdf_bytes, "application/pdf")},
            data={
                "source_url": "https://www.apple.com/environment/pdf/products/iphone/iPhone_16_PER.pdf"
            },
        )
        assert upload.status_code == 201
        doc_id = upload.json()["document_id"]
        assert upload.json()["chunks_created"] >= 1
        assert upload.json()["lca_rows_created"] == 1

        dup = await client.post(
            "/api/v1/admin/documents",
            headers=headers,
            files={"file": ("iphone16_copy.pdf", pdf_bytes, "application/pdf")},
        )
        assert dup.status_code == 409

        docs = await client.get("/api/v1/admin/documents", headers=headers)
        assert docs.status_code == 200
        assert len(docs.json()) == 1
        assert docs.json()[0]["model_name"] == "iPhone 16"

        detail = await client.get(f"/api/v1/admin/documents/{doc_id}", headers=headers)
        assert detail.status_code == 200
        assert len(detail.json()["lca_metrics"]) == 1

        # Self-demotion blocked
        self_patch = await client.patch(
            f"/api/v1/admin/users/{admin_user.id}",
            headers=headers,
            json={"role": "user"},
        )
        assert self_patch.status_code == 400

        # Updating regular user revokes their refresh tokens
        user_patch = await client.patch(
            f"/api/v1/admin/users/{regular_user.id}",
            headers=headers,
            json={"is_active": False},
        )
        assert user_patch.status_code == 200
        assert user_patch.json()["is_active"] is False
        assert all(rt.revoked_at is not None for rt in db.refresh_tokens)

        metrics = await client.get("/api/v1/admin/metrics", headers=headers)
        assert metrics.status_code == 200
        assert metrics.json()["documents_count"] == 1
        assert metrics.json()["product_lca_metrics_count"] == 1
        assert len(metrics.json()["recent_audit_logs"]) >= 2

        deleted = await client.delete(f"/api/v1/admin/documents/{doc_id}", headers=headers)
        assert deleted.status_code == 204
        assert len(db.documents) == 0
        assert len(db.document_chunks) == 0
        assert len(db.lca_metrics) == 0
