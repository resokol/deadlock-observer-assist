"""Run WebEngine view checks without sharing Qt profiles with widget unit tests."""

import os
from pathlib import Path
import subprocess
import sys


def test_battle_report_browser_regressions():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', 'tests/browser_cases/battle_report_cases.py', '-q'],
        cwd=root, env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'QTWEBENGINE_DISABLE_SANDBOX': '1'},
        capture_output=True, text=True, timeout=360,  # Expanded matrix with settled viewport/font measurements; waits remain bounded.
    )
    assert result.returncode == 0, result.stdout + result.stderr
