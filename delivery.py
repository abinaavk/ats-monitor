"""How answers travel: files the browser may keep, and everything compressed.

A page names some fifty files. Without a version in their address the browser has to ask about each one again on every load, which
on a phone is fifty trips through Cloudflare and the tunnel. So the page gets them as /static/js/x.js?v=<mark of its content>: such an
address never changes its content, and is kept for a year without asking. A new version of a file has a new address.
"""
import gzip
import hashlib
import os
import re

from flask import request

NAMED = re.compile(r'''(?<=["'])(/static/[A-Za-z0-9_./-]+\.(?:js|css|png|svg|woff2))(?=["'])''')
WORTH_IT = re.compile(r'(text/(?!event-stream)[a-z0-9.+-]+|application/(json|javascript|manifest\+json)|image/svg\+xml)(;|$)')
SMALL = 1000                    # below this, compressing gains nothing
_marks, _packed = {}, {}


def version_of(app):
    """A mark of everything a page is made of. Each answer carries it, so that a page which is open learns that the Monitor was updated."""
    seen = hashlib.sha256()
    for folder in (app.template_folder, app.static_folder):
        for path, _, names in sorted(os.walk(os.path.join(app.root_path, folder))):
            for name in sorted(names):
                if name.endswith(('.html', '.js', '.css')):
                    with open(os.path.join(path, name), 'rb') as stream:
                        seen.update(name.encode() + b'\0' + hashlib.sha256(stream.read()).digest())
    return seen.hexdigest()[:12]


def mark(app, name):
    """A short mark of what the file holds, or None when there is no such file. Read again only when the file changed."""
    path = os.path.normpath(os.path.join(app.static_folder, name))
    if not path.startswith(app.static_folder + os.sep):
        return None
    try:
        seen = os.stat(path)
        now = (seen.st_mtime_ns, seen.st_size)
        if _marks.get(path, (None,))[0] != now:
            with open(path, 'rb') as stream:
                _marks[path] = (now, hashlib.sha256(stream.read()).hexdigest()[:12])
        return _marks[path][1]
    except OSError:
        return None


def init_app(app):
    version = version_of(app)
    app.context_processor(lambda: {'monitor_version': version})

    def named(match):
        of = mark(app, match[1].removeprefix('/static/'))
        return f'{match[1]}?v={of}' if of else match[1]

    # Registered before every other after_request, so it runs last, on the finished answer.
    @app.after_request
    def deliver(response):
        static = request.endpoint == 'static'
        if not static:
            response.headers['X-Monitor-Version'] = version
        if response.status_code != 200 or request.method != 'GET' or response.headers.get('Content-Encoding') or response.is_streamed and not static:
            return response
        found = None
        if static:
            found = mark(app, (request.view_args or {}).get('filename', ''))
            if found and request.args.get('v') == found:
                response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        elif response.mimetype == 'text/html':
            response.set_data(NAMED.sub(named, response.get_data(as_text=True)))
        elif not request.path.startswith('/api/'):
            return response                                     # what servers and apps say to each other is left as it is
        if not WORTH_IT.match(response.content_type or '') or response.headers.get('Content-Range'):
            return response
        response.vary.add('Accept-Encoding')
        if 'gzip' not in request.accept_encodings:
            return response
        if static:
            key = (request.view_args or {}).get('filename')
            if _packed.get(key, (None,))[0] != found or not found:
                response.direct_passthrough = False
                _packed[key] = (found, gzip.compress(response.get_data(), 9, mtime=0))
            response.close()                                    # the file it opened to send
            body = _packed[key][1]
        else:
            body = response.get_data()
            if len(body) < SMALL:
                return response
            body = gzip.compress(body, 5, mtime=0)
        response.direct_passthrough = False
        response.set_data(body)
        response.headers['Content-Encoding'] = 'gzip'
        if response.headers.get('ETag'):
            response.set_etag(response.get_etag()[0], weak=True)   # the same file, packed: not byte for byte the same answer
        return response
