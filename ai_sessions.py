"""AI Sessions tab: Claude Code and Codex sessions on the server the Monitor runs on.

Read-only. Both tools keep every session as a JSON Lines file:

* Claude Code: <config>/projects/<folder with every non-alphanumeric character turned into "-">/<session id>.jsonl,
  where <config> is ~/.claude or $CLAUDE_CONFIG_DIR. Sub-agent transcripts (agent-*.jsonl, <id>/subagents/) are left out.
* Codex: <home>/sessions/YYYY/MM/DD/rollout-<time>-<session id>.jsonl (and archived_sessions/), where <home> is
  ~/.codex or $CODEX_HOME. Both the current format (session_meta / response_item / event_msg records) and the older one
  (a bare meta object followed by bare items) are read.

Running sessions come from the process table: a `claude` or `codex` process is matched to its file by the session id
on its command line, the file it holds open (Codex), or its working folder and start time.

Only summaries are listed. A session's messages are read when it is opened, text only: tool calls show their name,
tool output, thinking and pictures are never sent, every text is cut short, and anything that looks like a key, token
or password is masked. The routes sit behind the Monitor's own sign-in (security.authenticate covers every endpoint).
"""
import datetime
import glob
import json
import os
import pwd
import re
import shlex
import socket
import threading
import time

from flask import Blueprint, jsonify, request

try:
    import psutil
except ImportError:  # the tab still lists history; nothing can be shown as running
    psutil = None

bp = Blueprint('ai_sessions', __name__)

