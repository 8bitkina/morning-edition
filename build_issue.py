"""Build the daily Vosmibitnik EPUB, and stage the public OPDS site."""

import argparse
import html
import io
import json
import re
import shutil
import uuid
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
BASE = 'https://8bitkina.github.io/morning-edition'
NAME = 'Восьмибитник'
PILOT = 'vosmibitnik-pilot.epub'
MOSCOW = ZoneInfo('Europe/Moscow')
ATOM = 'http://www.w3.org/2005/Atom'
ACQUISITION = 'http://opds-spec.org/acquisition/open-access'
CATALOG_TYPE = 'application/atom+xml;profile=opds-catalog;kind=acquisition'
WORLD = (
    ('Интерфакс', 'https://www.interfax.ru/rss'),
    ('ТАСС', 'https://tass.ru/rss/v2.xml'),
)
LOCAL = (('76.RU', 'https://76.ru/rss-feeds/rss.xml'),)
SCIENCE = (('N + 1', 'https://nplus1.ru/rss'),)
WEATHER_URL = (
    'https://api.open-meteo.com/v1/forecast?latitude=57.63&longitude=39.87'
    '&daily=temperature_2m_max,temperature_2m_min&timezone=Europe%2FMoscow&forecast_days=1'
)
WEEKDAYS = 'понедельник вторник среда четверг пятница суббота воскресенье'.split()
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ISSUE_PATH = re.compile(r'issues/(\d{4}-\d{2}-\d{2})\.epub\Z')


def fetch(url):
    request = Request(url, headers={'User-Agent': 'Vosmibitnik/1.0'})
    with urlopen(request, timeout=12) as response:
        payload = response.read(8_000_001)
    if len(payload) > 8_000_000:
        raise ValueError('Ответ слишком большой')
    return payload


def fresh_items(source, now):
    name, url = source
    try:
        feed = ET.fromstring(fetch(url))
    except (OSError, ValueError, ET.ParseError) as error:
        print(f'{name}: {error}', flush=True)
        return []

    items = []
    for item in feed.findall('./channel/item'):
        title = ' '.join(html.unescape(item.findtext('title', '')).split()).replace('№', 'номер')
        link = item.findtext('link', '').strip()
        try:
            published = parsedate_to_datetime(item.findtext('pubDate', ''))
            valid_link = urlparse(link).scheme == 'https' and bool(urlparse(link).hostname)
        except (ValueError, TypeError):
            continue
        if title and valid_link and published.tzinfo and now - timedelta(days=1) <= published <= now:
            items.append((published, title, link, name))
    return sorted(items, reverse=True)


def news(sources, now, limit):
    items = [item for source in sources for item in fresh_items(source, now)[:limit]]
    seen_titles = set()
    seen_links = set()
    paragraphs = []
    for _, title, link, name in sorted(items, reverse=True):
        normalized = re.sub(r'[^а-яёa-z0-9]+', ' ', title.lower()).strip()
        if normalized in seen_titles or link in seen_links:
            continue
        seen_titles.add(normalized)
        seen_links.add(link)
        paragraphs.append(f'<p>{html.escape(title)} <a href="{html.escape(link)}">{name}</a>.</p>')
        if len(paragraphs) == limit:
            break
    return ''.join(paragraphs)


def weather(today):
    try:
        result = json.loads(fetch(WEATHER_URL))['daily']
        if result['time'][0] != today.isoformat():
            raise ValueError('Нет прогноза на дату выпуска')
        low, high = (round(result[key][0]) for key in ('temperature_2m_min', 'temperature_2m_max'))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(f'Open-Meteo: {error}', flush=True)
        return ''
    return f'<p>Ярославль. Суточный минимум {low:+d} °C, максимум {high:+d} °C. Прогноз <a href="https://open-meteo.com/">Open-Meteo</a>.</p>'


def puzzle(today):
    # A different arithmetic puzzle through a long calendar cycle.
    day = today.toordinal()
    trays = 3 + day % 8
    first = 4 + day % 17
    increment = 2 + day % 11
    last = first + (trays - 1) * increment
    total = trays * (first + last) // 2
    question = (
        f'У Нильса {trays} лотков с литерами. В первом {first} литер, в каждом следующем '
        f'на {increment} больше, чем в предыдущем. Сколько литер во всех лотках?'
    )
    answer = (
        f'{total}. В последнем лотке {last} литер. Если записать ряд дважды, '
        f'в прямом и обратном порядке, в каждой из {trays} пар получится {first + last}. '
        'Остаётся разделить сумму пар пополам.'
    )
    return question, answer


