import json
import os
import random
import time
from easing import easeInOutCubic, easeInCubic
from scrolling import Scroll
from fetch import AsyncFetch, HTTPException
from plugin_config import plugin_config
from qr_screen import draw_qr_screen

ROOT = '/lib/plugins/now_playing'
TOKENS = ROOT + '/spotify_tokens.json'
INDEX = ROOT + '/history.json'
HOST = 'i.scdn.co'
KEYS = ('access_token', 'refresh_token', 'client_id')


def read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(path, data):
    with open(path + '.part', 'w') as f:
        json.dump(data, f)
    os.rename(path + '.part', path)


def process_config(form):
    if 'refresh_token' in form:
        save(INDEX, [])
        save(TOKENS, {k: form[k] for k in KEYS})
    else:
        settings = dict(old)
        settings.update({k: form[k] for k in defaults if k in form})
        if 'show_track_title' in form:
            settings['show_track_title'] = True
        else:
            settings.pop('show_track_title', None)
        save(ROOT + '/config.json', settings)


def escape(value):
    return value.replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;').replace('>', '&gt;')


def _is_alnum(value):
    return bool(value) and all(('0' <= c <= '9') or ('A' <= c <= 'Z') or ('a' <= c <= 'z') for c in value)


def encode(value):
    return ''.join(c if _is_alnum(c) or c in '-._~' else '%%%02X' % ord(c) for c in value)


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def valid(key):
    return isinstance(key, str) and 0 < len(key) <= 96 and _is_alnum(key)


def photo(images):
    best = None
    score = 10000
    for entry in images or ():
        url = entry.get('url') or ''
        prefix = 'https://' + HOST + '/image/'
        key = url[len(prefix):]
        width = entry.get('width') or 300
        rank = width if width >= 128 else 2000 - width
        if url.startswith(prefix) and valid(key) and rank < score:
            best, score = key, rank
    return best


def media(item, kind):
    if kind == 'episode' and Settings.podcasts == 'yes':
        show = item.get('show') or {}
        key = photo(item.get('images')) or photo(show.get('images'))
        return 'p' + (''.join(c for c in (item.get('id') or '') if _is_alnum(c)) or key or ''), key, show.get('name', '')
    if kind == 'track':
        album = item.get('album') or {}
        key = photo(album.get('images'))
        artist = (item.get('artists') or [{}])[0]
        return 'a' + (''.join(c for c in (album.get('id') or '') if _is_alnum(c)) or key or ''), key, artist.get('name', '')
    return None, None, ''


defaults = dict(mode='gallery', interval=7, limit=100, order='recent', transition='instant',
                icon='yes', podcasts='yes', include_podcasts='no', show_track_title=True,
                title_layout='single', scroll_speed=30, album_art_dir=ROOT + '/albums')
cfg = plugin_config('now_playing', defaults)
old = read(ROOT + '/config.json') or {}
if 'mode' not in old and 'show_pause_screen' in old and old['show_pause_screen'] in (False, 'false', '0'):
    cfg['mode'] = 'last'
tokens = read(TOKENS) or {}


class Settings:
    mode = cfg['mode']
    interval = cfg['interval'] if cfg['interval'] in (5, 7, 15, 30) else 7
    limit = cfg['limit'] if cfg['limit'] in (10, 25, 50, 100) else 100
    order = cfg['order']
    transition = cfg['transition']
    icon = cfg['icon']
    podcasts = cfg['podcasts']
    include_podcasts = cfg['include_podcasts']
    show_title = cfg['show_track_title']
    title_layout = cfg['title_layout'] if cfg['title_layout'] in ('single', 'stacked') else 'single'
    scroll_speed = cfg['scroll_speed']
    album_art_dir = cfg['album_art_dir']
    safe_dir = escape(album_art_dir)
    client_id = escape(tokens.get('client_id', ''))


class Token:
    last_update = None


folder = Settings.album_art_dir.rstrip('/')
try:
    os.mkdir(folder)
except OSError:
    pass


def path(key):
    return folder + '/np-' + key + '.jpg'


def load(filename):
    try:
        return image.load(filename)
    except (OSError, ValueError, MemoryError):
        return None


