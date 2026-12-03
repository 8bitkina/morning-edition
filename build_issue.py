"""Build the daily Vosmibitnik EPUB, and stage the public OPDS site."""

import argparse
import html
import io
import json
import math
import time
import os
import re
import shutil
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from zoneinfo import ZoneInfo

import press_art

ROOT = Path(__file__).resolve().parent
BASE = 'https://8bitkina.github.io/morning-edition'
NAME = 'Восьмибитник'
PILOT = 'vosmibitnik-pilot.epub'
MOSCOW = ZoneInfo('Europe/Moscow')
ATOM = 'http://www.w3.org/2005/Atom'
ACQUISITION = 'http://opds-spec.org/acquisition/open-access'
CATALOG_TYPE = 'application/atom+xml;profile=opds-catalog;kind=acquisition'
WEATHER_URL = (
    'https://api.open-meteo.com/v1/forecast?latitude=57.63&longitude=39.87'
    '&daily=temperature_2m_max,temperature_2m_min&hourly=temperature_2m,precipitation_probability,'
    'wind_speed_10m,weather_code&wind_speed_unit=ms&timezone=Europe%2FMoscow'
)
WEEKDAYS = 'понедельник вторник среда четверг пятница суббота воскресенье'.split()
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ISSUE_PATH = re.compile(r'issues/(\d{4}-\d{2}-\d{2})(-redaktsiya)?\.epub\Z')


def fetch(url):
    request = Request(url, headers={'User-Agent': 'Vosmibitnik/1.0'})
    with urlopen(request, timeout=12) as response:
        payload = response.read(8_000_001)
    if len(payload) > 8_000_000:
        raise ValueError('Ответ слишком большой')
    return payload


def sky(code):
    if code in (0, 1, 2, 3):
        return ('ясно', 'преимущественно ясно', 'переменная облачность', 'пасмурно')[code]
    for codes, description in (
        ((45,48),'туман'), ((51,53,55),'морось'), ((56,57),'переохлаждённая морось'),
        ((61,63,65),'дождь'), ((66,67),'ледяной дождь'), ((71,73,75,77),'снег'),
        ((80,81,82),'ливневый дождь'), ((85,86),'снежные заряды'), ((95,96,99),'гроза'),
    ):
        if code in codes:
            return description
    raise ValueError(f'Неизвестный код погоды {code}')


def forecast_for(data, today):
    hourly, daily = data['hourly'], data['daily']
    if data['utc_offset_seconds'] != 10800 or data['hourly_units']['wind_speed_10m'] != 'm/s':
        raise ValueError('Неверные часовой пояс или единицы ветра')
    def number(series, key, i):
        v = series[key][i]
        if not isinstance(v,(int,float)) or not math.isfinite(v):
            raise ValueError(f'Нет данных для {key}')
        return v
    date_text = today.isoformat()
    index = daily['time'].index(date_text)
    lo, hi = [number(daily,key,index) for key in ('temperature_2m_min','temperature_2m_max')]
    slots = []
    for hour in ('08:00','14:00','20:00'):
        i = hourly['time'].index(date_text+'T'+hour)
        temp, rain, wind, code = (number(hourly,key,i) for key in
            ('temperature_2m','precipitation_probability','wind_speed_10m','weather_code'))
        if not 0 <= rain <= 100 or wind < 0:
            raise ValueError('Значения вне допустимого диапазона')
        slots.append((hour,temp,rain,wind,sky(code)))
    body = [f'<h3>Ярославль · {today.day} {MONTHS[today.month-1]}</h3>',
            f'<p>За сутки от {press_art.degrees(lo)} до {press_art.degrees(hi)}C.</p>']
    for hour,temp,rain,wind,description in slots:
        speed = f'{wind:.1f}'.replace('.', ',')
        body.append(f'<p><strong>{hour}</strong> · {description}, {press_art.degrees(temp)}C. '
                    f'Вероятность осадков {rain:.0f}%, ветер {speed} м/с.</p>')
    body.append('<p><em>Прогноз Open-Meteo. Время московское.</em></p>')
    return ''.join(body), press_art.temperature_plate(slots)


def weather(today):
    for attempt in range(3):
        try:
            url = f'{WEATHER_URL}&start_date={today}&end_date={today}'
            return forecast_for(json.loads(fetch(url)), today)
        except (OSError,ValueError,TypeError,KeyError,IndexError) as error:
            print(f'Open-Meteo: {error}',flush=True)
            if attempt < 2:
                time.sleep(2**attempt)
    return (f'<p>Ярославль · {today:%d.%m.%Y}. К моменту вёрстки получить почасовой '
            'прогноз Open-Meteo не удалось.</p>', None)


RUBRICS = (
    'Картина мира', 'За окном', 'Тема номера', 'Калейдоскоп',
    'Любопытства ради', 'Редакция развлекается', 'Пища для ума', 'На досуге',
    'Ответ', 'Источники',
)


