"""Print this checkout's commit and branch as JSON, read from .git without running git (the image has none)."""
import json
import re
import sys
from pathlib import Path

HASH = re.compile(r'[0-9a-f]{40}')


def version(folder):
    git = Path(folder) / '.git'
    try:
        head = (git / 'HEAD').read_text().strip()
    except OSError:                          # a download without .git, or a worktree whose .git is a file
        return {}
    if HASH.fullmatch(head):
        return {'commit': head, 'short': head[:7], 'branch': None}
    ref = head.removeprefix('ref: ')
    commit = ''
    try:
        commit = (git / ref).read_text().strip()
    except OSError:
        try:
            for line in (git / 'packed-refs').read_text().splitlines():
                if line.endswith(' ' + ref):
                    commit = line.split()[0]
        except OSError:
            pass
    return {'commit': commit, 'short': commit[:7], 'branch': ref.removeprefix('refs/heads/')} if HASH.fullmatch(commit) else {}


if __name__ == '__main__':
    print(json.dumps(version(sys.argv[1])))
