"""Two paginated agenda views for the 128x128 display."""

import time

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
ROWS = 3

BACKGROUND = color.rgb(0, 0, 0)
PANEL = color.rgb(14, 24, 32)
TEXT = color.rgb(238, 247, 245)
MUTED = color.rgb(160, 190, 201)
ACCENTS = (color.rgb(112, 237, 200), color.rgb(255, 192, 116))
DIVIDER = color.rgb(34, 53, 64)


def _date_label(value):
    _, month, day, _, _, _, weekday = time.gmtime(value)[:7]
    return "%s %s %d" % (WEEKDAYS[weekday], MONTHS[month - 1], day)


def _clock(value):
    hour, minute = time.gmtime(value)[3:5]
    return "%d:%02d %s" % (hour % 12 or 12, minute, "AM" if hour < 12 else "PM")


def _event_label(row, day, is_today):
    start, _, all_day, _ = row
    when = "All day" if all_day else ("Continues" if start < day else _clock(start))
    if not is_today:
        when = "%s %d  %s" % (WEEKDAYS[time.gmtime(start)[6]], time.gmtime(start)[2], when)
    return when


def make_pages(day, today, upcoming, upcoming_days):
    heading = "Tomorrow" if upcoming_days == 1 else "Next %d days" % upcoming_days
    groups = []
    for view, rows in enumerate((today, upcoming)):
        groups.append([
            (view, _date_label(day) if view == 0 else heading,
             [(_event_label(row, day, view == 0), row[3]) for row in rows[start:start + ROWS]])
            for start in range(0, max(1, len(rows)), ROWS)
        ])
    pages = []
    for index in range(max(len(groups[0]), len(groups[1]))):
        for group in groups:
            if index < len(group):
                pages.append(group[index])
    return pages


def _print(target, label, x, y, font, pen, max_width=114):
    target.font = font
    target.pen = pen
    # The firmware bitmap measurement can omit non-ASCII glyphs.
    measured = "".join(char if ord(char) < 128 else "WW" for char in label)
    if target.measure_text(measured, 1)[0] > max_width:
        low, high = 0, len(label)
        while low < high:
            middle = (low + high + 1) // 2
            prefix = "".join(char if ord(char) < 128 else "WW" for char in label[:middle])
            if target.measure_text(prefix + "...", 1)[0] <= max_width:
                low = middle
            else:
                high = middle - 1
        label = label[:low].rstrip() + "..."
    target.text(label, vec2(x, y), 1)


def draw(target, pages, index, status, message, offset=(0, 0), name=""):
    dx, dy = offset

    def rect(x, y, width, height, pen):
        target.pen = pen
        target.rectangle(x + dx, y + dy, width, height)

    def text(label, x, y, font, pen, width=114):
        _print(target, label, x + dx, y + dy, font, pen, width)

    view, date, rows = pages[index][:3]
    accent = ACCENTS[view]
    target.pen = BACKGROUND
    target.clear()
    rect(7, 3, 27, 1, accent)
    text("TODAY" if view == 0 else "UPCOMING", 7, 7, rom_font.holotype, accent)
    text(date, 8, 22, rom_font.match, MUTED)

    if message or not rows:
        rect(6, 36, 116, 68, PANEL)
        heading = message or ("Nothing today" if view == 0 else "No events ahead")
        text(heading, 12, 56, rom_font.nope, TEXT, 104)
        if message in ("Set a feed URL", "Check feed URL"):
            text("Plugin settings", 12, 73, rom_font.match, MUTED, 104)
    else:
        for row, (when, title) in enumerate(rows):
            y = 35 + row * 25
            rect(4, y, 120, 23, PANEL)
            rect(7, y + 5, 2, 2, accent)
            text(when, 13, y + 1, rom_font.teatime, accent, 108)
            text(title, 7, y + 10, rom_font.nope, TEXT, 114)

    rect(7, 111, 114, 1, DIVIDER)
    if len(pages) == 2:
        left = 108
        for page in range(2):
            rect(left + page * 8, 118, 5, 3, accent if page == index else DIVIDER)
    else:
        page = "%d/%d" % (index + 1, len(pages))
        target.font = rom_font.teatime
        left = 120 - int(target.measure_text(page, 1)[0])
        text(page, left, 114, rom_font.teatime, MUTED, 55)
    if name:
        text(name, 8, 114, rom_font.teatime, accent, left - 13)
        if status:
            rect(115, 5, 3, 3, MUTED if status == "DEMO" else ACCENTS[1])
    elif status:
        text(status, 8, 114, rom_font.teatime, MUTED, 82)
