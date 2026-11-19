"""Pytest setup shared by the ingestion and agentic-ingestion suites."""

import hashlib
import io
import math
import re
import subprocess
import sys
from pathlib import Path

import fitz
import psycopg
import pytest
from PIL import Image, ImageDraw

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

PROJECT_DIR = BACKEND_DIR.parent
TEST_DB_URL = "postgresql://postgres:123@127.0.0.1:5432/rag_test"
ADMIN_DB_URL = "postgresql://postgres:123@127.0.0.1:5432/postgres"
CONTAINER = "my-postgres"


def pytest_addoption(parser):
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="run tests marked live (real LLM)",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-live"):
        return
    skip_live = pytest.mark.skip(reason="live test; pass --run-live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


@pytest.fixture(scope="session", autouse=True)
def ensure_test_database():
    with psycopg.connect(ADMIN_DB_URL, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = 'rag_test'"
        ).fetchone()
        if not exists:
            conn.execute("CREATE DATABASE rag_test")

    schema = (PROJECT_DIR / "database" / "02_schema.sql").read_text(
        encoding="utf-8"
    )
    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            CONTAINER,
            "psql",
            "-U",
            "postgres",
            "-d",
            "rag_test",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        input=schema.encode("utf-8"),
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            CONTAINER,
            "psql",
            "-U",
            "postgres",
            "-d",
            "rag_test",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        input=(PROJECT_DIR / "database" / "09_ingestion.sql").read_text(
            encoding="utf-8"
        ).encode("utf-8"),
        check=True,
        capture_output=True,
    )


@pytest.fixture(autouse=True)
def clean_documents():
    with psycopg.connect(TEST_DB_URL) as conn:
        conn.execute("TRUNCATE documents CASCADE")
    yield


@pytest.fixture(scope="session")
def test_db_url():
    return TEST_DB_URL


class BagOfWordsEmbeddings:
    """Deterministic bag-of-words embedding used only by tests."""

    name = "test-bow-256"
    dim = 256

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            for token in re.findall(r"\w+", text.lower()):
                index = int(hashlib.sha256(token.encode()).hexdigest(), 16) % self.dim
                vec[index] += 1.0
            norm = math.sqrt(sum(value * value for value in vec)) or 1.0
            vectors.append([value / norm for value in vec])
        return vectors


@pytest.fixture
def bow_embeddings():
    return BagOfWordsEmbeddings()



def _png(text: str, size: tuple[int, int]) -> bytes:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, size[0] - 10, size[1] - 10], outline="black", width=3)
    draw.text((30, 30), text, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="session")
def fixtures(tmp_path_factory) -> dict[str, Path]:
    """Three small fixture PDFs: native text, scanned image, figure + caption."""
    directory = tmp_path_factory.mktemp("pdfs")

    native = directory / "native.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "1 Introduction", fontsize=24)
    page.insert_text(
        (72, 110),
        "Retrieval augmented generation uses vector search for academic documents.",
        fontsize=11,
    )
    page.insert_text((72, 130), "This page has native text.", fontsize=11)
    page = doc.new_page()
    page.insert_text((72, 72), "2 Methods", fontsize=24)
    page.insert_text((72, 104), "2.1 Data", fontsize=21)
    page.insert_text(
        (72, 140),
        "We index chunks with deterministic identifiers and metadata.",
        fontsize=11,
    )
    doc.save(native)
    doc.close()

    scanned = directory / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(
        fitz.Rect(0, 0, 595, 842),
        stream=_png("Neural networks and deep learning", (800, 1100)),
    )
    doc.save(scanned)
    doc.close()

    figure = directory / "figure.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "3 Results", fontsize=24)
    page.insert_text(
        (72, 110), "The system architecture is summarized below.", fontsize=11
    )
    page.insert_image(
        fitz.Rect(72, 140, 372, 340),
        stream=_png("Architecture", (300, 200)),
    )
    page.insert_text(
        (72, 370), "Figure 1: System architecture overview.", fontsize=10
    )
    doc.save(figure)
    doc.close()

    return {"native": native, "scanned": scanned, "figure": figure}