def read_editorial(path):
    sections = []
    for block in re.split(r'^# ', path.read_text(encoding='utf-8'), flags=re.MULTILINE):
        if not block.strip():
            continue
        name, _, body = block.strip().partition('\n')
        paragraphs = []
        for paragraph in re.split(r'\n\s*\n|\n(?=## )|(?<=\n)(?=## )', body):
            for part in paragraph.strip().split('\n'):
                if part.startswith('## '):
                    paragraphs.append(f'<h3>{html.escape(part[3:])}</h3>')
                elif part in ('@рисунок растр','@рисунок задача') or part.startswith('@схема '):
                    paragraphs.append('<p class="art">' + html.escape(part) + '</p>')
                elif name == 'Источники' and (url := re.search(r'https?://[^\s]+$', part)):
                    label = part[:url.start()].rstrip('. ')
                    paragraphs.append(f'<p><a href="{html.escape(url[0],quote=True)}">{html.escape(label or url[0])}</a></p>')
                elif part:
                    paragraphs.append(f'<p>{html.escape(part)}</p>')
        if not paragraphs:
            raise ValueError(f'Пустая рубрика: {name}')
        sections.append((name, ''.join(paragraphs)))
    if tuple(name for name, _ in sections) != RUBRICS:
        raise ValueError(f'Неверный состав рубрик в {path.name}')
    return sections


def fetch_editorial(today, destination):
    """Fetch a dated manuscript from the optional editorial Google Doc."""
    doc_id = os.environ.get('EDITORIAL_GOOGLE_DOC_ID', '').strip()
    if not doc_id:
        return False
    try:
        if not re.fullmatch(r'[A-Za-z0-9_-]+', doc_id):
            raise ValueError('Ожидался идентификатор Google Docs')
        url = f'https://docs.google.com/document/d/{doc_id}/export?format=txt'
        text = fetch(url).decode('utf-8-sig').strip()
        header, _, manuscript = text.partition('\n')
        if header.strip() != f'Восьмибитник {today}' or not manuscript.startswith('# '):
            raise ValueError('Рукопись редакции ещё не готова на дату выпуска')
        manuscript, end, extra = manuscript.rpartition('\nКонец выпуска')
        if not end or extra.strip():
            raise ValueError('Отсутствует отметка о завершении рукописи')
        candidate = destination.with_suffix('.pending')
        try:
            candidate.write_text(manuscript.strip() + '\n', encoding='utf-8')
            read_editorial(candidate)
            candidate.replace(destination)
        finally:
            candidate.unlink(missing_ok=True)
    except (OSError, ValueError) as error:
        print(f'Рукопись Google Docs недоступна: {error}', flush=True)
        return False
    print(f'Принята рукопись редакции на {today}', flush=True)
    return True


