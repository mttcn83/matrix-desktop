"""Small, scalable paper glyphs shared across the file grid and list."""
from functools import lru_cache

from gi.repository import Gio, GLib

BADGES = {
    'archive': 'package-x-generic', 'archives': 'package-x-generic',
    'projects': 'utilities-terminal', 'code': 'utilities-terminal',
    'favorites': 'starred', 'public': 'folder-publicshare',
    'templates': 'edit-copy', 'saved games': 'applications-games',
}

# Templates contain only trusted constants. No user filenames enter SVG markup.
_MARK = {
    'text': 'M29 38h27M29 45h30M29 52h25M29 59h17',
    'sheet': 'M29 37h30v23H29zM29 45h30M29 53h30M39 37v23M49 37v23',
    'video': 'M36 35l21 14-21 14z',
    'image': 'M26 60l11-15 7 9 6-7 11 13zM49 39a3 3 0 1 0 0-.1',
    'audio': 'M27 48v3M33 43v12M39 37v24M45 41v16M51 44v10M57 40v18M63 47v4',
    'archive': 'M42 17h3M45 22h3M42 27h3M45 32h3M42 37h3M45 42h3M40 48h9l2 13H38z',
    'code': 'M34 40l-9 9 9 9M54 40l9 9-9 9M48 36l-8 26',
    'pdf': 'M28 58V41h6q6 0 6 5t-6 5h-6M45 41v17q9 0 9-8t-9-9M59 58V41h7M59 49h5',
}


@lru_cache(maxsize=len(_MARK))
def _page(kind):
    ink = '#b43228' if kind == 'pdf' else '#464644'
    width = 2.6 if kind in ('sheet', 'pdf') else 3.6
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="88" height="88" viewBox="0 0 88 88">
    <defs><linearGradient id="paper" x2="0" y2="1">
      <stop stop-color="#fdfbf5"/><stop offset="1" stop-color="#d9d8d4"/>
    </linearGradient></defs>
    <path d="M17 17Q17 11 23 11H53L71 29V71Q71 77 65 77H23Q17 77 17 71Z" fill="url(#paper)"/>
    <path d="M53 11V24Q53 29 58 29H71Z" fill="#979693"/>
    <path d="{_MARK[kind]}" fill="none" stroke="{ink}" stroke-linecap="round"
       stroke-linejoin="round" stroke-width="{width}"/>
    </svg>"""
    return Gio.BytesIcon.new(GLib.Bytes.new(svg.encode()))


def document_icon(name):
    mime = Gio.content_type_guess(name, None)[0]
    suffix = name.rpartition('.')[2].casefold()
    if suffix in ('zip', '7z', 'tar', 'gz', 'xz', 'zst', 'rar', 'bz2'):
        return _page('archive')
    if suffix in ('csv', 'xls', 'xlsx', 'ods', 'tsv'):
        return _page('sheet')
    if suffix in ('py', 'js', 'ts', 'rs', 'cpp', 'c', 'json', 'html', 'sh', 'go', 'css', 'xml'):
        return _page('code')
    if mime == 'application/pdf':
        return _page('pdf')
    family = mime.partition('/')[0]
    if family in ('image', 'text', 'audio', 'video'):
        return _page(family)
    return Gio.content_type_get_icon(mime)
