"""Verify an installed VoiceBridge release against its bundled SHA256 manifest."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_windows_installer import baseline_files

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('application_directory', type=Path)
    args = parser.parse_args()
    _, report = baseline_files(args.application_directory.resolve())
    print(json.dumps({'verified': True, **report}, indent=2))
