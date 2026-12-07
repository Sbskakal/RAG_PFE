import fitz  # PyMuPDF, used only to build test PDFs
from PIL import Image, ImageDraw, ImageFont
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.runnables import RunnableLambda

from app.rag.graph import build_graph

FAKE_META = {
    "title": "Detection de defauts",
    "author": "A. Eleve",
    "year": 2024,
    "filiere": "GM",
    "encadrant": "Pr. Hosni",
    "keywords": ["vision", "yolo"],
}
calls = {"meta": 0}


def fake_metadata_chain():
    def _f(prompt):
        calls["meta"] += 1
        return dict(FAKE_META)

    return RunnableLambda(_f)


def make_native_pdf(path):
    doc = fitz.open()
    for i in range(3):
        page = doc.new_page()
        text = f"Chapitre {i + 1}. " + (
            "Le systeme de vision detecte les defauts de surface. " * 25
        )
        page.insert_textbox(fitz.Rect(40, 40, 550, 800), text, fontsize=11)
    doc.save(path)


def make_scanned_pdf(path):
    img = Image.new("RGB", (1240, 700), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 44
        )
    except OSError:
        font = ImageFont.load_default()
    d.text((60, 100), "Rapport de PFE ENSAM Meknes", fill="black", font=font)
    d.text((60, 200), "Detection de defauts par vision", fill="black", font=font)
    img.save("/tmp/scan.png")
    doc = fitz.open()
    page = doc.new_page(width=620, height=350)
    page.insert_image(page.rect, filename="/tmp/scan.png")
    doc.save(path)


def new_graph(name):
    return build_graph(
        fake_metadata_chain(),
        DeterministicFakeEmbedding(size=64),
        collection_name=name,
    )


def run(graph, path, doc_id):
    return graph.invoke(
        {"path": path, "document_id": doc_id},
        config={"configurable": {"thread_id": str(doc_id)}},
    )


def test_native_pdf_is_indexed_with_metadata(tmp_path):
    p = str(tmp_path / "native.pdf")
    make_native_pdf(p)
    graph, store = new_graph("t_native")
    out = run(graph, p, 1)
    assert out["n_chunks"] > 0 and not out["duplicate"]
    got = store.get(where={"document_id": 1})
    assert len(got["ids"]) == out["n_chunks"]
    m = got["metadatas"][0]
    assert m["encadrant"] == "Pr. Hosni" and m["keywords"] == "vision, yolo"
    assert m["page"] >= 1 and m["document_id"] == 1
    assert got["ids"][0].startswith("1:c:")


def test_manual_mode_never_calls_llm_and_keeps_admin_metadata(tmp_path):
    p = str(tmp_path / "native.pdf")
    make_native_pdf(p)
    calls["meta"] = 0
    graph, store = new_graph("t_manual")
    out = graph.invoke(
        {
            "path": p,
            "document_id": 9,
            "metadata_mode": "manual",
            "document_metadata": {
                "title": "Titre manuel",
                "author": "Auteur manuel",
                "encadrant": "Encadrant manuel",
                "filiere": "GIP",
                "year": 2021,
                "company": "",
                "keywords": "cle, main",
            },
        },
        config={"configurable": {"thread_id": "9"}},
    )

    assert calls["meta"] == 0
    assert out["n_chunks"] > 0
    metadata = store.get(where={"document_id": 9})["metadatas"][0]
    assert metadata["title"] == "Titre manuel"
    assert metadata["author"] == "Auteur manuel"
    assert metadata["encadrant"] == "Encadrant manuel"
    assert metadata["keywords"] == "cle, main"
    assert metadata["year"] == 2021


def test_duplicate_stops_early(tmp_path):
    p = str(tmp_path / "native.pdf")
    make_native_pdf(p)
    graph, store = new_graph("t_dup")
    run(graph, p, 1)
    n_before = len(store.get()["ids"])
    calls["meta"] = 0
    out = run(graph, p, 2)
    assert out["duplicate"] is True and "n_chunks" not in out
    assert calls["meta"] == 0
    assert len(store.get()["ids"]) == n_before


def test_reingestion_gives_same_ids(tmp_path):
    p = str(tmp_path / "native.pdf")
    make_native_pdf(p)
    graph, store = new_graph("t_idem")
    run(graph, p, 1)
    ids_first = sorted(store.get(where={"document_id": 1})["ids"])
    store.delete(ids=ids_first)
    run(graph, p, 1)
    ids_second = sorted(store.get(where={"document_id": 1})["ids"])
    assert ids_first == ids_second and len(ids_first) > 0


def test_scanned_pdf_goes_through_real_ocr(tmp_path):
    p = str(tmp_path / "scan.pdf")
    make_scanned_pdf(p)
    graph, store = new_graph("t_scan")
    visited = []
    for ev in graph.stream(
        {"path": p, "document_id": 3},
        config={"configurable": {"thread_id": "3"}},
        stream_mode="updates",
    ):
        visited += list(ev.keys())
    assert "load_ocr" in visited
    text = " ".join(store.get(where={"document_id": 3})["documents"]).lower()
    assert "pfe" in text or "rapport" in text


def test_graph_diagram():
    graph, _ = new_graph("t_diag")
    mermaid = graph.get_graph().draw_mermaid()
    assert "load_ocr" in mermaid and "hash_file" in mermaid
