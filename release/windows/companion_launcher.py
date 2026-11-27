"""Entry point shared by the two independently frozen Windows executables."""

import sys

from observer_assist._companion_release import RELEASE
from observer_assist.companion_update import config_for


def main():
    config_for(RELEASE['product'])
    if sys.argv[1:] == ['--check-release-config']:
        return 0
    from manager_entry import main as launch

    return launch()


if __name__ == '__main__':
    raise SystemExit(main())