history = []
records = read(INDEX)
if isinstance(records, list):
    for row in records[:100]:
        if isinstance(row, list) and len(row) == 2 and valid(row[0]) and valid(row[1]):
            history.append(row)
del records


def remember(identity, key):
    if not valid(identity) or history[:1] == [[identity, key]]:
        return
    rows = [[identity, key]] + [r for r in history if r[0] != identity]
    rows = rows[:100]
    save(INDEX, rows)
    keep = {r[1] for r in rows}
    for _, previous in history:
        if previous not in keep:
            remove(path(previous))
    history[:] = rows


# Only two display-sized frames survive decoding. Never cache the firmware screen.
front = image(128, 128)
back = image(128, 128)
front.pen = color.black
front.clear()
fade = None
shown = None
wanted = None
pending = None
caption = None
scroll = None
artist_text = ''
title_text = ''
artist_scroll = None
title_scroll = None
idle = False
queue = []
slide = None
hold = time.ticks_ms()
error = None


def paint(target, cover):
    target.pen = color.black
    target.clear()
    target.blit(cover, rect(0, 0, cover.width, cover.height), rect(1, 1, 126, 126))


def present(key, cover):
    global shown, error, fade, front, back
    if wanted and wanted[1] == key and not idle:
        front, back = back, front
        paint(front, cover)
        fade = time.ticks_ms() if shown else None
        shown = key
        error = None
        if wanted[0][0] == 'a' or Settings.include_podcasts == 'yes':
            remember(wanted[0], key)


def pause():
    global idle, wanted, slide, hold, queue, scroll, caption, shown, fade
    if idle:
        return
    if pending:
        art.reset()
        failed(art)
    idle = True
    fade = None
    wanted = scroll = caption = slide = None
    hold = time.ticks_add(time.ticks_ms(), -Settings.interval * 1000 if not shown else 0)
    queue = []
    if Settings.mode == 'classic':
        front.blur(1)
        shown = None


def gallery(now):
    global slide, front, back, shown, hold, queue, next_key
    if Settings.mode == 'gallery' and slide is None and time.ticks_diff(now, hold) >= Settings.interval * 1000:
        if not queue:
            for identity, key in history:
                if (identity[0] == 'a' or Settings.include_podcasts == 'yes') and key not in queue:
                    queue.append(key)
                    if len(queue) == Settings.limit:
                        break
            if Settings.order == 'shuffle':
                for i in range(len(queue) - 1, 0, -1):
                    j = random.randint(0, i)
                    queue[i], queue[j] = queue[j], queue[i]
        while queue and queue[0] == shown:
            queue.pop(0)
        while queue:
            next_key = queue.pop(0)
            cover = load(path(next_key))
            if cover:
                paint(back, cover)
                slide = time.ticks_ms()
                break
        if slide is None and not queue:
            hold = now
    if slide is not None:
        progress = max(0, time.ticks_diff(now, slide)) / 1500
        if progress >= 1 or not shown or Settings.transition != 'slide':
            front, back = back, front
            shown, slide, hold = next_key, None, now
        else:
            x = int(128 * easeInOutCubic(progress) + 0.5)
            screen.blit(front, vec2(-x, 0))
            screen.blit(back, vec2(128 - x, 0))
    if slide is None:
        screen.blit(front, vec2(0, 0))
    if Settings.mode == 'classic':
        label('Stopped/Paused')
    elif Settings.icon == 'yes':
        screen.pen = color.rgb(0, 0, 0, 120)
        _bubble(113, 111, 15, 17, round_top=True, round_bottom=True)
        screen.pen = color.white
        screen.rectangle(116, 114, 3, 11)
        screen.rectangle(122, 114, 3, 11)


player = AsyncFetch('api.spotify.com')
art = AsyncFetch(HOST)
auth = AsyncFetch('accounts.spotify.com')
authenticated = bool(tokens.get('refresh_token') and tokens.get('client_id'))


def refresh():
    data = 'grant_type=refresh_token&refresh_token=' + encode(tokens['refresh_token']) + '&client_id=' + encode(tokens['client_id'])
    auth.fetch('/api/token', data=data, headers={'Content-Type': 'application/x-www-form-urlencoded'}, method='POST', interval=1800)


