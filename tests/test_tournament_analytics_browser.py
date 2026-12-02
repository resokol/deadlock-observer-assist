"""Keep the WebEngine runtime isolated from the Qt widget tests."""
import os
from pathlib import Path
import subprocess
import sys


def test_tournament_analytics_browser_regressions():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', 'tests/browser_cases/tournament_analytics_cases.py', '-q'],
        cwd=root, env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'QTWEBENGINE_DISABLE_SANDBOX': '1'},
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
