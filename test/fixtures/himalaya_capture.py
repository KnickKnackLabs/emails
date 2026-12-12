"""Record the child process's view of the projected config, then fail."""

import json
import os
import stat
import sys
import tomllib
from pathlib import Path


def main():
    config = Path(sys.argv[2])
    observation = {
        "argv": sys.argv[1:],
        "rust_log": os.environ.get("RUST_LOG"),
        "config_mode": stat.S_IMODE(config.stat().st_mode),
        "directory_mode": stat.S_IMODE(config.parent.stat().st_mode),
        "accounts": list(tomllib.loads(config.read_text())["accounts"]),
    }
    Path(os.environ["CAPTURE"]).write_text(json.dumps(observation))
    return 3


if __name__ == "__main__":
    sys.exit(main())
