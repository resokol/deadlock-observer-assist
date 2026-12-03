"""Isolate WebEngine's real HTTP rendering in a fresh Qt process."""
import os
import subprocess
import sys


def test_observer_preload_browser():
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', 'tests/browser_cases/observer_ready_cases.py', '-q'],
        env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'QTWEBENGINE_DISABLE_SANDBOX': '1'},
        capture_output=True, text=True, timeout=150)
    assert result.returncode == 0, result.stdout + result.stderr
