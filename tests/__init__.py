import atexit
import os
import shutil
import tempfile
os.environ["PACKLEADER_NO_UPDATE_CHECK"] = "1"
_JUDGE_DIR = tempfile.mkdtemp(prefix="pl-test-judge-")
os.environ["PACKLEADER_JUDGE_DIR"] = _JUDGE_DIR
atexit.register(shutil.rmtree, _JUDGE_DIR, ignore_errors=True)
