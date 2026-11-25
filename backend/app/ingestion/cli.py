"""CLI utility to batch-ingest local Apple PER PDFs from PDF_STORAGE_DIR."""

import asyncio
from pathlib import Path
from uuid import uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.ingestion.embeddings import GeminiEmbeddingClient
from app.ingestion.extractor import GeminiNativePdfExtractor
from app.ingestion.schemas import DuplicateDocumentError
from app.ingestion.service import IngestionService

logger = get_logger(__name__)


async def ingest_directory(directory: Path) -> None:
    """Ingest all PDF files in the configured storage directory."""
    settings = get_settings()
    configure_logging(settings.log_level)

    pdf_files = await asyncio.to_thread(lambda: sorted(directory.glob("*.pdf")))
    if not pdf_files:
        logger.info("ingestion_cli_no_pdfs_found", directory=str(directory))
        return

    engine = create_async_engine(settings.sqlalchemy_direct_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    service = IngestionService(
        extractor=GeminiNativePdfExtractor(settings),
        embedder=GeminiEmbeddingClient(settings),
        settings=settings,
    )

    try:
        for pdf_path in pdf_files:
            raw_bytes = await asyncio.to_thread(pdf_path.read_bytes)
            async with session_factory() as session:
                try:
                    result = await service.ingest_pdf(
                        session,
                        raw_bytes=raw_bytes,
                        filename=pdf_path.name,
                        uploaded_by=None,
                        request_id=str(uuid4()),
                    )
                    logger.info(
                        "ingestion_cli_succeeded",
                        filename=pdf_path.name,
                        document_id=str(result.document_id),
                        chunks=result.chunks_created,
                        lca_rows=result.lca_rows_created,
                    )
                except DuplicateDocumentError:
                    logger.info("ingestion_cli_skipped_duplicate", filename=pdf_path.name)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    cfg = get_settings()
    target_dir = Path(cfg.pdf_storage_dir)
    if not target_dir.is_absolute():
        target_dir = Path(__file__).resolve().parents[3] / target_dir
    asyncio.run(ingest_directory(target_dir))
