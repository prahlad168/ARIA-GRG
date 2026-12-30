"""One source-backed daily briefing for startup, scheduler, desktop and phone.

The text is composed from observed data, without a model inventing plans or
headlines. Sources run concurrently, each under its own deadline;
missing sources are reported separately from sources that returned
an empty result.

The spoken composition follows Mark-LVI's morning briefing (Alek's
call, 2026-10-27 — 'that briefing is still better'): 'You've got:
Dentist (3 PM to 4 PM).' for the calendar, 'On email: N unread —
notable: Sender regarding 'Subject'' for the inbox (automated
senders counted, never named; Google's own security alerts
skipped), 'In Dundalk it's 61 degrees and clear, with a high of…'
for the weather.

The news (Alek, 2026-10-27 — full National/World/Tech sections
'like yours' plus the hybrid): the Briefing tab carries full
Local / National / World / Tech sections, three headlines each,
and the greeting speaks a condensed set of categorized beats —
'Locally: …', 'Nationally: …', 'Around the world: …', 'In
tech: …', two headlines per beat. National/World/Tech are built
from aria/news_feed.py's section feeds — the same source the
News tab renders — so what she says is what the tab shows. (His
saved world topics, when set, still merge into World as a
supplement.) Local stays the city search feed.
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Optional

_LAST = None
_CACHE_LOCK = threading.Lock()
_BUILD_LOCK = threading.Lock()
_NORMALIZATION_GENERATION = 0
_NORMALIZATION_LOCK = threading.Lock()
_NORMALIZATION_PENDING = False
_TITLES = {'schedule': 'Jadwal hari ini', 'email': 'Email penting',
           'weather': 'Cuaca lokal', 'local_news': 'Berita lokal',
           'national_news': 'Berita nasional', 'world_news': 'Berita dunia',
           'tech_news': 'Berita teknologi'}
# The news keys in briefing order, with their spoken beat labels
# and the adjective their empty note uses.
_NEWS_KEYS = ('local_news', 'national_news', 'world_news', 'tech_news')
_NEWS_BEATS = {'local_news': 'Mendirang', 'national_news': 'Secara nasional',
               'world_news': 'Dari seluruh dunia', 'tech_news': 'Di bidang teknologi'}
_NEWS_ADJ = {'local_news': 'lokal', 'national_news': 'nasional',
             'world_news': 'dunia', 'tech_news': 'teknologi'}
# Per-section bounds, Mark-LVI style: sections run concurrently and
# each is abandoned at its OWN bound (a slow inbox no longer shares
# one deadline with everything else), landing its timeout note in
# the greeting instead of stalling or vanishing.
_SECTION_TIMEOUTS = {'schedule': 8.0, 'email': 12.0, 'weather': 10.0,
                     'local_news': 10.0, 'national_news': 10.0,
                     'world_news': 10.0, 'tech_news': 10.0}
_TIMEOUT_NOTES = {
    'schedule': "Kalender Anda sedang lama untuk diperiksa, jadi saya lewati saat ini.",
    'email': "Email Anda sedang lama untuk diperiksa, jadi saya lewati saat ini.",
    'weather': "Cuaca sedang lama untuk dimuat, jadi saya lewati saat ini.",
    'local_news': "Berita sedang lama untuk dimuat, jadi saya lewati saat ini.",
    'national_news': "Berita sedang lama untuk dimuat, jadi saya lewati saat ini.",
    'world_news': "Berita sedang lama untuk dimuat, jadi saya lewati saat ini.",
    'tech_news': "Berita sedang lama untuk dimuat, jadi saya lewati saat ini.",
}


def section(text, status='ok', sources=None):
    return {'text': text, 'status': status, 'sources': sources or []}


def _get(url, timeout=7):
    req = urllib.request.Request(url, headers={'User-Agent': 'ARIA-Agent/1.0 daily briefing'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read(2_000_000)


_INDONESIA_DAYS = {'Monday': 'Senin', 'Tuesday': 'Selasa', 'Wednesday': 'Rabu',
                   'Thursday': 'Kamis', 'Friday': 'Jumat', 'Saturday': 'Sabtu',
                   'Sunday': 'Minggu'}
_INDONESIA_MONTHS = {'January': 'Januari', 'February': 'Februari',
                    'March': 'Maret', 'April': 'April', 'May': 'Mei',
                    'June': 'Juni', 'July': 'Juli', 'August': 'Agustus',
                    'September': 'September', 'October': 'Oktober',
                    'November': 'November', 'December': 'Desember'}


def _indonesian_date(now):
    """Date in Indonesian: 'Selasa, Oktober 27'."""
    day_name = _INDONESIA_DAYS.get(now.strftime('%A'), now.strftime('%A'))
    month_name = _INDONESIA_MONTHS.get(now.strftime('%B'), now.strftime('%B'))
    return f"{day_name}, {now.day} {month_name} {now.year}"


def _time(dt):
    return f"{dt.hour % 12 or 12}" + (f":{dt.minute:02d}" if dt.minute else '') + (' PM' if dt.hour >= 12 else ' AM')


def calendar_section(now):
    from aria import config, scheduler
    from aria.ical import fetch_ical, parse_ical, upcoming
    url = (config.key_get('ICAL_URL')[0] or '').strip()
    if not url or url == 'INSERT':
        saved = [row for row in scheduler._load_schedule() if row.get('date') == now.strftime('%Y-%m-%d')]
        if saved:
            return section('Kalender Anda belum terhubung. Jadwal tersimpan hari ini: ' + scheduler._entries_line(saved) + '.', 'partial')
        return section("Kalender Anda belum terhubung.", 'unconfigured')
    events = upcoming(parse_ical(fetch_ical(url, timeout=7)), days=2, now=now)
    today = now.date(); tomorrow = today + timedelta(days=1)
    def describe(event):
        # Mark-LVI spoken form: 'Dentist (3 PM to 4 PM)' — the time
        # rides in parentheses instead of a 'from X to Y' clause.
        if event['all_day']:
            return event['summary']
        if event['start'].date() < today:
            return f"{event['summary']} (sampai {_time(event['end'])})"
        return f"{event['summary']} ({_time(event['start'])} sampai {_time(event['end'])})"
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    todays = [e for e in events if e['start'] < day_start + timedelta(days=1) and e['end'] > day_start]
    tomorrows = [e for e in events if e['start'].date() == tomorrow]
    if todays:
        text = "Anda punya: " + ', '.join(describe(e) for e in todays[:6]) + '.'
        if len(todays) > 6:
            text += f' Plus {len(todays) - 6} lagi.'
    else:
        text = ' Tidak ada jadwal hari ini.'
    if tomorrows:
        text += ' Besok: ' + ', '.join(describe(e) for e in tomorrows[:2]) + '.'
    # Never put the secret iCal URL into the briefing or its sources.
    return section(text)


def email_priority(row):
    """Conservative header-only ranking, never a claim about unread body text."""
    subject = row.get('subject', '').casefold()
    sender = row.get('address', '').casefold()
    if re.search(r'\b(declined|low balance|security alert|suspicious|fraud|overdue|past due|action required|interview|application update|appointment|rescheduled|cancelled|canceled|payment failed)\b', subject):
        return 3
    if re.search(r'\b(sale|discount|coupon|newsletter|digest|trending|reward|points|just posted|job alert|job openings|terms of use|policies)\b', subject) or re.search(r'jobalert|linkedin|subscribe|marketing|newsletter', sender):
        return 0
    if re.search(r'no.?reply|donotreply|notification|updates', sender):
        return 0
    return 1  # Possible personal mail; explicitly labelled for review below.


def email_section(now):
    """Mark-LVI spoken form over this build's mailview rows:
    'Di email: N tidak dibaca — menonjol: Pengirim mengenai 'Subjek'; …'
    with this build's noise filter kept (automated senders never
    get named) and LVI's own rules on top: Google's security alerts
    are skipped, an all-automated sample is said to be one, and an
    empty inbox is 'Inbox bersih.' — a claim only made when the
    unread count actually is zero."""
    from aria.mailview import fetch_messages
    result = fetch_messages(limit=30)
    if not result.get('ok'):
        error = result.get('error', '')
        if "isn't set up" in error or 'not connected' in error:
            return section('Email belum terhubung.', 'unconfigured')
        return section("Saya belum bisa memeriksa email Anda saat ini.", 'unavailable')
    count = result.get('unread_total')
    if count == 0:
        return section('Inbox bersih.')
    sample = []
    for row in result['messages']:
        if not row.get('unread'):
            continue
        try:
            stamp = datetime.fromisoformat(row['date'])
            stamp = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp
            age = now.astimezone(timezone.utc) - stamp.astimezone(timezone.utc)
        except (KeyError, ValueError, TypeError):
            continue
        if timedelta(0) <= age <= timedelta(hours=48):
            sample.append(row)
    sample.sort(key=lambda row: row.get('date', ''), reverse=True)
    sample = sample[:10]
    notable = []
    for row in sample:
        if not email_priority(row):
            continue                    # automated: counted, never named
        sender = str(row.get('sender', '')).strip().strip('"')
        subject = str(row.get('subject', '')).strip()
        if 'security alert' in subject.casefold() and 'google' in (sender + ' ' + str(row.get('address', ''))).casefold():
            continue                    # LVI: Google's own alerts are noise
        notable.append((sender, subject))
    # LVI names the first actionable unread in INBOX (recency)
    # order. This build used to re-sort by its priority regex,
    # which is exactly what headlined 'Declined transaction'
    # notices over personal mail in the greeting Alek rejected —
    # the regex now only decides automated-or-not, never order.
    head = f'Di email: {count} tidak dibaca' if isinstance(count, int) else 'Di email'
    if notable:
        named = '; '.join(f"{sender} mengenai '{subject}'" for sender, subject in notable[:2])
        rest = f' dan {len(notable) - 2} lain(lain)' if len(notable) > 2 else ''
        return section(f'{head} — menonjol: {named}{rest}.')
    if sample:
        return section(f'{head}, sebagian besar alert otomatis.')
    return section(head + '.')


def weather_section(city):
    data = json.loads(_get('https://wttr.in/' + urllib.parse.quote(city) + '?format=j1'))
    cur = data['current_condition'][0]; today = data['weather'][0]
    name = city.split(',')[0]
    desc = (cur.get('weatherDesc') or [{}])[0].get('value', '').strip()
    cond = f' dan {desc}' if desc else ''
    def _c(f):
        try:
            return round((float(f) - 32) * 5 / 9)
        except (TypeError, ValueError):
            return f
    return section(f"Di {name} suhu {_c(cur['temp_F'])} derajat Celsius{cond}, dengan puncak {_c(today['maxtempF'])} dan minimum {_c(today['mintempF'])}.",
                   sources=[{'title': 'Cuaca', 'url': 'https://wttr.in/' + urllib.parse.quote(city)}])


_STOPWORDS = frozenset(
    'the a an and or of to in on for after at by with from as is are was were '
    'be been it its this that before over under new says say said'.split())
_WIRE_PREFIX = re.compile(
    r'^(Insight|Analysis|Live|Exclusive|Opinion|Review|Watch|Video|'
    r'Photos|Explainer|Interview):\s+')


def _content_words(title):
    """The words that identify a story: casefolded, punctuation
    stripped, stopwords out. Two outlets phrase the same story
    differently ('Baltimore County florist to close after 115
    years' vs 'Longtime Floral Shop To Close In Baltimore County
    After 115 Years' — Alek's 2026-10-27 greeting carried BOTH);
    the raw-word Jaccard misses pairs like that, content words
    catch them."""
    words = re.sub(r'[^\w]+', ' ', str(title).casefold()).split()
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def _same_story(a, b):
    """True when two content-word sets describe one story:
    Jaccard >= .45, or the smaller set mostly contained in the
    larger (>= .75)."""
    if not a or not b:
        return False
    inter = len(a & b)
    if inter / len(a | b) >= .45:
        return True
    return inter / min(len(a), len(b)) >= .75


def _clean_title(title):
    """A headline as a headline: no wire section prefix, no
    publisher tail. Shared by the RSS parser and the News tab's
    section items (which arrive pre-parsed)."""
    title = ' '.join(str(title or '').split())
    # Wire copy carries its section as a prefix ('Insight:
    # Fashion's AI era...' — Reuters, in Alek's 2026-10-27
    # greeting). The label is not part of the headline.
    title = _WIRE_PREFIX.sub('', title)
    # Google News titles arrive as 'Headline - Publisher'
    # ('… - WBAL-TV', '… - Reuters'). Alek (2026-10-27):
    # headlines only, no source names in the briefing. Strip
    # the LAST ' - ' tail only when it is short and
    # sentence-free, so a dash inside a real headline survives.
    if ' - ' in title:
        head, _, tail = title.rpartition(' - ')
        if (head and '.' not in tail and len(tail.split()) <= 6
                and (tail[0].isupper() or tail.isupper())):
            title = head
    return title


def parse_headlines(xml, now, limit=3):
    root = ET.fromstring(xml)
    results = []; seen = set()
    for item in root.findall('.//item'):
        title = _clean_title(item.findtext('title') or '')
        link = (item.findtext('link') or '').strip()
        try:
            published = parsedate_to_datetime(item.findtext('pubDate') or '')
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            age = now.astimezone(timezone.utc) - published.astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
        if not timedelta(minutes=-5) <= age <= timedelta(hours=48):
            continue
        if not title or not link.startswith(('http://', 'https://')):
            continue
        normalized = re.sub(r'[^\w]+', ' ', title.casefold()).strip()
        words = set(normalized.split())
        content = _content_words(title)
        if normalized in seen or any(len(words & row['_words']) / max(1, len(words | row['_words'])) > .65 or _same_story(content, row['_content']) for row in results):
            continue
        seen.add(normalized)
        results.append({'title': title[:250], 'url': link, 'published': published.isoformat(), '_words': words, '_content': content})
        if len(results) >= limit:
            break
    return [{k: v for k, v in row.items() if not k.startswith('_')} for row in results]


_NEWS_FEED_MOD = None


def _news_feed_module():
    """aria/news_feed.py — the News tab's source. Imported as a
    package module in production; the test loader runs this file
    standalone, so fall back to loading the sibling by path."""
    global _NEWS_FEED_MOD
    if _NEWS_FEED_MOD is not None:
        return _NEWS_FEED_MOD
    try:
        from aria import news_feed
        _NEWS_FEED_MOD = news_feed
    except Exception:
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location(
            'aria_news_feed_sibling',
            Path(__file__).with_name('news_feed.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _NEWS_FEED_MOD = mod
    return _NEWS_FEED_MOD


def _section_items(topic, now, limit=3):
    """Briefing items from one News-tab section feed: titles
    cleaned, stale dropped (the parser's 48h window), same-story
    dupes removed — parse_headlines' rules over pre-parsed items."""
    feed = _news_feed_module()
    results = []; seen = set()
    for row in feed.fetch_section(topic, limit=10):
        title = _clean_title(row.get('title', ''))
        link = str(row.get('link', '')).strip()
        try:
            published = parsedate_to_datetime(str(row.get('published', '') or ''))
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            age = now.astimezone(timezone.utc) - published.astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
        if not timedelta(minutes=-5) <= age <= timedelta(hours=48):
            continue
        if not title or not link.startswith(('http://', 'https://')):
            continue
        normalized = re.sub(r'[^\w]+', ' ', title.casefold()).strip()
        words = set(normalized.split())
        content = _content_words(title)
        if normalized in seen or any(len(words & r['_words']) / max(1, len(words | r['_words'])) > .65 or _same_story(content, r['_content']) for r in results):
            continue
        seen.add(normalized)
        results.append({'title': title[:250], 'url': link, 'published': published.isoformat(), '_words': words, '_content': content})
        if len(results) >= limit:
            break
    return [{k: v for k, v in row.items() if not k.startswith('_')} for row in results]


def _section_from_items(kind, label, items):
    if not items:
        return section('Tidak ada berita ' + _NEWS_ADJ[kind] + ' terbaru yang dikembalikan oleh sumber berita.', 'empty')
    result = section(label + ': ' + '; '.join(row['title'] for row in items) + '.', sources=items)
    result['label'] = label
    return result


# ---------------- Indonesian Briefing narration (TTS) ----------------

# The Briefing speaks news in Bahasa Indonesia. Source articles arrive as
# headlines (titles + links); full article bodies are not available here, so
# narration is built from the cleaned headlines. Proper names, organisations,
# locations, dates, numbers, monetary values and technical terms are preserved
# verbatim and are never translated, rewritten, or invented — the original
# news meaning is kept intact. URLs, HTML artefacts and navigation metadata
# are stripped so they are never read aloud.
_NARRATION_MAX_TITLE_CHARS = 140


def _strip_html_artifacts(text: str) -> str:
    """Remove HTML tags/entities and URL remnants so they are never spoken."""
    if not text:
        return ""
    t = re.sub(r"<[^>]+>", " ", str(text))
    t = re.sub(r"https?://\S+|www\.\S+", " ", t)
    t = re.sub(r"&\w+;", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _truncate_title(title: str, max_chars: int = _NARRATION_MAX_TITLE_CHARS) -> str:
    """Condense a long headline at a word boundary without cutting words."""
    title = _strip_html_artifacts(title).strip()
    if not title:
        return title
    if len(title) <= max_chars:
        return title
    cut = title[:max_chars]
    space = cut.rfind(" ")
    if space <= 0:
        return cut
    return cut[:space].rstrip() + " …"


def _news_item_narration(title: str) -> str:
    """Indonesian-framed narration for one news headline.

    Reuses the existing Indonesian pipeline (aria.language.detect_language,
    aria.humanizer.humanize_id). English headlines are kept verbatim — every
    proper name, organisation, location, date, number, monetary value and
    technical term is preserved exactly — so the original meaning is never
    altered, invented, or contradicted. Indonesian headlines are humanized.
    """
    title = _strip_html_artifacts((title or "").strip())
    if not title:
        return ""
    title = _truncate_title(title)
    try:
        from aria import language as _language  # reuse: Indonesian pipeline
        lang = _language.detect_language(title)
    except Exception:
        lang = "id"
    if lang == "id":
        try:
            from aria.humanizer import humanize_id  # reuse: Indonesian pipeline
            humanized = humanize_id(title)
            if humanized:
                return humanized
        except Exception:
            pass
        return title
    # English / mixed-language: fact-safe verbatim content inside the
    # Indonesian beat frame; entities stay verbatim, nothing is invented.
    return title


def _news_beat_narration(kind: str, label: str, titles) -> Optional[str]:
    """Build one Indonesian spoken beat for a news section.

    *titles* is the deduped list of headline strings for the section (the
    cross-section deduped pool). Returns the beat string (e.g.
    'Mendirang: ...') or None when there is nothing to say. At most two
    headlines are spoken per beat so long sections produce a concise
    narration instead of reading every headline.
    """
    if not titles:
        return None
    narrations = []
    for title in titles:
        t = _news_item_narration(str(title))
        if t:
            narrations.append(t)
    if not narrations:
        return None
    return f"{label}: " + ". ".join(narrations[:2]) + "."


def news_section(now, kind, city, topics):
    if kind == 'local_news':
        query = city + ' Baltimore County local news when:1d'
        url = 'https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': query, 'hl': 'en-US', 'gl': 'US', 'ceid': 'US:en'})
        return _section_from_items(kind, 'Berita lokal',
                                   parse_headlines(_get(url), now, limit=3))
    if kind == 'national_news':
        return _section_from_items(kind, 'Berita nasional',
                                   _section_items('NATION', now, limit=3))
    if kind == 'tech_news':
        return _section_from_items(kind, 'Berita teknologi',
                                   _section_items('TECHNOLOGY', now, limit=3))
    # world_news: the News tab's WORLD section feed leads; his
    # saved topics (Settings → Daily briefing) still merge in as
    # a supplement, deduped against the section's own stories.
    items = _section_items('WORLD', now, limit=3)
    if topics:
        url = 'https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': '(' + ' OR '.join(topics[:4]) + ') world news when:1d', 'hl': 'en-US', 'gl': 'US', 'ceid': 'US:en'})
        kept = [_content_words(r['title']) for r in items]
        for row in parse_headlines(_get(url), now, limit=2):
            cw = _content_words(row['title'])
            if any(_same_story(cw, k) for k in kept):
                continue
            kept.append(cw)
            items.append(row)
    return _section_from_items(kind, 'Berita dunia', items)


