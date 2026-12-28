#!/usr/bin/python3
"""Resolve one Matrix lyrics request. No player access, audio, tokens or disk cache."""

from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


MAX_TEXT = 256 * 1024
MAX_RECORDS = 1200
MAX_RESPONSE = 1024 * 1024
STAMP = re.compile(r'\[(\d{1,3}):([0-5]?\d)(?:[.,:](\d{1,3}))?\]\s*')
WORD = re.compile(r'<\d{1,3}:[0-5]?\d(?:[.,:]\d{1,3})?>')
TAG = re.compile(r'\[(?:ti|ar|al|by|au|length|offset|re|ve|tool|id):.*\]', re.I)
OFFSET = re.compile(r'\[offset:\s*([+-]?\d{1,8})\s*\]', re.I)
CONTROLS = re.compile(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]')
LOCATION = re.compile(r'^(?:/|~/|[a-z]:[\\/])|(?:[a-z]+://|www\.|\bfile:/)', re.I)


def response(status, source='', lines=None):
    return {'status': status, 'source': source, 'lines': lines or [],
            'synced': bool(lines and lines[0]['time'] is not None)}


def clean(value):
    return ' '.join(CONTROLS.sub(' ', value).split()) if isinstance(value, str) else ''


def parse(value, source):
    """Preserve timed silences and repeats. Enhanced LRC word marks become line cues."""
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        return None
    cues, plain, offset = [], [], 0
    words = []
    for raw in value.lstrip('\ufeff').splitlines():
        line = raw.strip()
        shift = OFFSET.fullmatch(line)
        if shift:
            offset = int(shift[1])
        if not line or TAG.fullmatch(line):
            continue
        times = []
        pos = 0
        while stamp := STAMP.match(line, pos):
            fraction = int((stamp[3] or '').ljust(3, '0'))
            times.append((60 * int(stamp[1]) + int(stamp[2])) * 1000 + fraction)
            pos = stamp.end()
        text = clean(WORD.sub('', line[pos:]))[:512]
        # Capture written order before sorting or merging LRC timestamps.
        if text:
            words.append(text)
        if times:
            cues.extend((t, text) for t in times)
        elif text:
            plain.append({'time': None, 'text': text})
        if len(cues) + len(plain) > MAX_RECORDS:
            return None
    if not any(text for _, text in cues):
        return response('ok', source, plain) if plain else None

    # A positive file offset advances the text. Apply once to the entire file,
    # even when the model writes its metadata after the cues.
    lines = []
    for t, text in sorted(cues, key=lambda pair: pair[0]):
        t = max(0, t - offset)
        if lines and lines[-1]['time'] == t:
            previous = lines[-1]['text']
            if text and previous != text:
                lines[-1]['text'] = ' / '.join(filter(None, (previous, text)))[:512]
        else:
            lines.append({'time': t, 'text': text})
    return dict(response('ok', source, lines), words=words)