@auth.on_complete
def authorized(fetch):
    data = fetch.to_json()
    if not data.get('access_token'):
        return
    tokens['access_token'] = data['access_token']
    tokens['refresh_token'] = data.get('refresh_token') or tokens['refresh_token']
    save(TOKENS, tokens)
    Token.last_update = time.ticks_ms()
    player.reset()
    player.fetch('/v1/me/player/currently-playing?additional_types=episode',
                 headers={'Authorization': 'Bearer ' + tokens['access_token']}, interval=5)
    refresh()


@auth.on_error
def denied(fetch):
    global authenticated
    if fetch.http_status == 400:
        authenticated = False
    return True


@player.on_error
def status(fetch):
    global error
    if fetch.http_status == 204:
        error = None
        pause()
    return True


@player.on_complete
def playback(fetch):
    global wanted, idle, slide, caption, scroll, artist_text, title_text, artist_scroll, title_scroll, pending, error, shown
    data = fetch.to_json()
    if not isinstance(data, dict) or 'is_playing' not in data:
        return
    if not data.get('is_playing'):
        error = None
        pause()
        return
    item = data.get('item') or {}
    identity, key, artist = media(item, data.get('currently_playing_type'))
    idle = False
    slide = None
    wanted = (identity, key)
    title = item.get('name') or ''
    text = title + (' - ' + artist if artist else '')
    if caption != text:
        caption = text
        artist_text = artist
        title_text = title
        if Settings.show_title and text:
            scroll = Scroll(text, target=screen, speed=Settings.scroll_speed, align='bottom')
            artist_scroll = Scroll(artist, target=screen, speed=Settings.scroll_speed, align='bottom') if artist else None
            title_scroll = Scroll(title, target=screen, speed=Settings.scroll_speed, align='bottom') if title else None
        else:
            scroll = artist_scroll = title_scroll = None
    if not key:
        if pending:
            art.reset()
            failed(art)
        front.pen = color.black
        front.clear()
        shown = None
        error = 'Podcast' if identity and identity[0] == 'p' else 'No artwork'
        return
    if shown == key:
        error = None
        if identity[0] == 'a' or Settings.include_podcasts == 'yes':
            remember(identity, key)
        return
    error = None
    if pending:
        if pending == key:
            return
        art.reset()
        failed(art)
    cover = load(path(key))
    if cover:
        present(key, cover)
    else:
        art.fetch('/image/' + key, file=path(key) + '.part')
        pending = key


@art.on_error
def failed(fetch):
    global pending
    if pending:
        remove(path(pending) + '.part')
    pending = None
    return True


@art.on_complete
def downloaded(fetch):
    global pending, error
    key = pending
    pending = None
    if not key:
        return
    temp = path(key) + '.part'
    try:
        if wanted and wanted[1] == key and not idle:
            os.rename(temp, path(key))
            cover = load(path(key))
            if cover:
                present(key, cover)
                if wanted[0][0] == 'p' and Settings.include_podcasts != 'yes' and not any(r[1] == key for r in history):
                    remove(path(key))
            else:
                remove(path(key))
                error = 'Art unavailable'
    finally:
        remove(temp)