def compose(now, sources, name='Alek', timeout=14):
    """Bounded parallel collection; injected sources keep tests offline."""
    completed = queue.Queue()
    def run(key, fn):
        try:
            value = fn()
        except Exception:
            value = section("Saya belum bisa memeriksa " + _TITLES[key].lower() + " saat ini.", 'unavailable')
        completed.put((key, value))
    for key, fn in sources.items():
        threading.Thread(target=run, args=(key, fn), daemon=True).start()
    # `timeout` caps every section's own bound (tests pass a small
    # cap to exercise the timeout path quickly).
    bounds = {key: min(_SECTION_TIMEOUTS.get(key, timeout), timeout)
              for key in sources}
    results = {}
    pending = set(sources)
    started = time.monotonic()
    while pending:
        elapsed = time.monotonic() - started
        pending = {k for k in pending if elapsed < bounds[k]}
        if not pending:
            break
        wait = min(bounds[k] for k in pending) - elapsed
        try:
            key, value = completed.get(timeout=max(0.01, wait))
            results[key] = value
            pending.discard(key)
        except queue.Empty:
            pass
    part = 'pagi' if now.hour < 11 else 'siang' if now.hour < 15 else 'sore' if now.hour < 18 else 'malam'
    intro = f"Selamat {part}, {name}. Hari ini {_indonesian_date(now)}."
    sections = []
    for key, title in _TITLES.items():
        value = results.get(key, section(_TIMEOUT_NOTES[key], 'timeout'))
        sections.append({'key': key, 'title': title, **value})
    # The SPOKEN text: calendar, email, weather, then the news
    # as categorized beats (Alek, 2026-10-27 — full sections
    # 'like yours' plus the hybrid): 'Mendirang: …', 'Secara nasional:
    # …', 'Dari seluruh dunia: …', 'Di bidang teknologi: …', two headlines per
    # beat. The full three-per-section texts stay in 'sections'
    # for the Briefing tab.
    by = {s['key']: s for s in sections}
    spoken = [by[k]['text'] for k in ('schedule', 'email', 'weather')]
    # Cross-section dedupe across ALL FOUR news sections (the
    # same story in two feeds, or twice via two outlets, is ONE
    # story; earlier sections win). Every sourced section's tab
    # text is rebuilt from what survives, so the tab agrees
    # with what was spoken.
    pools = {}
    kept_words = []
    for key in _NEWS_KEYS:
        pool = []
        for item in by[key].get('sources', []):
            t = str(item.get('title', '')).strip()
            if not t:
                continue
            cw = _content_words(t)
            if any(_same_story(cw, k) for k in kept_words):
                continue
            kept_words.append(cw)
            pool.append(t)
        pools[key] = pool
        sec = by[key]
        if sec.get('sources') and len(pool) != len(sec['sources']):
            sec['sources'] = [it for it in sec['sources']
                              if str(it.get('title', '')).strip() in pool]
            if pool:
                sec['text'] = (sec.get('label', _TITLES[key]) + ': '
                               + '; '.join(pool) + '.')
            else:
                sec['text'] = ('Tidak ada berita ' + _NEWS_ADJ[key]
                               + ' terbaru yang dikembalikan oleh sumber berita.')
                sec['status'] = 'empty'
    beats = []
    for key in _NEWS_KEYS:
        pool = pools.get(key, [])
        if not pool:
            continue
        beat = _news_beat_narration(key, _NEWS_BEATS[key], pool)
        if beat:
            beats.append(beat)
            # Spoken narration and displayed section text are the same
            # Indonesian narration, so they can never contradict each other.
            # The original article title, attribution and link are preserved
            # separately in sec['sources'] for the Briefing UI.
            by[key]['text'] = beat
    if beats:
        spoken.extend(beats)
    else:
        ok_texts = [by[k]['text'] for k in _NEWS_KEYS
                    if by[k]['status'] == 'ok' and by[k]['text']]
        if ok_texts:
            spoken.extend(ok_texts)
        elif any(by[k]['status'] != 'ok' for k in _NEWS_KEYS):
            spoken.append("Saya tidak bisa mengambil berita saat ini.")
    return {'generated_at': now.isoformat(), 'text': intro + ' ' + ' '.join(spoken), 'sections': sections}


