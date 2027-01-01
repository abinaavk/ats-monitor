#!/usr/bin/env python3
"""Update an ATS Monitor that runs in Docker to the newest published version, or put the version before back.

    sudo python3 docker/update.py              the newest version
    sudo python3 docker/update.py --back       the version that ran before this one
    sudo python3 docker/update.py --look       what runs, what is out; changes nothing

Run it in the folder the Monitor was cloned to. It builds the new version while the old one runs, starts it and looks whether it works.
When it does not, the version before is put back by itself. Servers, sign-in and settings are in the volume and are not touched.
Until the first version is published it follows the main branch, like "git pull". Standard library only.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

import move
import version
from move import HERE, Stop, compose, needs_docker, new_problem, run, say, settings

API = os.environ.get('ATS_RELEASE_API', 'https://api.github.com/repos/abinaavk') + '/ats-monitor/releases/latest'
TAG = re.compile(r'v\d{1,4}\.\d{1,4}\.\d{1,4}')
NOTE = HERE / '.git' / 'ats-previous'


def git(*args, check=True, timeout=180):
    return run('git', '-c', f'safe.directory={HERE}', '-C', str(HERE), *args, check=check, timeout=timeout)


def head():
    return git('rev-parse', 'HEAD').stdout.strip()


def name(commit=None):
    return version.tag_of(HERE / '.git', commit or head()) or (commit or head())[:7]


def newest():
    """The newest published version, or None before the first one. A GitHub that does not answer stops the update instead of meaning "none"."""
    try:
        with urllib.request.urlopen(urllib.request.Request(API, headers={'User-Agent': 'ats-monitor', 'Accept': 'application/vnd.github+json'}), timeout=30) as reply:
            tag = json.loads(reply.read(1_000_000)).get('tag_name')
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise Stop(f'GitHub answered HTTP {error.code}. Nothing was changed; try again later') from None
        if git('tag', '--list', 'v[0-9]*').stdout.strip():
            raise Stop('GitHub lists no version, although this Monitor already had one. Nothing was changed; try again later') from None
        return None
    except (OSError, ValueError):
        raise Stop('GitHub did not answer. Nothing was changed; try again later') from None
    if not TAG.fullmatch(str(tag)):
        raise Stop('The newest release has no name like v1.2.3. Nothing was changed')
    return tag


def holds(one, other):
    return git('merge-base', '--is-ancestor', other, one, check=False).returncode == 0


def target():
    """(commit, its name) to move to, or (None, name) when this folder already has it."""
    tag = newest()
    if tag:
        git('fetch', '--quiet', 'origin', f'refs/tags/{tag}:refs/tags/{tag}')
        commit = git('rev-parse', f'refs/tags/{tag}^{{commit}}').stdout.strip()
    else:
        git('fetch', '--quiet', 'origin', 'main')
        commit, tag = git('rev-parse', 'FETCH_HEAD').stdout.strip(), 'the newest merged code'
    if not holds(head(), commit) and not holds(commit, head()) and git('rev-parse', '--is-shallow-repository').stdout.strip() == 'true':
        git('fetch', '--quiet', '--unshallow', 'origin')
    return (None if holds(head(), commit) else commit), tag


def stand_on(commit):
    if git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip() == 'HEAD':
        git('checkout', '--quiet', '--detach', commit)
    else:
        git('reset', '--quiet', '--hard', commit)


def start():
    """Build what the folder holds and run it. Returns None, or what is wrong. The old containers run until the build is done."""
    try:
        run('docker', 'compose', '--project-directory', str(HERE), 'build', cwd=str(HERE), timeout=1800, show_output=True)
        compose('up', '-d', timeout=300)
        return new_problem(int(settings().get('MONITOR_PORT') or 9998))
    except Stop as stop:
        return str(stop)


def earlier():
    try:
        value = json.loads(NOTE.read_text())
    except (OSError, ValueError):
        return None
    ref = value.get('ref') if isinstance(value, dict) else None
    return ref if re.fullmatch(r'[0-9a-f]{40}', str(ref)) and ref != head() and git('cat-file', '-e', ref + '^{commit}', check=False).returncode == 0 else None


def go(commit, what):
    before, was = head(), name()
    stand_on(commit)
    say(f'Building {what}. The Monitor keeps running until that is done.')
    problem = start()
    if not problem:
        NOTE.write_text(json.dumps({'ref': before, 'name': was}))
        say(f'The Monitor now runs {name()}. Before it was {was}; to go back: sudo python3 docker/update.py --back')
        return
    say(f'{what} does not work here: {problem}\nPutting {was} back.')
    stand_on(before)
    again = start()
    raise Stop(f'{what} was not installed. {was} ' + ('runs again.' if not again else f'was put back, but it does not work either: {again}. Look with: docker compose logs'))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ways = parser.add_mutually_exclusive_group()
    ways.add_argument('--back', action='store_true', help='put the version before this one back')
    ways.add_argument('--look', action='store_true', help='say what runs and what is out, and change nothing')
    args = parser.parse_args()
    if not (HERE / '.git').is_dir():
        raise Stop(f'{HERE} is not a git clone, so there is nothing to update from')
    if args.look:
        commit, what = target()
        say(f'This folder has {name()}. ' + (f'{what} is out.' if commit else 'Nothing newer is out.'))
        return
    needs_docker()
    if git('status', '--porcelain', '--untracked-files=no').stdout.strip():
        raise Stop('Files in this folder were changed by hand. Put them back first (git status shows which); nothing was changed')
    if args.back:
        commit = earlier()
        if not commit:
            raise Stop('There is no earlier version here to go back to')
        return go(commit, name(commit))
    commit, what = target()
    if not commit:
        say(f'Nothing newer is out. This folder has {name()}.')
        return
    if not holds(commit, head()):
        raise Stop(f'This folder has work of its own that {what} does not have. Nothing was changed')
    go(commit, what)


if __name__ == '__main__':
    try:
        main()
    except (Stop, move.Stop) as stop:
        print(f'\n{stop}', file=sys.stderr)
        sys.exit(1)