def xhtml(title, body):
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ru"><head><title>{html.escape(title)}</title></head>
<body>{body}</body></html>'''


def title_for(day):
    return f'{NAME} — {day:%d.%m.%Y}'


def issue_id(day):
    return 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, f'{BASE}/issues/{day}.epub'))


def build_epub(now, cover_image):
    today = now.date()
    world = news(WORLD, now, 5)
    local = news(LOCAL, now, 3)
    science = news(SCIENCE, now, 3)
    forecast = weather(today)
    if not (world or local or science or forecast):
        raise RuntimeError('Все источники недоступны. Опубликованный выпуск сохранён.')
    question, answer = puzzle(today)
    date_label = f'{WEEKDAYS[today.weekday()]}, {today.day} {MONTHS[today.month - 1]} {today.year} года'
    number = (today - date(2026, 12, 1)).days + 1
    sequence = f'Выпуск {number}' if number > 0 else f'Выпуск {today:%d.%m.%Y}'
    sections = [
        ('Обложка', f'<h1>{NAME}</h1><p>Маленькая газета о большом мире</p><hr />'
         f'<p>{date_label.capitalize()}</p><p>{sequence} · 08:00 · Тираж 1 экз.</p>'
         '<p><img src="nils.jpg" width="360" height="241" alt="Кот Нильс" /></p>'
         '<p><em>Издаётся из чистого любопытства</em></p>'),
        ('Картина мира', world),
        ('За окном', forecast + local),
        ('Калейдоскоп', science),
        ('Пища для ума', f'<p>{question}</p>'),
        ('Ответ', f'<p>{answer}</p>'),
    ]
    sections = [(name, content) for name, content in sections if content]
    title = title_for(today)
    identifier = issue_id(today)
    manifest = ''.join(f'<item id="s{i}" href="s{i}.xhtml" media-type="application/xhtml+xml"/>'
                       for i in range(len(sections)))
    spine = ''.join(f'<itemref idref="s{i}"/>' for i in range(len(sections)))
    nav = ''.join(
        f'<navPoint id="s{i}" playOrder="{i + 1}"><navLabel><text>{html.escape(name)}</text>'
        f'</navLabel><content src="s{i}.xhtml"/></navPoint>' for i, (name, _) in enumerate(sections)
    )
    package = f'''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">{identifier}</dc:identifier><dc:title>{title}</dc:title>
<dc:creator>{NAME}</dc:creator><dc:language>ru</dc:language><dc:date>{today}</dc:date>
<meta name="cover" content="cover-image"/></metadata>
<manifest><item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="cover-image" href="nils.jpg" media-type="image/jpeg"/>{manifest}</manifest>
<spine toc="toc">{spine}</spine></package>'''
    toc = f'''<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="ru">
<head><meta name="dtb:uid" content="{identifier}"/><meta name="dtb:depth" content="1"/>
<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>
<docTitle><text>{title}</text></docTitle><navMap>{nav}</navMap></ncx>'''
    container = '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>'''
    documents = {'META-INF/container.xml': container, 'OEBPS/content.opf': package, 'OEBPS/toc.ncx': toc}
    for i, (name, content) in enumerate(sections):
        heading = '' if i == 0 else f'<h2>{name}</h2>'
        documents[f'OEBPS/s{i}.xhtml'] = xhtml(name, heading + content)
    result = io.BytesIO()
    with ZipFile(result, 'w', compression=ZIP_DEFLATED) as epub:
        epub.writestr('mimetype', 'application/epub+zip', compress_type=ZIP_STORED)
        epub.writestr('OEBPS/nils.jpg', cover_image)
        for filename, xml in documents.items():
            ET.fromstring(xml)
            epub.writestr(filename, xml)
    return result.getvalue()


def write_catalog(site, now):
    ET.register_namespace('', ATOM)
    feed = ET.Element(f'{{{ATOM}}}feed', {'xml:lang': 'ru'})

    def add(parent, name, value=None, **attrs):
        child = ET.SubElement(parent, f'{{{ATOM}}}{name}', attrs)
        child.text = value
        return child

    updated = now.astimezone(timezone.utc).isoformat(timespec='seconds')
    add(feed, 'id', f'{BASE}/catalog.xml')
    add(feed, 'title', NAME)
    add(feed, 'updated', updated)
    add(add(feed, 'author'), 'name', NAME)
    for relation in ('self', 'start'):
        add(feed, 'link', rel=relation, href=f'{BASE}/catalog.xml', type=CATALOG_TYPE)
    for path in sorted((site / 'issues').glob('*.epub'), reverse=True):
        relative = path.relative_to(site).as_posix()
        match = ISSUE_PATH.fullmatch(relative)
        if not match:
            continue
        day = date.fromisoformat(match[1])
        entry = add(feed, 'entry')
        add(entry, 'id', issue_id(day))
        add(entry, 'title', title_for(day))
        add(entry, 'updated', f'{day}T08:00:00+03:00')
        add(entry, 'link', rel=ACQUISITION, href=f'{BASE}/{relative}', type='application/epub+zip')
    pilot = add(feed, 'entry')
    add(pilot, 'id', 'urn:uuid:0d929b36-b93e-4e16-a4cc-bc315d32e7bd')
    add(pilot, 'title', f'{NAME} — пробный выпуск')
    add(pilot, 'updated', '2026-11-30T21:00:00Z')
    add(pilot, 'link', rel=ACQUISITION, href=f'{BASE}/{PILOT}', type='application/epub+zip')
    ET.indent(feed)
    ET.ElementTree(feed).write(site / 'catalog.xml', encoding='utf-8', xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    site = args.output.resolve()
    if site == ROOT or site in ROOT.parents:
        parser.error('Укажи отдельную папку для результата')
    now = datetime.now(MOSCOW)
    issues = site / 'issues'
    issues.mkdir(parents=True, exist_ok=True)
    for previous in (ROOT / 'issues').glob('*.epub'):
        if ISSUE_PATH.fullmatch(f'issues/{previous.name}'):
            shutil.copyfile(previous, issues / previous.name)
    shutil.copyfile(ROOT / PILOT, site / PILOT)
    target = issues / f'{now.date()}.epub'
    if not (ROOT / 'issues' / target.name).exists():
        with ZipFile(ROOT / PILOT) as pilot:
            data = build_epub(now, pilot.read('OEBPS/nils.jpg'))
        target.write_bytes(data)
    with ZipFile(target) as epub:
        first = epub.infolist()[0]
        if first.filename != 'mimetype' or first.compress_type != ZIP_STORED or epub.testzip():
            raise ValueError(f'Некорректный архив EPUB: {target}')
    write_catalog(site, now)
    print(f'Готово: {target}', flush=True)


if __name__ == '__main__':
    main()
