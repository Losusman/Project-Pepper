"""WHERE TEST RESULTS LIVE - one folder, written by every run and read by the app.

    <repo>/Demo/Testing Result/<part>_<stamp>/        one run: entities.json, run.json,
                                                      _root/<entity>/books, the reports
    <repo>/Demo/Testing Result/<part>.log / .err      the run's own log

The founder's layout (2026-10-08): the Pepper application in `Demo` reads its test data
from `Demo/Testing Result`, so nothing a run produces may land anywhere else. Results used
to be written to `output/testdata`, a path repeated in fifteen tools and the web API; it
is now decided here, once. Set PEPPER_RESULTS to move it - every writer and the app
follow, because none of them names a path of their own.

The tools in `tools/` run as scripts and resolve the same rule inline (the environment
variable, else this folder) so they work before `backend` is importable."""
import os

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FOLDER = os.path.join("Demo", "Testing Result")


def results_dir(repo=None, create=True):
    """The folder every test result is written to and read from."""
    d = os.environ.get("PEPPER_RESULTS") or os.path.join(repo or REPO, FOLDER)
    if create:
        os.makedirs(d, exist_ok=True)
    return d
