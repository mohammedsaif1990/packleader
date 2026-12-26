import atexit
import os
import shutil
import tempfile
os.environ["PACKLEADER_NO_UPDATE_CHECK"] = "1"
_JUDGE_DIR = tempfile.mkdtemp(prefix="pl-test-judge-")
os.environ["PACKLEADER_JUDGE_DIR"] = _JUDGE_DIR
atexit.register(shutil.rmtree, _JUDGE_DIR, ignore_errors=True)

# No test reads the key that the user of this machine has set.
from packleader import nag_model as _nag_model  # noqa: E402

_nag_model._USER_VARIABLES = "Software\\Packleader-tests-no-such-key"
