"""Small, original press illustrations. All dimensions are in X4 screen pixels."""
import io
import math
import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH = 432
BLACK = 18


def font(size, bold=False):
    for path in (f"/usr/share/fonts/truetype/dejavu/DejaVuSerif{'-Bold' if bold else ''}.ttf",
                 f"/System/Library/Fonts/Supplemental/Georgia{' Bold' if bold else ''}.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise RuntimeError('Для газетной обложки нужна антиква с кириллицей')


def jpeg(canvas):
    data = io.BytesIO()
    canvas.save(data, 'JPEG', quality=89, progressive=False)
    return data.getvalue()


def wrap(draw, text, face, width):
    lines = []
    line = ''
    for word in text.split():
        trial = (line + ' ' + word).strip()
        if line and draw.textlength(trial, font=face) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line]


def halftone(draw, box, step):
    x0, y0, x1, y1 = box
    for y in range(y0 + step, y1 - step // 2, step):
        for x in range(x0 + step, x1 - step // 2, step):
            tone = (x - x0) / (x1 - x0)
            r = max(1, round(step * .53 * math.sqrt(tone)))
            draw.ellipse((x-r, y-r, x+r, y+r), fill=BLACK)


def screen_plate():
    canvas = Image.new('L', (WIDTH, 194), 255)
    d = ImageDraw.Draw(canvas)
    for x, step, label in ((7, 7, 'Мелкая сетка'), (221, 16, 'Крупная сетка')):
        d.rectangle((x, 7, x+201, 145), outline=BLACK, width=2)
        halftone(d, (x, 8, x+200, 145), step)
        d.text((x+100, 157), label, font=font(19), fill=BLACK, anchor='mt')
    return jpeg(canvas)


def cover(day, sequence, date_label, headline, print_issue, subject=""):
    canvas = Image.new('L', (WIDTH, 656), 255)
    d = ImageDraw.Draw(canvas)
    d.rectangle((3, 3, 428, 652), outline=BLACK, width=2)
    d.rectangle((8, 8, 423, 647), outline=BLACK)
    def center(y, line, size, bold=False):
        d.text((216, y), line, font=font(size, bold), fill=BLACK, anchor='mt')
    center(24, 'ЯРОСЛАВЛЬ', 17)
    center(52, date_label, 16)
    d.line((22, 79, 409, 79), fill=BLACK, width=2)
    center(91, 'Восьмибитник', 46, True)
    center(155, 'Маленькая газета о большом мире', 20)
    d.line((22, 190, 409, 190), fill=BLACK)
    center(199, f'{sequence}    ·    08:00    ·    Тираж 1 экз.', 17)
    # An original optical vignette: a loupe reveals the dot screen or the fibres of a page.
    rng = random.Random(day.toordinal())
    d.rectangle((22, 234, 410, 426), outline=BLACK, width=2)
    for x in range(32, 390, 52):
        for y in range(250, 414, 9):
            d.line((x, y, x + rng.randint(13, 43), y), fill=145)
    d.line((239, 352, 305, 408), fill=BLACK, width=18)
    d.line((241, 349, 306, 405), fill=180, width=3)
    cx, cy = 208, 316
    d.ellipse((144, 252, 272, 380), fill=255, outline=BLACK, width=4)
    for y in range(-54, 55, 8):
        for x in range(-54, 55, 8):
            if x*x+y*y < 54**2:
                if print_issue:
                    r = 1 + (x+54)//26
                    d.ellipse((cx+x-r,cy+y-r,cx+x+r,cy+y+r), fill=BLACK)
                else:
                    d.line((cx+x,cy+y,cx+x+rng.randrange(-4,5),cy+y+5), fill=rng.choice((50, 95, 140)))
    if not print_issue:
        # Draw an editorial emblem of the subject inside the glass.
        subject = (headline+' '+subject).lower()
        if re.search('астроном|космос|зв[её]зд|галактик|планет|орбит', subject):
            d.ellipse((150,258,266,374),fill=255)
            for box in ((157,277,259,353),(174,290,242,340)):
                d.ellipse(box,outline=BLACK,width=2)
            d.ellipse((201,309,215,323),fill=BLACK)
            d.ellipse((243,282,253,292),fill=BLACK)
        elif re.search('археолог|раскоп|осадочн|геолог|древн', subject):
            d.ellipse((150,258,266,374),fill=255)
            for dy in range(-39,43,9):
                span = int(math.sqrt(50**2-dy**2))
                pts = [(cx+x,cy+dy+round(3*math.sin(x/12))) for x in range(-span,span+1,3)]
                d.line(pts, fill=BLACK, width=2)
        elif re.search('растен|лист|дерев|лесн|биолог|животн',subject):
            d.ellipse((150,258,266,374),fill=255)
            d.line((178,353,238,276),fill=BLACK,width=3)
            for i in range(6):
                x,y=184+8*i,345-10*i
                d.line((x,y,x-9,y-22),fill=BLACK,width=2)
                d.line((x,y,x+23,y-5),fill=BLACK,width=2)
    size = 31
    while size > 14:
        face = font(size, True)
        lines = wrap(d, headline, face, 366)
        if len(lines)*(size+5) <= 124 and max(d.textlength(s,font=face) for s in lines) <= 370:
            break
        size -= 1
    for i, line in enumerate(lines):
        center(448+i*(size+5), line, size, True)
    d.line((74, 587, 358, 587), fill=BLACK)
    center(604, 'Издаётся из чистого любопытства', 19)
    return jpeg(canvas)


def route_puzzle(day):
    rng = random.Random(day.toordinal())
    cols, rows = rng.choice(((4, 3), (3, 3), (4, 4), (5, 3)))
    bx, by = rng.randrange(1, cols), rng.randrange(1, rows)
    ways = {}
    canvas = Image.new('L', (WIDTH, 235), 255)
    d = ImageDraw.Draw(canvas)
    for y in range(rows+1):
        for x in range(cols+1):
            px, py = 60 + x*312//cols, 36 + y*158//rows
            if x < cols:
                d.line((px,py,60+(x+1)*312//cols,py), fill=BLACK, width=2)
            if y < rows:
                d.line((px,py,px,36+(y+1)*158//rows), fill=BLACK, width=2)
            ways[x,y] = 0 if (x,y)==(bx,by) else (
                1 if (x,y)==(0,0) else ways.get((x-1,y),0)+ways.get((x,y-1),0))
            if (x,y) == (bx,by):
                d.ellipse((px-10,py-10,px+10,py+10),fill=BLACK)
    d.text((58, 4), 'А', font=font(22,True), fill=BLACK)
    d.text((374, 193), 'Б', font=font(22,True), fill=BLACK)
    question = (f'От А до Б по сетке {cols} на {rows} квартала можно идти только вправо и вниз. '
                f'Закрытый перекрёсток (чёрный кружок) находится в {bx} шагах вправо и {by} вниз от А. '
                'Сколько разных путей остаётся у почтальона?')
    answer = (f'{ways[cols,rows]} путей. Поставь в А единицу, а в закрытом узле ноль. '
              'В каждом следующем узле сложи числа слева и сверху: это два возможных последних шага. '
              f'У финиша встретятся {ways[cols-1,rows]} и {ways[cols,rows-1]}.')
    return question, answer, jpeg(canvas)


def mirror_puzzle(day):
    rng = random.Random(day.toordinal())
    original = set(rng.sample(range(9), 4))
    while original == {3*(p//3)+2-p%3 for p in original}:
        original = set(rng.sample(range(9), 4))
    mirror = {3*(p//3)+2-p%3 for p in original}
    candidates = [mirror, original]
    while len(candidates)<3:
        distractor = set(rng.sample(range(9), 4))
        if distractor not in candidates:
            candidates.append(distractor)
    rng.shuffle(candidates)
    canvas = Image.new('L', (WIDTH, 145), 255)
    d = ImageDraw.Draw(canvas)
    for n, pattern in enumerate([original, *candidates]):
        left = 9+107*n
        for p in range(9):
            x, y = left+27*(p%3), 9+27*(p//3)
            d.rectangle((x,y,x+27,y+27), fill=BLACK if p in pattern else 255, outline=BLACK)
        d.text((left+41,100), ['Образец','А','Б','В'][n],font=font(16,True),anchor='mt',fill=BLACK)
    letter = 'АБВ'[candidates.index(mirror)]
    rows = ' / '.join(''.join('1' if 3*y+x in original else '0' for x in range(3)) for y in range(3))
    question = ('Как будет выглядеть отпечаток наборной формы? Найди её зеркальное отражение '
                f'слева направо среди трёх рисунков. Строки образца сверху вниз: {rows} (1 — краска).')
    answer = (f'Отпечаток {letter}. В каждой строке поменяй местами левый и правый квадраты. '
              'Средний столбец при таком отражении остаётся на месте.')
    return question, answer, jpeg(canvas)


def puzzle(day):
    return (route_puzzle if day.toordinal()%2 else mirror_puzzle)(day)


def temperature_plate(slots):
    canvas = Image.new('L', (WIDTH, 156), 255)
    d = ImageDraw.Draw(canvas)
    values = [s[1] for s in slots]
    low, high = min(values), max(values)
    points = [(64+i*152, 84 if high==low else round(104-55*(v-low)/(high-low))) for i,v in enumerate(values)]
    d.line(points, fill=BLACK, width=3)
    for (x,y),(hour,value,*_) in zip(points, slots):
        d.ellipse((x-4,y-4,x+4,y+4), fill=BLACK)
        d.text((x,y-11), degrees(value), font=font(19,True), anchor='mb',fill=BLACK)
        d.text((x,129), hour, font=font(18), anchor='mt', fill=BLACK)
    return jpeg(canvas)


def degrees(value):
    return f'{round(value):+d}°' if round(value) else '0°'


def evidence_plate(labels):
    """Three labelled steps, kept readable in a single column on the X4."""
    canvas = Image.new('L', (WIDTH, 410), 255)
    d = ImageDraw.Draw(canvas)
    y = 8
    for heading, label in zip(('Предмет', 'Как изучали', 'Что узнали'), labels):
        face = font(21)
        lines = wrap(d, label, face, WIDTH-58)
        height = 50+len(lines)*26
        if y+height > canvas.height:
            extra = Image.new('L', (WIDTH, y+height+15), 255)
            extra.paste(canvas, (0,0))
            canvas, d = extra, ImageDraw.Draw(extra)
        d.rectangle((6,y,WIDTH-7,y+height-8), outline=BLACK, width=2)
        d.text((24,y+9), heading.upper(), font=font(15,True), fill=BLACK)
        for i,line in enumerate(lines):
            d.text((24,y+34+26*i),line,font=face,fill=BLACK)
        y += height
    return jpeg(canvas.crop((0,0,WIDTH,min(y+3,canvas.height))))