TOOLS = ('claude', 'codex')
HEAD_BYTES = 256 * 1024          # enough for the first prompt and the session's metadata
TAIL_BYTES = 512 * 1024          # enough for the last message of almost every session
DETAIL_BYTES = 3 * 1024 * 1024   # read for an opened session
TITLE_CHARS = 140
PREVIEW_CHARS = 240
DETAIL_MESSAGES = 40
DETAIL_CHARS = 4000
RUNNING_SECONDS = 30             # written to this recently while its process is alive: working, not waiting
DEFAULT_LIMIT, MAX_LIMIT = 200, 1000
_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{3,79}$')
_CODEX_FILE_ID = re.compile(r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$', re.I)

# ── masking ──────────────────────────────────────────────────────────────
_SECRETS = [
    (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)', re.S), '[private key hidden]'),
    (re.compile(r'\b(sk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,})'), '[key hidden]'),
    (re.compile(r'\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})'), '[token hidden]'),
    (re.compile(r'\b(xox[abposr]-[A-Za-z0-9-]{10,})'), '[token hidden]'),
    (re.compile(r'\b(AKIA[0-9A-Z]{16})\b'), '[key hidden]'),
    (re.compile(r'\b(AIza[0-9A-Za-z_-]{30,})'), '[key hidden]'),
    (re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}'), '[token hidden]'),
    (re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{12,}'), r'\1 [hidden]'),
    (re.compile(r'(https?://)[^/@\s:]+:[^/@\s]+@'), r'\1***@'),
    (re.compile(r'(?i)\b([A-Z0-9_]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)[A-Z0-9_]*)(\s*[=:]\s*)'
                r'("[^"\n]{3,}"|\'[^\'\n]{3,}\'|[^\s"\'`,;]{3,})'), r'\1\2[hidden]'),
]


def mask(text):
    if not text:
        return ''
    text = str(text)
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


def clip(text, limit):
    text = mask(text).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def one_line(text, limit):
    return clip(re.sub(r'\s+', ' ', str(text or '')), limit)


def iso(ts):
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


# ── where the files are ─────────────────────────────────────────────────
def _homes():
    """home folder -> user name. AI_SESSIONS_HOMES (folders separated by ':') replaces the search of every login's home."""
    homes = {}
    listed = os.environ.get('AI_SESSIONS_HOMES')
    if listed:
        for home in listed.split(os.pathsep):
            if home.strip():
                homes[os.path.realpath(os.path.expanduser(home.strip()))] = _owner(home.strip())
        return homes
    try:
        for entry in pwd.getpwall():
            if (entry.pw_uid == 0 or entry.pw_uid >= 1000) and entry.pw_dir and os.path.isdir(entry.pw_dir):
                homes.setdefault(os.path.realpath(entry.pw_dir), entry.pw_name)
    except Exception:
        pass
    own = os.path.realpath(os.path.expanduser('~'))
    homes.setdefault(own, _owner(own))
    return homes


def _owner(path):
    try:
        return pwd.getpwuid(os.stat(path).st_uid).pw_name
    except Exception:
        return ''


def roots(extra=()):
    """[(tool, folder, user)] for every Claude Code and Codex folder that exists."""
    found, seen = [], set()

    def add(tool, folder, user):
        folder = os.path.realpath(os.path.expanduser(folder))
        if (tool, folder) not in seen and os.path.isdir(folder):
            seen.add((tool, folder))
            found.append((tool, folder, user or _owner(folder)))

    for home, user in _homes().items():
        add('claude', os.path.join(home, '.claude'), user)
        add('codex', os.path.join(home, '.codex'), user)
    if os.environ.get('CLAUDE_CONFIG_DIR'):
        add('claude', os.environ['CLAUDE_CONFIG_DIR'], None)
    if os.environ.get('CODEX_HOME'):
        add('codex', os.environ['CODEX_HOME'], None)
    for tool, folder, user in extra:
        add(tool, folder, user)
    return found


def session_files(found_roots):
    """Every session file, newest first: dicts with tool, path, user, mtime, size, archived."""
    files = []
    for tool, folder, user in found_roots:
        if tool == 'claude':
            paths = [(p, False) for p in glob.glob(os.path.join(glob.escape(folder), 'projects', '*', '*.jsonl'))
                     if not os.path.basename(p).startswith('agent-')]
        else:
            base = glob.escape(folder)
            paths = [(p, False) for p in glob.glob(os.path.join(base, 'sessions', '**', 'rollout-*.jsonl'), recursive=True)]
            paths += [(p, True) for p in glob.glob(os.path.join(base, 'archived_sessions', '**', 'rollout-*.jsonl'), recursive=True)]
        for path, archived in paths:
            try:
                st = os.stat(path)
            except OSError:
                continue
            files.append({'tool': tool, 'path': path, 'root': folder, 'user': user, 'mtime': st.st_mtime,
                          'size': st.st_size, 'archived': archived})
    files.sort(key=lambda f: f['mtime'], reverse=True)
    return files


def file_id(tool, path):
    name = os.path.basename(path)
    if tool == 'claude':
        return name[:-6]
    found = _CODEX_FILE_ID.search(name)
    return found.group(1) if found else name[:-6]


def claude_folder_name(cwd):
    return re.sub(r'[^A-Za-z0-9]', '-', cwd or '')


# ── reading a file ──────────────────────────────────────────────────────
def _records(data, drop_first, drop_last):
    lines = data.split(b'\n')
    if drop_first:
        lines = lines[1:]
    if drop_last and lines:
        lines = lines[:-1]
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            out.append(value)
    return out


def read_head(path, limit=HEAD_BYTES):
    with open(path, 'rb') as handle:
        data = handle.read(limit + 1)
    return _records(data[:limit], False, len(data) > limit)


def read_tail(path, size, limit=TAIL_BYTES):
    start = max(0, size - limit)
    with open(path, 'rb') as handle:
        handle.seek(start)
        data = handle.read(limit)
    return _records(data, start > 0, False), start > 0


_COMMAND = re.compile(r'<command-name>\s*([^<]+?)\s*</command-name>(?:.*?<command-args>\s*([^<]*?)\s*</command-args>)?', re.S)
_CLAUDE_NOISE = ('<local-command-stdout>', '<local-command-stderr>', '<local-command-caveat>', '<system-reminder>',
                 'Caveat: The messages below', '<bash-stdout>', '<bash-stderr>', '<user-memory-input>')
_CODEX_NOISE = ('<environment_context>', '<user_instructions>', '# AGENTS.md', '<turn_aborted>', '<user_shell_command>')


def claude_message(record):
    kind = record.get('type')
    if kind not in ('user', 'assistant') or record.get('isMeta') or record.get('isSidechain') or record.get('isCompactSummary'):
        return None
    message = record.get('message') if isinstance(record.get('message'), dict) else {}
    content = message.get('content')
    texts, tools = [], []
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get('type') == 'text' and isinstance(block.get('text'), str):
                texts.append(block['text'])
            elif block.get('type') == 'tool_use':
                tools.append(str(block.get('name') or 'tool')[:60])
    text = '\n'.join(t for t in texts if t).strip()
    if kind == 'user' and text:
        command = _COMMAND.search(text)
        if command:
            text = (command.group(1) + (' ' + command.group(2) if command.group(2) else '')).strip()
        elif text.startswith(_CLAUDE_NOISE) or text.startswith('[Request interrupted'):
            return None
    if not text and not tools:
        return None
    return {'role': kind, 'text': text, 'tools': tools, 'at': record.get('timestamp'), 'model': message.get('model')}


def codex_message(record, use_events):
    kind, payload, at = record.get('type'), record.get('payload'), record.get('timestamp')
    if kind == 'event_msg' and isinstance(payload, dict):
        if not use_events:
            return None
        if payload.get('type') == 'user_message':
            role = 'user'
        elif payload.get('type') == 'agent_message':
            role = 'assistant'
        else:
            return None
        text = str(payload.get('message') or '').strip()
        if role == 'user' and text.startswith(_CODEX_NOISE):
            return None
        return {'role': role, 'text': text, 'tools': [], 'at': at} if text else None
    item = payload if kind == 'response_item' and isinstance(payload, dict) else (record if kind in (
        'message', 'function_call', 'local_shell_call', 'custom_tool_call') else None)
    if item is None:
        return None
    item_type = item.get('type')
    if item_type in ('function_call', 'local_shell_call', 'custom_tool_call'):
        name = item.get('name') or ('shell' if item_type == 'local_shell_call' else 'tool')
        return {'role': 'assistant', 'text': '', 'tools': [str(name)[:60]], 'at': at}
    if item_type != 'message' or use_events:
        return None
    role = item.get('role')
    if role not in ('user', 'assistant'):
        return None
    texts = [part.get('text') for part in item.get('content') or []
             if isinstance(part, dict) and part.get('type') in ('input_text', 'output_text', 'text') and isinstance(part.get('text'), str)]
    text = '\n'.join(texts).strip()
    if not text or (role == 'user' and text.startswith(_CODEX_NOISE)):
        return None
    return {'role': role, 'text': text, 'tools': [], 'at': at}


def codex_uses_events(records):
    return any(r.get('type') == 'event_msg' and isinstance(r.get('payload'), dict)
               and r['payload'].get('type') in ('user_message', 'agent_message') for r in records)


def messages(tool, records):
    if tool == 'claude':
        found = [claude_message(r) for r in records]
    else:
        use_events = codex_uses_events(records)
        found = [codex_message(r, use_events) for r in records]
    return [m for m in found if m]


def _meta(tool, records, meta):
    """Fill meta (cwd, branch, version, model, title, started, id) from records, earlier values kept unless noted."""
    for r in records:
        if tool == 'claude':
            for field, key in (('cwd', 'cwd'), ('branch', 'gitBranch'), ('version', 'version'), ('id', 'sessionId')):
                if r.get(key) and not meta.get(field):
                    meta[field] = str(r[key])
            if r.get('type') in ('user', 'assistant') and not meta.get('started'):
                meta['started'] = r.get('timestamp')
            if r.get('type') == 'summary' and r.get('summary'):
                meta['summary'] = r['summary']                    # the newest summary wins
            for key in ('customTitle', 'aiTitle', 'title'):
                if r.get('type') != 'assistant' and isinstance(r.get(key), str) and r[key].strip():
                    meta['custom_title'] = r[key]
            message = r.get('message')
            if r.get('type') == 'assistant' and isinstance(message, dict) and message.get('model') and message['model'] != '<synthetic>':
                meta['model'] = message['model']                  # the newest model wins
        else:
            payload = r.get('payload') if isinstance(r.get('payload'), dict) else None
            if r.get('type') == 'session_meta' and payload:
                meta.setdefault('id', payload.get('id'))
                meta.setdefault('started', payload.get('timestamp') or r.get('timestamp'))
                meta.setdefault('cwd', payload.get('cwd'))
                meta.setdefault('version', payload.get('cli_version'))
                git = payload.get('git') if isinstance(payload.get('git'), dict) else {}
                meta.setdefault('branch', git.get('branch'))
            elif r.get('type') == 'turn_context' and payload:
                if payload.get('model'):
                    meta['model'] = payload['model']
                if payload.get('cwd') and not meta.get('cwd'):
                    meta['cwd'] = payload['cwd']
            elif r.get('type') is None and r.get('id') and r.get('timestamp') and not meta.get('id'):   # older Codex: a bare meta line
                meta['id'] = r['id']
                meta.setdefault('started', r['timestamp'])
                git = r.get('git') if isinstance(r.get('git'), dict) else {}
                meta.setdefault('branch', git.get('branch'))
    return meta


_cache, _cache_lock = {}, threading.Lock()


def summarize(entry):
    """One session's list entry, cached until its file changes."""
    key = entry['path']
    stamp = (entry['mtime'], entry['size'])
    with _cache_lock:
        hit = _cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    tool, path = entry['tool'], entry['path']
    head = read_head(path)
    tail, cut = read_tail(path, entry['size']) if entry['size'] > HEAD_BYTES else ([], False)
    meta = _meta(tool, head, {})
    if tail:
        _meta(tool, tail, meta)
    first_messages = messages(tool, head)
    last_messages = messages(tool, tail) if tail else first_messages
    if not last_messages and cut:                          # one huge last line: look further back once
        tail, cut = read_tail(path, entry['size'], DETAIL_BYTES)
        last_messages = messages(tool, tail)
    first_prompt = next((m['text'] for m in first_messages if m['role'] == 'user' and m['text']), '')
    last = next((m for m in reversed(last_messages) if m['text'] or m['tools']), None)
    last_text = next((m for m in reversed(last_messages) if m['text']), None)
    cwd = meta.get('cwd') or ''
    title = meta.get('custom_title') or meta.get('summary') or first_prompt
    summary = {
        'key': f'{tool}:{file_id(tool, path)}', 'tool': tool, 'id': file_id(tool, path),   # the id the file is found by
        'user': entry['user'], 'cwd': cwd, 'project': os.path.basename(cwd.rstrip('/')) or cwd or '',
        'title': one_line(title, TITLE_CHARS) or 'Untitled session',
        'first_prompt': one_line(first_prompt, PREVIEW_CHARS),
        'last': None if not last else {
            'role': last['role'], 'at': last.get('at'), 'tools': last['tools'][-3:],
            'text': one_line((last_text or {}).get('text', '') if not last['text'] else last['text'], PREVIEW_CHARS)},
        'started': meta.get('started'), 'updated': iso(entry['mtime']), 'updated_ts': entry['mtime'],
        'model': meta.get('model'), 'branch': meta.get('branch'), 'version': meta.get('version'),
        'size': entry['size'], 'archived': entry['archived'],
    }
    with _cache_lock:
        _cache[key] = (stamp, summary)
        if len(_cache) > 4 * MAX_LIMIT:
            for stale in list(_cache)[:len(_cache) - 2 * MAX_LIMIT]:
                _cache.pop(stale, None)
    return summary


# ── running processes ──────────────────────────────────────────────────
def classify(name, cmdline, exe):
    argv = [str(a) for a in (cmdline or [])]
    first = os.path.basename(argv[0]) if argv else ''
    second = os.path.basename(argv[1]) if len(argv) > 1 else ''
    exe, name = exe or '', name or ''
    runtime = first.startswith(('node', 'bun')) or first == 'deno'
    script = argv[1] if len(argv) > 1 and runtime else ''
    if first == 'claude' or name == 'claude' or '/claude/versions/' in exe or (runtime and (
            second == 'claude' or re.search(r'claude-code/(cli\.m?js|bin/claude)$', script))):
        return 'claude'
    if first == 'codex' or name == 'codex' or re.match(r'codex-(x86_64|aarch64)', name) or (runtime and (
            second == 'codex' or '@openai/codex' in script)):
        return 'codex'
    return None


def _flag_value(argv, names):
    for i, arg in enumerate(argv):
        for name in names:
            if arg == name and i + 1 < len(argv) and _ID.match(argv[i + 1]):
                return argv[i + 1]
            if arg.startswith(name + '=') and _ID.match(arg[len(name) + 1:]):
                return arg[len(name) + 1:]
    return None


def _resume_id(kind, argv):
    if kind == 'claude':
        return _flag_value(argv, ('--resume', '-r', '--session-id'))
    for i, arg in enumerate(argv):                 # codex resume <id> / codex exec resume <id>
        if arg == 'resume' and i + 1 < len(argv) and _ID.match(argv[i + 1]):
            return argv[i + 1]
    return None


_procs = {}       # pid -> psutil.Process, kept so cpu_percent() measures since the last refresh


def processes():
    """Running Claude Code and Codex processes (a wrapper and the program it starts count once), or None without psutil."""
    if psutil is None:
        return None
    found = {}
    for proc in psutil.process_iter(['pid', 'ppid', 'name', 'cmdline', 'exe', 'create_time', 'username', 'cwd', 'terminal']):
        info = proc.info
        if info['pid'] == os.getpid():
            continue
        kind = classify(info.get('name'), info.get('cmdline'), info.get('exe'))
        if kind:
            found[info['pid']] = dict(info, kind=kind, proc=proc, children=[])
    for pid in list(found):
        parent = found.get(found[pid].get('ppid'))
        if parent and parent['kind'] == found[pid]['kind']:
            parent['children'].append(found.pop(pid))
    alive = set()
    out = []
    for pid, info in found.items():
        group = [info] + info['children']
        cpu = rss = 0.0
        open_files = []
        for member in group:
            proc = _procs.get(member['pid'])
            if proc is None or proc.pid != member['pid']:
                proc = _procs[member['pid']] = member['proc']
            alive.add(member['pid'])
            try:
                with proc.oneshot():
                    cpu += proc.cpu_percent(None)
                    rss += proc.memory_info().rss
            except Exception:
                pass
            if info['kind'] == 'codex':
                try:
                    open_files += [f.path for f in proc.open_files() if f.path.endswith('.jsonl')]
                except Exception:
                    pass
        argv = [str(a) for a in (info.get('cmdline') or [])]
        environment = {}
        try:
            environment = info['proc'].environ()
        except Exception:
            pass
        out.append({
            'pid': pid, 'kind': info['kind'], 'user': info.get('username') or '', 'cwd': info.get('cwd') or '',
            'started_ts': info.get('create_time') or 0, 'started': iso(info.get('create_time')),
            'cpu': round(cpu, 1), 'rss': int(rss), 'tty': info.get('terminal') or '',
            'args': one_line(' '.join([os.path.basename(argv[0])] + argv[1:]) if argv else '', 200),
            'headless': any(a in ('-p', '--print') for a in argv) or (len(argv) > 1 and argv[1] == 'exec'),
            'resume_id': _resume_id(info['kind'], argv), 'open_files': open_files,
            'config_dir': environment.get('CLAUDE_CONFIG_DIR' if info['kind'] == 'claude' else 'CODEX_HOME'),
            'home': _home_of(info.get('username')),
        })
    for pid in list(_procs):
        if pid not in alive:
            _procs.pop(pid, None)
    return out


def _home_of(user):
    try:
        return pwd.getpwnam(user).pw_dir if user else None
    except KeyError:
        return None


def _process_view(p):
    return {k: p[k] for k in ('pid', 'user', 'cwd', 'started', 'cpu', 'rss', 'tty', 'args', 'headless')}


def match(procs, files, summaries):
    """pid -> file path, for each process whose session file can be told apart."""
    by_path = {f['path']: f for f in files}
    by_id = {}
    for f in files:
        by_id.setdefault((f['tool'], file_id(f['tool'], f['path'])), f['path'])
    cwd_of = {s_path: s['cwd'] for s_path, s in summaries.items()}
    taken, result = set(), {}
    # newest process first, so it gets the newest file in a shared folder
    for p in sorted(procs, key=lambda p: p['started_ts'], reverse=True):
        path = next((f for f in p['open_files'] if f in by_path and f not in taken), None)
        if not path and p['cwd']:
            candidates = []
            for f in files:
                if f['tool'] != p['kind'] or f['path'] in taken or f['mtime'] < p['started_ts'] - 5:
                    continue
                same_folder = cwd_of.get(f['path']) == p['cwd'] or (
                    p['kind'] == 'claude' and os.path.basename(os.path.dirname(f['path'])) == claude_folder_name(p['cwd']))
                if same_folder:
                    candidates.append(f)
            if candidates:
                path = max(candidates, key=lambda f: f['mtime'])['path']
        if not path and p['resume_id']:
            path = by_id.get((p['kind'], p['resume_id']))
            if path in taken:
                path = None
        if path:
            taken.add(path)
            result[p['pid']] = path
    return result


# ── the routes ──────────────────────────────────────────────────────────
def collect(limit=DEFAULT_LIMIT):
    procs = processes()
    extra = []
    for p in procs or []:
        if p['config_dir']:
            extra.append((p['kind'], p['config_dir'], p['user']))
        elif p['home']:
            extra.append((p['kind'], os.path.join(p['home'], '.claude' if p['kind'] == 'claude' else '.codex'), p['user']))
    found_roots = roots(extra)
    files = session_files(found_roots)
    now = time.time()
    # the newest files, plus any file a live process may be writing (it can be older than the cut-off when idle for long)
    chosen = files[:limit]
    if procs:
        oldest_start = min(p['started_ts'] for p in procs) - 5
        chosen_paths = {f['path'] for f in chosen}
        chosen += [f for f in files[limit:] if f['mtime'] >= oldest_start and f['path'] not in chosen_paths][:200]
    summaries = {}
    for f in chosen:
        try:
            summaries[f['path']] = summarize(f)
        except OSError:
            continue
    matched = match(procs or [], [f for f in chosen if f['path'] in summaries], summaries)
    by_path_pid = {path: pid for pid, path in matched.items()}
    proc_by_pid = {p['pid']: p for p in procs or []}
    sessions = []
    for f in chosen:
        if f['path'] not in summaries:
            continue
        s = dict(summaries[f['path']])
        pid = by_path_pid.get(f['path'])
        if pid:
            s['process'] = _process_view(proc_by_pid[pid])
            s['status'] = 'running' if now - f['mtime'] < RUNNING_SECONDS else 'idle'
        elif procs is None:
            s['status'] = 'running' if now - f['mtime'] < RUNNING_SECONDS else 'ended'
        else:
            s['status'] = 'ended'
        sessions.append(s)
    for p in procs or []:
        if p['pid'] not in matched:            # started, but nothing written yet (or a file this user cannot read)
            sessions.append({
                'key': f"{p['kind']}:pid{p['pid']}", 'tool': p['kind'], 'id': None, 'user': p['user'], 'cwd': p['cwd'],
                'project': os.path.basename(p['cwd'].rstrip('/')) or p['cwd'], 'title': 'New session, no messages yet',
                'first_prompt': '', 'last': None, 'started': p['started'], 'updated': p['started'],
                'updated_ts': p['started_ts'], 'status': 'idle', 'process': _process_view(p), 'model': None,
                'branch': None, 'version': None, 'size': 0, 'archived': False, 'no_file': True})
    order = {'running': 0, 'idle': 1, 'ended': 2}
    sessions.sort(key=lambda s: (order[s['status']], -(s['updated_ts'] or 0)))
    midnight = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    counts = {'running': sum(s['status'] == 'running' for s in sessions), 'idle': sum(s['status'] == 'idle' for s in sessions),
              'today': sum(f['mtime'] >= midnight for f in files), 'total': len(files),
              'claude': sum(f['tool'] == 'claude' for f in files), 'codex': sum(f['tool'] == 'codex' for f in files)}
    notes = []
    if procs is None:
        notes.append('psutil is not installed, so running sessions are guessed from recent writes.')
    elif hasattr(os, 'geteuid') and os.geteuid() != 0:
        notes.append("The Monitor is not running as root, so other users' sessions and some process details may be missing.")
    return {
        'server': socket.gethostname(), 'scanned_at': iso(now), 'sessions': sessions, 'counts': counts,
        'roots': [{'tool': t, 'path': p, 'user': u, 'sessions': sum(f['root'] == p for f in files)} for t, p, u in found_roots],
        'limit': limit, 'more': len(files) > limit, 'process_scan': procs is not None, 'notes': notes,
    }


def _limit():
    try:
        return max(1, min(int(request.args.get('limit', DEFAULT_LIMIT)), MAX_LIMIT))
    except ValueError:
        return DEFAULT_LIMIT


@bp.route('/api/ai-sessions')
def api_ai_sessions():
    return jsonify(collect(_limit()))


def find_file(tool, session_id):
    for f in session_files([r for r in roots() if r[0] == tool] + _process_roots(tool)):
        if file_id(tool, f['path']) == session_id:
            return f
    return None


def _process_roots(tool):
    out = []
    for p in processes() or []:
        if p['kind'] == tool and (p['config_dir'] or p['home']):
            folder = p['config_dir'] or os.path.join(p['home'], '.claude' if tool == 'claude' else '.codex')
            if os.path.isdir(folder):
                out.append((tool, os.path.realpath(folder), p['user']))
    return out


def resume_command(tool, session_id, cwd):
    run = f'claude --resume {session_id}' if tool == 'claude' else f'codex resume {session_id}'
    return f'cd {shlex.quote(cwd)} && {run}' if cwd else run


@bp.route('/api/ai-sessions/<tool>/<session_id>')
def api_ai_session(tool, session_id):
    if tool not in TOOLS or not _ID.match(session_id):
        return jsonify(error='Unknown session'), 404
    entry = find_file(tool, session_id)
    if not entry:
        return jsonify(error='That session file is gone.'), 404
    summary = summarize(entry)
    records, cut = read_tail(entry['path'], entry['size'], DETAIL_BYTES)
    found = messages(tool, records)
    shown = found[-DETAIL_MESSAGES:]
    out = [{'role': m['role'], 'at': m.get('at'), 'tools': m['tools'][:12],
            'text': clip(m['text'], DETAIL_CHARS)} for m in shown]
    return jsonify(dict(summary, messages=out, earlier=cut or len(found) > len(shown),
                        path=entry['path'], resume=resume_command(tool, summary['id'], summary['cwd'])))
