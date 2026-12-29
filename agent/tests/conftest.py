"""
pytest puts the *test* directory on sys.path, not the package root, so the
modules under test (workspace, questions, progress) would not be importable
without this.

Woodwork keeps sessions and event logs under WOODWORK_HOME: a throwaway
folder, so tests never touch ~/.woodwork.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["WOODWORK_HOME"] = tempfile.mkdtemp(prefix="atlas-woodwork-")
os.environ.pop("ATLAS_WOODWORK_ROOT", None)
