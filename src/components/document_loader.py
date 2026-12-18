"""Document ingestion: reads .txt, .pdf and .docx files via LangChain document loaders."""

import logging
from dataclasses import dataclass
from pathlib import Path

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader, TextLoader

from src.config.settings import DATA_DIR, SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)


@dataclass
class LoadedDocument:
    path: Path
    text: str


class DocumentLoadError(Exception):
    pass


def _load_with_langchain(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".txt":
        loader = TextLoader(str(path), encoding="utf-8")
    elif suffix == ".pdf":
        loader = PyPDFLoader(str(path))
    elif suffix == ".docx":
        loader = Docx2txtLoader(str(path))
    else:
        raise DocumentLoadError(f"Unsupported file type: {suffix}")

    # Each loader returns a list of LangChain Document objects (one per PDF
    # page, or a single element for .txt/.docx); joining page_content
    # reconstructs the full document text regardless of loader shape.
    langchain_docs = loader.load()
    return "\n".join(doc.page_content for doc in langchain_docs)


def load_document(path: Path) -> LoadedDocument:
    """Read a single document via its LangChain loader and return its extracted text."""
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise DocumentLoadError(f"Unsupported file type: {path.suffix.lower()}")

    try:
        text = _load_with_langchain(path)
    except DocumentLoadError:
        raise
    except Exception as exc:  # noqa: BLE001 - surface as a domain error with context
        raise DocumentLoadError(f"Failed to read {path.name}: {exc}") from exc

    if not text.strip():
        raise DocumentLoadError(f"No extractable text found in {path.name}")

    return LoadedDocument(path=path, text=text)


def load_all_documents(folder: Path = DATA_DIR) -> tuple[list[LoadedDocument], list[str]]:
    """Batch-load every eligible document in `folder`.

    Returns a tuple of (successfully loaded documents, list of error messages
    for files that could not be processed). File-level failures never abort
    the batch.
    """
    documents: list[LoadedDocument] = []
    errors: list[str] = []

    if not folder.exists():
        raise DocumentLoadError(f"Data folder does not exist: {folder}")

    candidate_files = sorted(
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    for path in candidate_files:
        try:
            documents.append(load_document(path))
            logger.info("Loaded %s", path.name)
        except DocumentLoadError as exc:
            logger.warning("Skipping %s: %s", path.name, exc)
            errors.append(str(exc))

    return documents, errors
