#!/usr/bin/env python3
"""Resave Maya Binary scenes below vNNN folders into a separate Maya ASCII tree."""
import argparse
import os
from pathlib import Path
import re
import sys
import tempfile


DEFAULT_DEST = Path("/home/kartikey.sinha/Desktop/local-git-repos/ma-versions")


def open_scene(cmds, path):
    cmds.file(str(path), open=True, force=True, prompt=False, executeScriptNodes=False)
    if cmds.file(query=True, errorStatus=True):
        raise RuntimeError("Maya reported a read error for {}".format(path))


def convert(cmds, source, target):
    open_scene(cmds, source)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Stage in the final directory so relative references have the same context.
    fd, name = tempfile.mkstemp(prefix=".converting-", suffix=".ma", dir=str(target.parent))
    os.close(fd)
    staged = Path(name)
    try:
        cmds.file(rename=str(staged))
        cmds.file(save=True, force=True, type="mayaAscii", options="v=0;p=17", compress=False)
        with staged.open("rb") as stream:
            if not stream.read(12).startswith(b"//Maya ASCII"):
                raise RuntimeError("Maya did not write an uncompressed ASCII scene")
        open_scene(cmds, staged)
        # Atomic no-clobber publish on Linux, even when two runs overlap.
        os.link(str(staged), str(target))
    finally:
        staged.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory containing v001, v002, ...")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--project", type=Path, help="Maya project root containing workspace.mel")
    parser.add_argument("--dry-run", action="store_true", help="list mappings without starting Maya or writing files")
    args = parser.parse_args()
    root = args.source.expanduser().resolve()
    dest = args.dest.expanduser().resolve()
    if not root.is_dir():
        parser.error("source directory does not exist: {}".format(root))
    if root == dest or root in dest.parents:
        parser.error("choose a destination outside the source tree")
    project = args.project.expanduser().resolve() if args.project else None
    if project and not (project / "workspace.mel").is_file():
        parser.error("project directory must contain workspace.mel")
    versions = sorted((p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"v[0-9]+", p.name)),
                      key=lambda p: (int(p.name[1:]), p.name))
    if not versions:
        parser.error("no vNNN directories in {}".format(root))
    pending = []
    targets = set()
    skipped = failed = converted = 0
    for version in versions:
        files = sorted(p for p in version.rglob("*") if p.suffix.lower() == ".mb" and p.is_file())
        if not files:
            print("MISSING  {} contains no .mb".format(version), file=sys.stderr)
            failed += 1
        for path in files:
            out = dest / path.relative_to(root).with_suffix(".ma")
            if out in targets:
                parser.error("multiple inputs map to {}".format(out))
            targets.add(out)
            if out.is_file():
                print("SKIP     {} already exists".format(out))
                skipped += 1
            else:
                print("PLAN     {} -> {}".format(path, out))
                pending.append((path, out))
    if args.dry_run or not pending:
        print("Planned {}, existing {}, missing versions {}".format(len(pending), skipped, failed))
        return int(bool(failed))
    try:
        import maya.standalone as standalone
    except ImportError:
        parser.exit(2, "Conversion requires Maya's Python 3 interpreter (mayapy).\n")
    standalone.initialize(name="python")
    try:
        from maya import cmds
        if project:
            cmds.workspace(str(project), openWorkspace=True)
        cmds.file(prompt=False)
        for path, out in pending:
            try:
                convert(cmds, path, out)
                print("SAVED    {}".format(out), flush=True)
                converted += 1
            except (RuntimeError, OSError) as exc:
                print("FAILED   {}: {}".format(path, exc), file=sys.stderr, flush=True)
                failed += 1
    finally:
        standalone.uninitialize()
    print("Converted {}, existing {}, failures {}".format(converted, skipped, failed))
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