def latest_briefing():
    with _CACHE_LOCK:
        return _LAST


def normalization_pending():
    with _NORMALIZATION_LOCK:
        return bool(_NORMALIZATION_PENDING)


def build_briefing(force=False):
    global _LAST
    from aria import config
    with _BUILD_LOCK:
        try:
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo(str(config.get_setting('briefing_timezone', 'Asia/Makassar'))))
        except Exception:
            now = datetime.now().astimezone()
        previous = latest_briefing()
        if not force and previous:
            age = now - datetime.fromisoformat(previous['generated_at'])
            if timedelta(0) <= age < timedelta(seconds=0):
                return previous
        city = str(config.get_setting('briefing_city', 'Dundalk, Maryland'))
        topics = config.get_setting('briefing_world_topics', [])
        if not isinstance(topics, list): topics = []
        topics = [str(t) for t in topics if str(t).strip()]
        sources = {'schedule': lambda: calendar_section(now), 'email': lambda: email_section(now),
                   'weather': lambda: weather_section(city),
                   'local_news': lambda: news_section(now, 'local_news', city, topics),
                   'national_news': lambda: news_section(now, 'national_news', city, topics),
                   'world_news': lambda: news_section(now, 'world_news', city, topics),
                   'tech_news': lambda: news_section(now, 'tech_news', city, topics)}
        report = compose(now, sources, name=str(config.get_setting('briefing_name', 'Alek')))
        global _NORMALIZATION_GENERATION, _NORMALIZATION_PENDING
        with _NORMALIZATION_LOCK:
            _NORMALIZATION_GENERATION += 1
            gen = _NORMALIZATION_GENERATION
            _NORMALIZATION_PENDING = True
        with _CACHE_LOCK:
            _LAST = report

        def _worker(generated_at, generation):
            try:
                try:
                    from aria.briefing_normalizer import normalize_briefing_to_indonesian
                    normalized = normalize_briefing_to_indonesian(report['text'], deadline_s=15.0)
                except Exception:
                    normalized = 'Berita tidak dapat diterjemahkan saat ini.'
                with _NORMALIZATION_LOCK:
                    if generation != _NORMALIZATION_GENERATION:
                        return
                with _CACHE_LOCK:
                    if _LAST is not None and _LAST.get('generated_at') == generated_at:
                        _LAST['text'] = normalized
                        report['text'] = normalized
            finally:
                with _NORMALIZATION_LOCK:
                    if generation == _NORMALIZATION_GENERATION:
                        _NORMALIZATION_PENDING = False

        threading.Thread(target=_worker, args=(report['generated_at'], gen), daemon=True).start()
        return report


def report_text(report):
    if not report:
        return 'Ringkasan harian Anda akan muncul setelah startup. Pilih Segarkan untuk membuatkan.'
    blocks = ['RINGKASAN HARIAN  ·  ' + report['generated_at'], report['text'].split('. ', 2)[0] + '.']
    for item in report['sections']:
        blocks.append(item['title'].upper() + '\n' + item['text'])
        if item['key'] in _NEWS_KEYS:
            # Alek (2026-10-27): no source listings in the
            # briefing — the headlines are the content; repeating
            # each one as a title+URL block under its section is
            # noise. (The weather section keeps its single source
            # link; the news sections' sources ARE the headlines.)
            continue
        for source in item['sources']:
            blocks.append(source['title'] + '\n' + source['url'])
    return '\n\n'.join(blocks)
