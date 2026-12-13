import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="opsdesk-test-")
os.environ["OPS_DESK_DB"] = os.path.join(_TMP, "test.db")
os.environ.setdefault("OPSDESK_MODEL_TEMPERATURE", "0")

from opsdesk.db import seed_db  # noqa: E402

seed_db()