def xhtml(title, body):
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ru"><head><title>{html.escape(title)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>
<body>{body}</body></html>'''


def title_for(day):
    return f'{NAME} — {day:%d.%m.%Y}'


def issue_id(day):
    return 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, f'{BASE}/issues/{day}-redaktsiya.epub'))


STYLE = '''
body { font-family: serif; margin: 0 3%; }
h2 { text-align: center; border-top: 2px solid black; border-bottom: 1px solid black; padding: .3em 0; }
h3 { text-align: left; margin: .8em 0 .25em; }
p { margin: .35em 0; }
.cover, .plate { text-align: center; }
img { max-width: 100%; height: auto; }
.caption { font-style: italic; text-align: left; }
'''


def build_epub(now, editorial):
    today = now.date()
    articles = read_editorial(editorial)
    forecast, weather_image = weather(today)
    images = {}
    def picture(file, data, caption):
        images[file] = data
        return (f'<div class="plate"><p><img src="{file}" alt="{html.escape(caption,quote=True)}" /></p>'
                f'<p class="caption">{html.escape(caption)}</p></div>')
    name, body = articles[1]
    if weather_image:
        forecast += picture('weather.jpg',weather_image,'Температура в три срока, °C.')
    articles[1] = (name, forecast + body)
    topic, feature = articles[2]
    tree = ET.fromstring('<div>'+feature+'</div>')
    headline = tree.findtext('h3') or topic
    marker = tree.find("p[@class='art']")
    is_print = marker is not None and marker.text == '@рисунок растр'
    if marker is not None:
        tree.remove(marker)
        diagram = None
        if is_print:
            diagram = picture('figure.jpg',press_art.screen_plate(),
                'При одинаковом переходе от света к тени мелкая сетка раньше сливается для глаза в сплошной тон.')
        elif (marker.text or '').startswith('@схема '):
            fields = marker.text.removeprefix('@схема ').split(' | ')
            if len(fields)==3:
                diagram = picture('figure.jpg',press_art.evidence_plate(fields),'Наблюдение по шагам. '+' · '.join(fields))
        if diagram:
            tree.insert(min(3,len(tree)),ET.fromstring(diagram))
        articles[2] = (topic,''.join(ET.tostring(child,encoding='unicode') for child in tree))
    name, body = articles[6]
    marker_html = '<p class="art">@рисунок задача</p>'
    if marker_html in body:
        _, _, puzzle_image = press_art.puzzle(today)
        body = body.replace(marker_html,picture('puzzle.jpg',puzzle_image,'Рисунок к задаче. Решение в конце номера.'))
        articles[6] = (name,body)
    date_label = f'{WEEKDAYS[today.weekday()]}, {today.day} {MONTHS[today.month - 1]} {today.year}'
    number = (today - date(2026, 12, 1)).days + 1
    sequence = f'Выпуск {number}' if number > 0 else f'Выпуск {today:%d.%m.%Y}'
    images['cover.jpg'] = press_art.cover(today,sequence,date_label,headline,is_print,' '.join(tree.itertext())[:900])
    alt = html.escape(f'{NAME}. {headline}. {sequence}. {date_label}. Маленькая газета о большом мире. '
                      '08:00. Тираж 1 экз. Издаётся из чистого любопытства.',quote=True)
    name, answer = articles[8]
    answer, label, closing = answer.partition('<h3>От главного редактора</h3>')
    if label and closing:
        articles[8] = (name,answer)
        articles.append(('От главного редактора',closing))
    if weather_image:
        source_name, sources = articles[9]
        articles[9] = (source_name,sources+f'<p><a href="https://open-meteo.com/">Open-Meteo. '
                       f'Прогноз для Ярославля на {today:%d.%m.%Y}.</a></p>')
    sections = [('Обложка', f'<p class="cover"><img src="cover.jpg" alt="{alt}" /></p>')] + articles
    title = title_for(today)
    identifier = issue_id(today)
    manifest = ''.join(f'<item id="s{i}" href="s{i}.xhtml" media-type="application/xhtml+xml"/>'
                       for i in range(len(sections)))
    manifest += ''.join(f'<item id="img-{file.split(".")[0]}" href="{file}" media-type="image/jpeg"/>'
                        for file in images)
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
<meta name="cover" content="img-cover"/></metadata>
<manifest><item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="style" href="style.css" media-type="text/css"/>{manifest}</manifest>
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
        epub.writestr('OEBPS/style.css', STYLE)
        for file, data in images.items():
            epub.writestr('OEBPS/'+file, data)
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
    published_days = set()
    for path in sorted((site / 'issues').glob('*.epub'),
                       key=lambda item: (item.name[:10], '-redaktsiya' in item.name), reverse=True):
        relative = path.relative_to(site).as_posix()
        match = ISSUE_PATH.fullmatch(relative)
        if not match:
            continue
        day = date.fromisoformat(match[1])
        if day in published_days:
            continue
        published_days.add(day)
        entry = add(feed, 'entry')
        identifier = issue_id(day) if match[2] else 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, f'{BASE}/{relative}'))
        add(entry, 'id', identifier)
        add(entry, 'title', title_for(day) + (' · редакция' if match[2] else ''))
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
    parser.add_argument('--replace-issue', action='store_true',
                        help='Пересобрать сегодняшний выпуск из готовой рукописи Google Docs')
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
    editorial = ROOT / f'editorial-{now.date()}.txt'
    target = issues / f'{now.date()}-redaktsiya.epub'
    manual = os.environ.get('GITHUB_EVENT_NAME') == 'workflow_dispatch'
    with tempfile.TemporaryDirectory() as work:
        incoming = Path(work) / f'editorial-{now.date()}.txt'
        if args.replace_issue:
            if not fetch_editorial(now.date(), incoming):
                parser.error('Для замены выпуска нужна готовая рукопись за сегодня')
            data = build_epub(now, incoming)
            with ZipFile(io.BytesIO(data)) as epub:
                if epub.testzip():
                    raise ValueError('Новая редакция не прошла проверку EPUB')
            target.write_bytes(data)
        elif (manual or not target.exists()) and not editorial.exists() and fetch_editorial(now.date(), incoming):
            editorial = incoming
        if not args.replace_issue and ((not editorial.exists() and not target.exists()) or (manual and editorial != incoming)):
            from auto_editorial import generate
            generated = Path(work) / f'generated-{now.date()}.txt'
            manuscript = generate(now)
            generated.write_text(manuscript, encoding='utf-8')
            generated_epub = build_epub(now, generated)
            with ZipFile(io.BytesIO(generated_epub)) as epub:
                if epub.testzip():
                    raise RuntimeError('Автоматический EPUB не прошёл проверку архива')
            print(f'Автоматическая редакция и EPUB проверены: {len(manuscript.split())} слов', flush=True)
            if not editorial.exists() and not target.exists():
                target.write_bytes(generated_epub)
        if not target.exists():
            target.write_bytes(build_epub(now, editorial))
        elif manual and editorial == incoming:
            with ZipFile(io.BytesIO(build_epub(now, incoming))) as epub:
                if epub.testzip():
                    raise RuntimeError('EPUB редакции не прошёл проверку архива')
    with ZipFile(target) as epub:
        first = epub.infolist()[0]
        if first.filename != 'mimetype' or first.compress_type != ZIP_STORED or epub.testzip():
            raise ValueError(f'Некорректный архив EPUB: {target}')
    write_catalog(site, now)
    print(f'Готово: {target}', flush=True)


if __name__ == '__main__':
    main()
