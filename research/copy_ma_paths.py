"""List converted Maya ASCII paths and copy them to a Linux desktop clipboard."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


DEFAULT_ROOT = Path("/home/kartikey.sinha/Desktop/local-git-repos/ma-versions")


def version_order(path):
    return [int(part) if part.isdigit() else part for part in re.split(r"([0-9]+)", str(path))]


def raise_walk_error(error):
    raise error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=DEFAULT_ROOT)
    root = parser.parse_args().folder.expanduser().resolve()
    if not root.is_dir():
        parser.error("Folder does not exist: {}".format(root))

    paths = []
    for directory, _, names in os.walk(str(root), onerror=raise_walk_error):
        for name in names:
            if name.lower().endswith(".ma") and not name.startswith(".converting-"):
                path = Path(directory) / name
                if path.is_file():
                    paths.append(path)
    if not paths:
        parser.exit(1, "No .ma files found under {}\n".format(root))
    listing = "".join(str(path) + "\n" for path in sorted(paths, key=version_order))
    data = os.fsencode(listing)
    output = root / "ma-file-paths.txt"
    with tempfile.NamedTemporaryFile(dir=str(root), delete=False) as temp:
        try:
            temp.write(data)
            temp.flush()
            os.replace(temp.name, str(output))
        finally:
            if os.path.exists(temp.name):
                os.unlink(temp.name)
    print("Saved {} paths to {}".format(len(paths), output))

    commands = []
    if os.environ.get("WAYLAND_DISPLAY"):
        commands.append(["wl-copy"])
    if os.environ.get("DISPLAY"):
        commands.extend([["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]])
    for command in commands:
        if shutil.which(command[0]) and subprocess.run(command, input=data).returncode == 0:
            print("Copied paths to clipboard.")
            break
    else:
        print("Clipboard unavailable. The text file contains the full list.")


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:
        sys.exit(str(exc))
