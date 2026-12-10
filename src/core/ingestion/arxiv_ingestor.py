"""arXiv Search, Download, Python Cleaning, Chunking, Embedding & PostgreSQL Ingestion.

Reuses the project's existing offline MiniLM-L12-v2 embedder (`get_model`),
text normalization (`normalize_content`), header/footer stripping, and
PostgreSQL + pgvector + tsvector insertion (`insert_document`).
"""

from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ARXIV_CATEGORIES = [
    {"id": "", "label": "All Categories"},
    {"id": "cs.IR", "label": "Information Retrieval (cs.IR)"},
    {"id": "cs.AI", "label": "Artificial Intelligence (cs.AI)"},
    {"id": "cs.LG", "label": "Machine Learning (cs.LG)"},
    {"id": "cs.CL", "label": "NLP & Computation (cs.CL)"},
    {"id": "cs.CV", "label": "Computer Vision (cs.CV)"},
    {"id": "cs.DB", "label": "Databases (cs.DB)"},
    {"id": "stat.ML", "label": "Statistics ML (stat.ML)"},
    {"id": "math", "label": "Mathematics (math)"},
    {"id": "physics", "label": "Physics (physics)"},
    {"id": "q-bio", "label": "Quantitative Biology (q-bio)"},
]

HEADER_PATTERNS = [
    r"^chapter\s+\d+.*$",
    r"^arXiv:\d{4}\.\d{4,5}(?:v\d+)?.*$",
    r"^preprint\..*$",
]
FOOTER_PATTERNS = [
    r"^\s*\d+\s*$",
    r"^\s*page\s+\d+\s*$",
]

CHUNK_SIZE = 500
CHUNK_OVERLAP = 50

_SRC_DIR = Path(__file__).resolve().parents[2]
_PDF_CACHE_DIR = _SRC_DIR / "docs" / "data" / "arxiv_pdfs"


def _clean_arxiv_id(raw_id: str) -> str:
    s = (raw_id or "").strip()
    if "/abs/" in s:
        s = s.split("/abs/")[-1]
    s = re.sub(r"v\d+$", "", s)
    return re.sub(r"[^0-9A-Za-z._-]", "", s)


def _strip_headers_footers(text: str) -> str:
    if not text:
        return ""
    out = text
    for pattern in HEADER_PATTERNS + FOOTER_PATTERNS:
        out = re.sub(pattern, "", out, flags=re.MULTILINE | re.IGNORECASE)
    # Rejoin hyphenated line breaks common in academic PDFs
    out = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def _split_chunks(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    if not text:
        return []
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=overlap,
            separators=["\n\n", "\n", ". ", "! ", "? ", " ", ""],
        )
        return [c.strip() for c in splitter.split_text(text) if len(c.strip()) >= 25]
    except Exception:
        # Pure-Python sentence-aware sliding window fallback
        chunks: List[str] = []
        start = 0
        n = len(text)
        while start < n:
            end = min(n, start + chunk_size)
            if end < n:
                cut = max(text.rfind(". ", start, end), text.rfind("\n", start, end))
                if cut > start + chunk_size // 2:
                    end = cut + 1
            piece = text[start:end].strip()
            if len(piece) >= 25:
                chunks.append(piece)
            if end >= n:
                break
            start = max(end - overlap, start + 1)
        return chunks


def _extract_pdf_text(pdf_path: Path) -> str:
    """Extract text from a downloaded PDF using existing unstructured parser or pypdf/fitz fallback."""
    # 1. Try project's existing unstructured PDF parser
    try:
        from core.ingestion.unstructured_pdf_elements import parse_pdf

        elements = parse_pdf(str(pdf_path))
        if elements:
            parts = [_strip_headers_footers(el.get("raw_text", "")) for el in elements]
            joined = "\n\n".join(p for p in parts if len(p) >= 15)
            if len(joined) >= 200:
                return joined
    except Exception:
        pass

    # 2. Fallback: PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = [_strip_headers_footers(page.get_text("text")) for page in doc]
        doc.close()
        joined = "\n\n".join(p for p in pages if len(p) >= 15)
        if len(joined) >= 100:
            return joined
    except Exception:
        pass

    # 3. Fallback: pypdf / PyPDF2
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(pdf_path))
            pages = [_strip_headers_footers(p.extract_text() or "") for p in reader.pages]
            joined = "\n\n".join(p for p in pages if len(p) >= 15)
            if len(joined) >= 100:
                return joined
        except Exception:
            continue

    return ""


