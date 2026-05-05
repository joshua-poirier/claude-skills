import sys
import pathlib

# Add the scripts directory to sys.path so tests can import normalize_diff directly
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
