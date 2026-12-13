import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

BASE_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.getenv("OPS_DESK_DB", str(DATA_DIR / "opsdesk.db")))
RUNBOOKS_DIR = BASE_DIR / "runbooks"
MEMORY_DIR = DATA_DIR

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
MODEL_TEMPERATURE = float(os.getenv("OPSDESK_MODEL_TEMPERATURE", "0.2"))

# Retrieval: section-level embedding search with a keyword fallback.
# 0.6 empirically separates on-topic chunks (0.8+) from tangential ones (~0.45-0.59)
# for nomic-embed-text on this corpus; tune per model with evals/.
MIN_RETRIEVAL_SCORE = float(os.getenv("OPSDESK_MIN_RETRIEVAL_SCORE", "0.6"))
MIN_KEYWORD_SCORE = int(os.getenv("OPSDESK_MIN_KEYWORD_SCORE", "2"))
EMBEDDINGS_CACHE = DATA_DIR / "embeddings.json"
EMBED_TIMEOUT_SECONDS = float(os.getenv("OPSDESK_EMBED_TIMEOUT", "15"))

# If retrieval is weak, the report's confidence is capped below the approval floor.
WEAK_EVIDENCE_CONFIDENCE = float(os.getenv("OPSDESK_WEAK_EVIDENCE_CONFIDENCE", "0.2"))

# If set, mutating endpoints require the header X-API-Key to match this value.
APPROVER_API_KEY = os.getenv("OPSDESK_APPROVER_KEY", "").strip()

# Minimum confidence required before a human may approve (defense in depth).
MIN_APPROVE_CONFIDENCE = float(os.getenv("OPSDESK_MIN_CONFIDENCE", "0.3"))