def search_arxiv(
    query: str = "",
    category: str = "",
    max_results: int = 12,
) -> List[Dict[str, Any]]:
    """Search the live arXiv Atom API by keyword and/or category."""
    q = (query or "").strip()
    cat = (category or "").strip()
    limit = min(30, max(1, int(max_results)))

    terms: List[str] = []
    if q:
        safe_q = re.sub(r"[^\w\s\-:+.]", " ", q).strip()
        if safe_q:
            terms.append(f"all:{safe_q}")
    if cat:
        terms.append(f"cat:{cat}")
    if not terms:
        terms.append("cat:cs.IR")

    search_query = " AND ".join(terms)
    params = {
        "search_query": search_query,
        "start": 0,
        "max_results": limit,
        "sortBy": "relevance" if q else "submittedDate",
        "sortOrder": "descending",
    }

    resp = requests.get(
        ARXIV_API_URL,
        params=params,
        headers={"User-Agent": "HybridSearchThesisApp/1.0 (https://arxiv.org)"},
        timeout=20,
    )
    resp.raise_for_status()

    root = ET.fromstring(resp.content)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    papers: List[Dict[str, Any]] = []

    for entry in root.findall("atom:entry", ns):
        id_url = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
        arxiv_id = _clean_arxiv_id(id_url)
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", default="", namespaces=ns) or "")).strip()
        summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", default="", namespaces=ns) or "")).strip()
        published = (entry.findtext("atom:published", default="", namespaces=ns) or "")[:10]
        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
        ]
        categories = [
            c.attrib.get("term", "")
            for c in entry.findall("atom:category", ns)
            if c.attrib.get("term")
        ]

        pdf_url = ""
        for link in entry.findall("atom:link", ns):
            if link.attrib.get("title") == "pdf":
                pdf_url = link.attrib.get("href", "")
                break
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        if pdf_url.startswith("http://"):
            pdf_url = "https://" + pdf_url[len("http://") :]

        if not title:
            continue
        papers.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "summary": summary,
                "authors": authors[:6],
                "published": published,
                "categories": categories[:4],
                "pdf_url": pdf_url,
                "abs_url": f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else id_url,
            }
        )

    return papers


def get_db_document_count() -> int:
    try:
        from core.db.db_connection import db_connection

        conn = db_connection()
        if not conn:
            return 0
        cur = conn.cursor()
        try:
            cur.execute("SELECT COUNT(*) FROM document;")
            row = cur.fetchone()
            return int(row[0]) if row else 0
        finally:
            cur.close()
            conn.close()
    except Exception:
        return 0


def ingest_arxiv_papers(
    papers: List[Dict[str, Any]],
    download_pdf: bool = True,
    max_chunks_per_paper: int = 80,
) -> Dict[str, Any]:
    """Fetch (optional PDF), clean, chunk, embed, and push arXiv papers into PostgreSQL."""
    from core.db.db_connection import db_connection, get_model
    from core.db.operations.document_management import insert_document
    import core.utils.bm25_utils as bm25_utils
    from core.utils.text_properties import normalize_content

    t0 = time.perf_counter()
    if not papers:
        return {"papers_ingested": 0, "chunks_inserted": 0, "details": [], "total_db_docs": get_db_document_count()}

    conn = db_connection()
    if not conn:
        raise RuntimeError("Could not connect to PostgreSQL. Check src/.env.")
    model = get_model()
    if model is None:
        conn.close()
        raise RuntimeError("Embedding model could not be loaded.")

    cursor = conn.cursor()
    _PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    total_inserted = 0
    total_skipped = 0
    details: List[Dict[str, Any]] = []

    try:
        for paper in papers:
            arxiv_id = _clean_arxiv_id(str(paper.get("arxiv_id") or ""))
            title = str(paper.get("title") or "").strip()
            summary = str(paper.get("summary") or "").strip()
            pdf_url = str(paper.get("pdf_url") or "").strip()
            if not pdf_url and arxiv_id:
                pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

            extracted_body = ""
            source_mode = "abstract"

            if download_pdf and pdf_url:
                pdf_path = _PDF_CACHE_DIR / f"{arxiv_id or 'paper_' + str(int(time.time()))}.pdf"
                try:
                    if not pdf_path.exists() or pdf_path.stat().st_size < 1024:
                        r = requests.get(
                            pdf_url,
                            headers={"User-Agent": "HybridSearchThesisApp/1.0"},
                            timeout=30,
                            stream=True,
                        )
                        r.raise_for_status()
                        with open(pdf_path, "wb") as f:
                            for block in r.iter_content(chunk_size=16384):
                                if block:
                                    f.write(block)
                    extracted_body = _extract_pdf_text(pdf_path)
                    if len(extracted_body) >= 200:
                        source_mode = "pdf"
                except Exception:
                    extracted_body = ""

            # Combine title + abstract + extracted PDF text, then clean via project normalizer
            header_prefix = f"[arXiv:{arxiv_id}] {title}" if arxiv_id else title
            combined = f"{header_prefix}\n\n{summary}"
            if extracted_body:
                combined = f"{combined}\n\n{extracted_body}"

            cleaned = normalize_content(_strip_headers_footers(combined))
            chunks = _split_chunks(cleaned)[:max_chunks_per_paper]

            paper_inserted = 0
            paper_skipped = 0
            for chunk in chunks:
                clean_chunk = normalize_content(chunk)
                if len(clean_chunk) < 25:
                    paper_skipped += 1
                    continue
                if insert_document(clean_chunk, conn, cursor, model, commit=False, silent=True):
                    paper_inserted += 1
                else:
                    paper_skipped += 1

            conn.commit()
            bm25_utils.needs_update = True
            total_inserted += paper_inserted
            total_skipped += paper_skipped
            details.append(
                {
                    "arxiv_id": arxiv_id,
                    "title": title,
                    "source_mode": source_mode,
                    "chunks_inserted": paper_inserted,
                    "chunks_skipped": paper_skipped,
                }
            )

        cursor.execute("SELECT COUNT(*) FROM document;")
        row = cursor.fetchone()
        total_db_docs = int(row[0]) if row else 0

        return {
            "papers_ingested": len(details),
            "chunks_inserted": total_inserted,
            "chunks_skipped": total_skipped,
            "total_db_docs": total_db_docs,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "details": details,
        }
    finally:
        cursor.close()
        conn.close()
