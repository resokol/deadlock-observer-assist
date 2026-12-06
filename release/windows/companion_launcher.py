"""Entry point shared by the two independently frozen Windows executables."""

import sys

from observer_assist._companion_release import RELEASE
from observer_assist.companion_update import config_for


def main():
    config_for(RELEASE['product'])
    if sys.argv[1:] == ['--check-release-config']:
        if RELEASE['product'] == 'dsm':
            # Import the actual GUI and Gold modules in the isolated bundle,
            # without launching it. A valid update key alone is insufficient.
            from manager_entry import main as launch
            from stat_manager import hud_import, qt_gold_analytics
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2.service_account import Credentials
        return 0
    from manager_entry import main as launch

    return launch()


if __name__ == '__main__':
    raise SystemExit(main())