def label(text):
    screen.font = font.sins
    w, h = screen.measure_text(text)
    screen.pen = color.black
    screen.rectangle(0, 63 - h // 2, 128, h + 2)
    screen.pen = color.white
    screen.text(text, vec2(64 - w // 2, 64 - h // 2))


if authenticated:
    refresh()


def _draw_combined_bubbles(boxes):
    # Scanline-union renderer: every pixel row [y, y+h) is drawn EXACTLY ONCE,
    # making alpha double-blending / dark seam interference mathematically impossible.
    rows = {}
    for x, y, w, h, rt, rb in boxes:
        if w <= 0 or h <= 0:
            continue
        rti = 2 if rt is True else (int(rt) if rt else 0)
        rbi = 2 if rb is True else (int(rb) if rb else 0)
        for dy in range(h):
            ry = y + dy
            if ry < 0 or ry >= 128:
                continue
            inset = 0
            if rti == 2:
                if dy == 0:
                    inset = 2
                elif dy == 1:
                    inset = 1
            elif rti == 1 and dy == 0:
                inset = 1
            if rbi == 2:
                if dy == h - 1:
                    inset = max(inset, 2)
                elif dy == h - 2:
                    inset = max(inset, 1)
            elif rbi == 1 and dy == h - 1:
                inset = max(inset, 1)
            rx0 = max(0, x + inset)
            rx1 = min(128, x + w - inset)
            if rx1 <= rx0:
                continue
            if ry in rows:
                p0, p1 = rows[ry]
                rows[ry] = (min(p0, rx0), max(p1, rx1))
            else:
                rows[ry] = (rx0, rx1)
    # 1px concave fillet expanded directly inside the seam row (still drawn ONCE)
    for ry in sorted(rows):
        x0, x1 = rows[ry]
        screen.rectangle(x0, ry, x1 - x0, 1)


def _bubble(x, y, w, h, round_top=True, round_bottom=True):
    _draw_combined_bubbles([(x, y, w, h, round_top, round_bottom)])


def update():
    global error, fade
    screen.alpha = 255
    screen.pen = color.black
    screen.clear()
    if not authenticated:
        draw_qr_screen('Now Playing', 'Setup needed', 'now_playing')
        return
    for request in (auth, player, art):
        try:
            request.update()
        except (HTTPException, OSError, ValueError, MemoryError, TypeError, AttributeError):
            if request is art:
                failed(art)
                if not idle:
                    error = 'Check storage'
    if error:
        label(error)
    elif idle:
        gallery(time.ticks_ms())
    else:
        if fade is not None:
            t = time.ticks_diff(time.ticks_ms(), fade) / 3000
            if t >= 1:
                fade = None
            else:
                screen.blit(back, vec2(0, 0))
                screen.alpha = int(255 * easeInCubic(max(0, t)))
        screen.blit(front, vec2(0, 0))
        screen.alpha = 255
        if Settings.show_title and (artist_text or title_text):
            if Settings.title_layout == 'stacked' and artist_text and title_text:
                screen.font = font.sins
                aw, afh = screen.measure_text(artist_text)
                tw, tfh = screen.measure_text(title_text)
                # Shift down 3px total + bring outer perimeter in 1px all around (still zero seam via scanline union)
                ah = max(9, afh - 1)
                th = max(9, tfh - 1)
                ty = 126 - th
                ay = ty - ah + 1
                boxes = []
                if aw <= 126:
                    ax = max(0, 64 - aw // 2 - 1)
                    abw = min(128 - ax, aw + 2)
                    boxes.append((ax, ay + 1, abw, ah - 1, True, False))
                elif artist_scroll:
                    boxes.append((0, ay + 1, 128, ah - 1, False, False))
                if tw <= 126:
                    tx = max(0, 64 - tw // 2 - 1)
                    tbw = min(128 - tx, tw + 2)
                    boxes.append((tx, ty + 1, tbw, th, True, True))
                    # 1px concave fillet added as a union box on the bottom row of artist
                    if aw <= 126 and tx < ax:
                        boxes.append((ax - 1, ty, abw + 2, 1, False, False))
                elif title_scroll:
                    boxes.append((0, ty + 1, 128, th, True, True))
                screen.pen = color.rgb(0, 0, 0, 120)
                _draw_combined_bubbles(boxes)
                if aw <= 126:
                    screen.pen = color.rgb(210, 210, 210)
                    screen.text(artist_text, vec2(64 - aw // 2, ay))
                elif artist_scroll:
                    screen.pen = color.rgb(210, 210, 210)
                    artist_scroll.target = screen
                    artist_scroll.render(vec2(0, ay - 118))
                    artist_scroll.update()
                if tw <= 126:
                    screen.pen = color.white
                    screen.text(title_text, vec2(64 - tw // 2, ty))
                elif title_scroll:
                    screen.pen = color.white
                    title_scroll.target = screen
                    title_scroll.render(vec2(0, ty - 118))
                    title_scroll.update()
            elif scroll:
                screen.font = font.sins
                _, sfh = screen.measure_text(caption or '')
                sh = max(9, sfh - 1)
                sy = 126 - sh
                screen.pen = color.rgb(0, 0, 0, 115)
                _draw_combined_bubbles([(0, sy, 128, sh, True, True)])
                screen.pen = color.white
                scroll.target = screen
                scroll.render(vec2(0, sy - 118))
                scroll.update()