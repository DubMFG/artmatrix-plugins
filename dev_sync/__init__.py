"""Dev Sync — pull a plugin folder from GitHub over WiFi."""

import json
import os
import time
from fetch import AsyncFetch, HTTPException
from plugin_config import plugin_config

CONFIG_PATH = '/lib/plugins/dev_sync/config.json'
PLUGINS_ROOT = '/lib/plugins'
PRESERVE = ('config.json', 'spotify_tokens.json', 'history.json')

DEFAULTS = {
    'repo': '',
    'branch': 'main',
    'target': '',
    'sync_requested': 0,
}

cfg = plugin_config('dev_sync', DEFAULTS)


def _esc(val):
    return str(val).replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;').replace('>', '&gt;')


def _is_alnum_ch(c):
    return ('0' <= c <= '9') or ('A' <= c <= 'Z') or ('a' <= c <= 'z')


def _clean_segment(val):
    return ''.join(c for c in str(val).strip() if _is_alnum_ch(c) or c in '-_./')


def _clean_name(val):
    return ''.join(c for c in str(val).strip() if _is_alnum_ch(c) or c in '-_')


def _list_installed_plugins():
    names = []
    try:
        for entry in sorted(os.listdir(PLUGINS_ROOT)):
            if entry and not entry.startswith('.') and entry != 'dev_sync':
                try:
                    if os.stat(PLUGINS_ROOT + '/' + entry)[0] & 0x4000:
                        names.append(entry)
                except OSError:
                    pass
    except OSError:
        pass
    return names


def _parse_repo_input(raw_repo, raw_branch, raw_target):
    s = str(raw_repo).strip()
    if s.startswith('https://github.com/'):
        s = s[len('https://github.com/'):]
    elif s.startswith('http://github.com/'):
        s = s[len('http://github.com/'):]
    parts = [p for p in s.split('/') if p]
    r = _clean_segment('/'.join(parts[:2])) if len(parts) >= 2 else _clean_segment(s)
    b = _clean_segment(raw_branch)
    t = _clean_name(raw_target)
    if len(parts) >= 4 and parts[2] == 'tree':
        b = _clean_segment(parts[3]) or b
        if len(parts) >= 5:
            t = _clean_name(parts[4]) or t
    return r, b, t


repo = _clean_segment(cfg['repo'])
branch = _clean_segment(cfg['branch'])
target = _clean_name(cfg['target'])
sync_requested = int(cfg['sync_requested'] or 0)

safe_repo = _esc(repo)
safe_branch = _esc(branch)
safe_target = _esc(target)
plugin_options_html = ''.join('<option value="%s">' % _esc(n) for n in _list_installed_plugins())
status_text = 'Idle'

api = AsyncFetch('api.github.com')
raw = AsyncFetch('raw.githubusercontent.com')
queue = []
current_file = None
state = 'pending_list' if sync_requested else 'idle'
done_count = 0
last_error = ''


def _save_cfg(data):
    tmp = CONFIG_PATH + '.part'
    with open(tmp, 'w') as f:
        json.dump(data, f)
    os.rename(tmp, CONFIG_PATH)


def process_config(form):
    if form.get('reboot'):
        import machine
        machine.soft_reset()
    new_repo, new_branch, new_target = _parse_repo_input(
        form.get('repo', repo),
        form.get('branch', branch),
        form.get('target', target),
    )
    new_repo = new_repo or repo
    new_branch = new_branch or branch
    new_target = new_target or target
    want_sync = 1 if form.get('sync') else 0
    _save_cfg({
        'repo': new_repo,
        'branch': new_branch,
        'target': new_target,
        'sync_requested': want_sync,
    })


def _ensure_dir(path):
    try:
        os.mkdir(path)
    except OSError:
        pass


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _clear_flag():
    try:
        _save_cfg({
            'repo': repo,
            'branch': branch,
            'target': target,
            'sync_requested': 0,
        })
    except OSError:
        pass


