import pathlib
import sys

# adversarial-plan-review/ uses a hyphen and cannot be imported as a Python
# package. Scripts here are runtime utilities invoked via Bash by skills, not
# imported as a package in production. This path injection allows direct module
# imports (e.g. `from run_metrics import ...`) in tests without a package-style
# path.
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
