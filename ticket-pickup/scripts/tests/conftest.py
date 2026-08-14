import pathlib
import sys

# ticket-pickup/ uses a hyphen and cannot be imported as a Python package.
# Scripts here are runtime utilities invoked via Bash by skills, not imported
# as a package in production. This path injection allows direct module imports
# (e.g. `from auto_commit import ...`) in tests without a package-style path.
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