def _start_list():
    global state, status_text, last_error, done_count
    if not repo or '/' not in repo or not branch or not target:
        state = 'error'
        last_error = 'Invalid config'
        status_text = last_error
        _clear_flag()
        return
    done_count = 0
    last_error = ''
    status_text = 'Listing ' + target + '...'
    api.fetch(
        '/repos/' + repo + '/contents/' + target + '?ref=' + branch,
        headers={'User-Agent': 'artmatrix-dev-sync'},
    )
    state = 'listing'


def _next_file():
    global state, current_file, status_text
    if not queue:
        state = 'done'
        status_text = 'Synced %d files to %s. Reset device.' % (done_count, target)
        _clear_flag()
        return
    name, _ = queue.pop(0)
    current_file = name
    dest = PLUGINS_ROOT + '/' + target
    _ensure_dir(dest)
    status_text = 'Fetching ' + name + '...'
    raw.fetch('/' + repo + '/' + branch + '/' + target + '/' + name, file=dest + '/' + name + '.part')
    state = 'downloading'


@api.on_complete
def _on_list(fetch):
    global queue, state, last_error, status_text
    items = fetch.to_json()
    if not isinstance(items, list):
        state = 'error'
        last_error = 'Unexpected API response'
        status_text = last_error
        _clear_flag()
        return
    queue = []
    for item in items:
        if item.get('type') == 'file':
            name = item.get('name') or ''
            if name and name not in PRESERVE and '/' not in name and '..' not in name:
                queue.append((name, item.get('size', 0)))
    _next_file()


@api.on_error
def _on_list_err(fetch):
    global state, last_error, status_text
    state = 'error'
    last_error = 'GitHub HTTP %s' % fetch.http_status
    status_text = last_error
    _clear_flag()
    return True


@raw.on_complete
def _on_file(fetch):
    global done_count, current_file, state, last_error, status_text
    name = current_file
    current_file = None
    if not name:
        _next_file()
        return
    dest = PLUGINS_ROOT + '/' + target
    part = dest + '/' + name + '.part'
    final = dest + '/' + name
    try:
        os.rename(part, final)
        done_count += 1
        _next_file()
    except OSError:
        _remove(part)
        state = 'error'
        last_error = 'Write failed: ' + name
        status_text = last_error
        _clear_flag()


@raw.on_error
def _on_file_err(fetch):
    global current_file, state, last_error, status_text
    if current_file:
        _remove(PLUGINS_ROOT + '/' + target + '/' + current_file + '.part')
        current_file = None
    state = 'error'
    last_error = 'Download HTTP %s' % fetch.http_status
    status_text = last_error
    _clear_flag()
    return True


def _draw_center(y, text, col):
    w, h = screen.measure_text(text)
    screen.pen = col
    screen.text(text, vec2(64 - w // 2, y))


if state == 'pending_list':
    _start_list()


def update():
    global state, status_text, last_error
    screen.pen = color.black
    screen.clear()
    screen.font = font.sins

    if state in ('listing', 'downloading'):
        for req in (api, raw):
            try:
                req.update()
            except (HTTPException, OSError, ValueError, MemoryError):
                state = 'error'
                last_error = 'Network error'
                status_text = last_error
                _clear_flag()

    _draw_center(20, 'DEV SYNC', color.rgb(100, 200, 255))
    _draw_center(40, target[:18], color.white)
    _draw_center(54, branch[:20], color.rgb(160, 160, 160))

    if state == 'idle':
        _draw_center(78, 'Ready', color.rgb(140, 255, 140))
        _draw_center(94, 'artmatrix.local', color.rgb(120, 120, 120))
    elif state in ('listing', 'downloading'):
        _draw_center(78, 'Syncing...', color.rgb(255, 220, 100))
        _draw_center(94, (current_file or 'listing')[:20], color.rgb(200, 200, 200))
    elif state == 'done':
        _draw_center(78, 'Synced %d files' % done_count, color.rgb(100, 255, 120))
        _draw_center(94, 'Press RESET', color.rgb(255, 200, 100))
    else:
        _draw_center(78, 'Error', color.rgb(255, 100, 100))
        _draw_center(94, (last_error or 'Failed')[:20], color.rgb(255, 180, 180))