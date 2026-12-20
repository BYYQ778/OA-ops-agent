import atexit
import logging
import os
import tempfile
from pathlib import Path

_TEST_DATA_DIRECTORY = tempfile.TemporaryDirectory(prefix="oa-ops-tests-")
os.environ["OA_DATA_DIR"] = str(Path(_TEST_DATA_DIRECTORY.name).resolve())
os.environ["OA_ENABLE_BACKGROUND_STARTUP"] = "0"
for key in ("OA_CUSTOMER", "OA_PROJECT", "OA_ENVIRONMENT"):
    os.environ[key] = ""
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
# Windows requires the log handles to be closed before TemporaryDirectory cleanup.
atexit.register(logging.shutdown)
