"""Print this checkout's commit, branch and published version as JSON, read from .git without running git (the image has none)."""
import json
import re
import sys
from pathlib import Path

HASH = re.compile(r'[0-9a-f]{40}')
TAG = re.compile(r'v\d{1,4}\.\d{1,4}\.\d{1,4}')


def tag_of(git, commit):
    """v1.2.3 when that version is this very commit, else None."""
    found, last = {}, None
    try:
        for line in (git / 'packed-refs').read_text().splitlines():
            if line.startswith('^'):                 # the commit behind the tag object on the line before
                found[last] = line[1:]
            elif ' refs/tags/' in line:
                value, _, last = line.partition(' refs/tags/')
                found[last] = value
    except OSError:
        pass
    for path in (git / 'refs' / 'tags').glob('v*'):
        found[path.name] = path.read_text().strip()
    names = [name for name, value in found.items() if value == commit and TAG.fullmatch(name)]
    return max(names, key=lambda name: [int(x) for x in name[1:].split('.')], default=None)


def version(folder):
    git = Path(folder) / '.git'
    try:
        head = (git / 'HEAD').read_text().strip()
    except OSError:                          # a download without .git, or a worktree whose .git is a file
        return {}
    if HASH.fullmatch(head):
        return {'commit': head, 'short': head[:7], 'branch': None, 'version': tag_of(git, head)}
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
    return {'commit': commit, 'short': commit[:7], 'branch': ref.removeprefix('refs/heads/'), 'version': tag_of(git, commit)} if HASH.fullmatch(commit) else {}


if __name__ == '__main__':
    print(json.dumps(version(sys.argv[1])))
