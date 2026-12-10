"""Offline-first PostgreSQL connection pool & cached SentenceTransformer loader."""

from __future__ import annotations

import os
from pathlib import Path

# Disable TensorFlow/oneDNN overhead before ML imports
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import psycopg2
from psycopg2 import pool
from dotenv import load_dotenv

_SRC_DIR = Path(__file__).resolve().parents[2]
load_dotenv(_SRC_DIR / ".env")
load_dotenv(_SRC_DIR.parent / ".env")
load_dotenv()

_cached_model = None
_db_pool: pool.ThreadedConnectionPool | None = None


class _PooledConnection:
    """Thin proxy so existing `conn.close()` calls return connections to the pool."""

    def __init__(self, raw_conn, conn_pool: pool.ThreadedConnectionPool) -> None:
        self._conn = raw_conn
        self._pool = conn_pool
        self._released = False

    def close(self) -> None:
        if not self._released:
            self._released = True
            self._pool.putconn(self._conn)

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


def _get_pool() -> pool.ThreadedConnectionPool | None:
    global _db_pool
    if _db_pool is not None:
        return _db_pool
    try:
        _db_pool = pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=10,
            host=os.getenv("DB_HOST"),
            port=os.getenv("DB_PORT"),
            database=os.getenv("DB_NAME"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
        )
        return _db_pool
    except Exception as e:
        print(f"Error creating PostgreSQL pool: {e}")
        return None


def db_connection():
    p = _get_pool()
    if not p:
        return None
    try:
        return _PooledConnection(p.getconn(), p)
    except Exception as e:
        print(f"Error acquiring PostgreSQL connection: {e}")
        return None


def get_db_cursor(conn):
    return conn.cursor() if conn else None


def get_model():
    """Load the SentenceTransformer model once from local disk cache (100% offline)."""
    global _cached_model
    if _cached_model is not None:
        return _cached_model

    model_name = os.getenv("EMBEDDER_MODEL") or "paraphrase-multilingual-MiniLM-L12-v2"

    from sentence_transformers import SentenceTransformer

    try:
        _cached_model = SentenceTransformer(model_name, local_files_only=True)
        print(f"Model '{model_name}' loaded offline from local cache.")
        return _cached_model
    except Exception as first_err:
        print(f"Offline cache miss for '{model_name}' ({first_err}); loading normally...")
        try:
            _cached_model = SentenceTransformer(model_name)
            print(f"Model '{model_name}' loaded and cached.")
            return _cached_model
        except Exception as e:
            print(f"Error loading model '{model_name}': {e}")
            return None