def local(name):
    if (not isinstance(name, str) or name in ('', '.', '..') or '/' in name
            or CONTROLS.search(name) or len(name.encode()) > 251):
        return None
    data = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
    folder = data / 'tubes-matrix' / 'lyrics'
    invalid = False
    for suffix in ('.lrc', '.txt'):
        try:
            # A media player supplies the name. Never follow a file symlink
            # or block waiting for a FIFO to open.
            fd = os.open(folder / (name + suffix), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                info = os.fstat(fd)
                if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_TEXT:
                    result = parse(os.read(fd, MAX_TEXT + 1).decode('utf-8-sig'), 'Local')
                    if result:
                        return result
            finally:
                os.close(fd)
            invalid = True
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            invalid = True
    return response('invalid', 'Local') if invalid else None


def key(value):
    # Keep edition qualifiers (live, remix, acoustic, etc.) in the match.
    return ''.join(c for c in unicodedata.normalize('NFKC', clean(value)).casefold()
                   if c.isalnum())


def metadata(request):
    title, artist, album = [clean(request.get(k))[:240] for k in ('title', 'artist', 'album')]
    artist = re.sub(r'(?: - Topic|VEVO)$', '', artist, flags=re.I).strip()
    title = re.sub(r'\s+[-|]\s*YouTube(?: Music)?$', '', title, flags=re.I).strip()
    video = re.compile(r'\s*[\[(](?:official )?(?:music video|video|audio|lyrics?|'
                       r'lyrics? video|visuali[sz]er|HD|4K)[\])]$', re.I)
    while video.search(title):
        title = video.sub('', title).strip()
    pair = re.split(r'\s+[-–—]\s+', title, maxsplit=1)
    channel = re.sub(r' Official$', '', artist, flags=re.I)
    if len(pair) == 2 and (not artist or key(pair[0]) in (key(artist), key(channel))):
        artist, title = pair
    return title, artist, album


class FixedHost(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # Do not follow unexpected redirects with track metadata.
        return None


def retry_after(headers):
    value = (headers or {}).get('Retry-After', '').strip()
    try:
        delay = int(value) if value.isdigit() else int(parsedate_to_datetime(value).timestamp() - time.time()) + 1
        return max(1, min(delay, 86400))
    except (ValueError, OverflowError, OSError):
        return 60


def fetch(url, timeout_seconds=3):
    req = Request(url, headers={'User-Agent': 'Matrix-Tubes/10 (GNOME Shell; tubes@local)',
                                'Accept': 'application/json'})
    try:
        with build_opener(FixedHost()).open(req, timeout=timeout_seconds) as reply:
            body = reply.read(MAX_RESPONSE + 1)
            if len(body) <= MAX_RESPONSE:
                return 'ok', json.loads(body)
            return 'invalid', None
    except HTTPError as error:
        with error:
            if error.code == 429:
                return 'limited', retry_after(error.headers)
            if error.code in (400, 404):
                return 'missing', None
            return 'offline', None
    except (OSError, HTTPException):
        return 'offline', None
    except (ValueError, RecursionError):
        return 'invalid', None


def seconds(value):
    return value if type(value) in (int, float) and 0 < value < 86400 else 0


def text_only(result):
    """Keep the words for reading or acoustic matching without borrowed cues."""
    if result and 'relative' in result:
        return response('ok', result['source'], result['lines'])
    if not result or not result['synced']:
        return result
    return response('ok', result['source'], [{'text': s, 'time': None} for s in result['words']])


def relative_lines(result, length, duration):
    """Keep reference spacing separate until playback confirms an alignment."""
    # Use the sorted LRC lines directly. Plain text can group repeats or omit
    # sections, which would misalign its indices with the reference timeline.
    cues = [line for line in result['lines'] if line['text']]
    if len(cues) < 2 or cues[-1]['time'] > (length + 1) * 1000:
        return text_only(result)
    lines = [{'text': line['text'], 'time': None} for line in cues]
    return dict(response('ok', result['source'], lines),
                extraMs=max(0, round((duration - length) * 1000)),
                relative=[line['time'] for line in cues])


def cue_distance(a, b):
    """Compare the ordered words and starts, ignoring empty LRC markers."""
    i = j = count = error = 0
    while i < len(a) and j < len(b):
        ta, word_a = a[i]
        tb, word_b = b[j]
        if abs(ta - tb) <= 220 and word_a == word_b:
            error += abs(ta - tb)
            i += 1
            j += 1
            count += 1
        elif ta < tb:
            i += 1
        else:
            j += 1
    size = max(len(a), len(b))
    if count * 10 < 9 * size:
        return None
    return (error + 220 * (size - count)) / size


def shared_timing(candidates):
    """Keep one real timeline when independent release labels agree closely."""
    albums = {}
    for album, result in candidates:
        cues = [(line['time'], key(line['text'])) for line in result['lines'] if line['text']]
        if len({text for _, text in cues if text}) < 4:
            continue
        # Repeated uploads for one album get at most one vote.
        if album not in albums:
            albums[album] = (cues, result)
        elif albums[album]:
            if cue_distance(cues, albums[album][0]) is None:
                albums[album] = None
            elif cues < albums[album][0]:
                albums[album] = (cues, result)
    if len(albums) < 2:
        return None
    # Prefer the actual recording closest to the others. The API can
    # reorder results, so settle remaining ties by a stable album key.
    best, rank = None, (0, 0)
    for album in sorted(albums):
        item = albums[album]
        if item is None:
            continue
        distances = [cue_distance(item[0], row[0]) for row in albums.values() if row]
        matches = [d for d in distances if d is not None]
        score = (len(matches), -sum(matches))
        if score > rank and len(matches) * 2 > len(albums):
            best, rank = item[1], score
    return best


def matching(records, title, artist, album, duration, *, relative=False):
    """Rank recordings before checking whether the best one supplies cues."""
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        return None
    best, score, ambiguous = None, None, False
    releases = []
    target_album = key(album)
    for row in records[:50]:
        if not isinstance(row, dict) or key(row.get('artistName')) != key(artist):
            continue
        if key(row.get('trackName') or row.get('name')) != key(title):
            continue
        length = seconds(row.get('duration'))
        delta = round(abs(length - duration), 3) if duration else 0
        same_album = bool(target_album and target_album == key(row.get('albumName')))
        candidate = (relative is True and (not album or same_album)
                     and 1 < delta <= min(30, duration * .2))
        if duration and (not length or (delta > 2 and not candidate)):
            continue
        # The catalogue can round durations to whole seconds. Keep the wider
        # two-second window for text, but require a close match for timing.
        trusted = duration and delta <= 1 and (not album or same_album)
        if row.get('instrumental') is True:
            if not trusted:
                continue
            result = response('instrumental', 'LRCLIB')
        else:
            plain = parse(row.get('plainLyrics'), 'LRCLIB')
            timed = parse(row.get('syncedLyrics'), 'LRCLIB')
            result = timed or plain
            if result and plain and result is not plain:
                # Plain text can expand repeats that share one LRC source line.
                result['words'] = plain.get('words') or [line['text'] for line in plain['lines']]
            if (relative is True and duration and delta <= 1 and timed and timed['synced']
                    and timed['lines'][-1]['time'] <= (duration + 1) * 1000):
                label = key(row.get('albumName'))
                if label and label != 'null':
                    releases.append((label, timed, delta))
            if candidate and timed and timed['synced']:
                result = relative_lines(timed, length, duration)
            elif result and result['synced'] and (not trusted or
                    result['lines'][-1]['time'] > (duration + 1) * 1000):
                result = text_only(result)
        if result:
            rank = (same_album, -delta)
            if score is None or rank > score:
                best, score, ambiguous = result, rank, False
            elif rank == score:
                # Two equally plausible timelines must not be resolved by
                # whichever search result happened to arrive first.
                if (best['status'] != result['status'] or
                        (('relative' in best or 'relative' in result) and best != result) or
                        (best['synced'] and result['synced'] and best['lines'] != result['lines'])):
                    ambiguous = True
                if not best['synced'] and (result['synced'] or best['status'] == 'instrumental'):
                    best = result
    # A browser may omit the album or identify a playlist instead. Retain
    # timing only with corroboration at the closest duration. Never promote
    # a different pressing over an explicit matching album or instrumental.
    if (score and not score[0] and (ambiguous or not best['synced'])
            and best['status'] == 'ok' and len(releases) >= 2):
        shared = shared_timing((label, timed) for label, timed, delta in releases if delta == -score[1])
        if shared:
            return shared
    return text_only(best) if ambiguous else best


def lookup(request):
    result = local(request.get('localName'))
    if result:
        return result
    if request.get('online') is not True:
        return response('local-only')
    title, artist, album = metadata(request)
    duration = seconds(request.get('duration'))
    relative = request.get('relative') is True
    if (any(LOCATION.search(value) for value in (artist, title, album))
            or not key(artist) or not key(title) or title in ('Media', 'Unknown Title')
            or artist.casefold() in ('unknown', 'unknown artist')):
        return response('metadata')

    # https://lrclib.net/docs.txt — exact signature first when supplied.
    params = {'track_name': title, 'artist_name': artist}
    exact_rows = []
    if album and 1 <= duration <= 3600:
        exact = dict(params, album_name=album, duration=round(duration))
        status, data = fetch('https://lrclib.net/api/get?' + urlencode(exact))
        if isinstance(data, dict):
            exact_rows.append(data)
        result = matching(exact_rows, title, artist, album, duration, relative=relative)
        if (result and (result['synced'] or result['status'] == 'instrumental')
                and abs(seconds(data.get('duration')) - duration) <= .5):
            return result
    else:
        status = 'missing'
    if status in ('missing', 'ok'):
        status, data = fetch('https://lrclib.net/api/search?' + urlencode(params))
        if status == 'ok':
            # Compare both responses together so a different pressing with
            # timestamps cannot displace a closer, plain-text match.
            rows = data[:50] if isinstance(data, list) else [data]
            result = matching(exact_rows + rows, title, artist, album, duration, relative=relative)
        if result:
            if status == 'limited':
                result['retryAfter'] = data
            return result

    # https://github.com/NTag/lyrics.ovh — no timing metadata on this endpoint.
    delay = data if status == 'limited' else 0
    suffix = quote(artist, safe='') + '/' + quote(title, safe='')
    # A cache miss on this service can take over five seconds before the
    # server responds. Leave time for a definitive 404 as well as a hit.
    fallback, data = fetch('https://api.lyrics.ovh/v1/' + suffix, timeout_seconds=7)
    if fallback == 'limited':
        delay = max(delay, data)
    if isinstance(data, dict):
        result = text_only(parse(data.get('lyrics'), 'lyrics.ovh'))
    if not result:
        errors = [s for s in ('limited', 'offline', 'invalid') if s in (status, fallback)]
        result = response(errors[0] if errors else 'missing')
    if delay:
        result['retryAfter'] = delay
    return result


class Deadline(Exception):
    """Separate the whole worker's deadline from a single socket timeout."""


def timeout(*_):
    raise Deadline()


def main():
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(14)
    try:
        request = json.loads(sys.stdin.buffer.read(16384))
        result = lookup(request) if isinstance(request, dict) else response('invalid')
    except Deadline:
        result = response('offline')
    except (ValueError, RecursionError):
        result = response('invalid')
    finally:
        signal.alarm(0)
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
