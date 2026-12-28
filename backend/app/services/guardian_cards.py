"""Small, phone-readable Guardian cards. No network or user photos."""
import asyncio
import html
import logging
import math
import re
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)
# Color, label, directive, default action, notification icon
STYLES = {
    "stop": ("#ff554c", "RAPID RE-ENTRY", "STOP TRADING", "Step away. No new entries.", "🛑"),
    "loss": ("#ffad44", "LOSS RECORDED", "TAKE A BREAK", "Pause for 30 minutes.", "⏸"),
    "near": ("#ffb347", "DAILY LOSS", "SLOW DOWN", "Check your remaining room.", "⚠️"),
    "critical": ("#ff664f", "DAILY LOSS", "STOP TRADING", "10% or less left. Step away.", "🛑"),
    "limit": ("#ff554c", "DAILY LOSS", "STOP TRADING", "No new entries. Check your risk.", "🛑"),
    "profit": ("#52d9cf", "OPEN PROFIT", "CHECK YOUR STOP", "Review your exit plan.", "🛡"),
    "closed": ("#66c9ff", "TRADE CLOSED", "TRADE CLOSED", "Review your result.", "📊"),
    "linked": ("#66c9ff", "ACCOUNT LINKED", "ALERTS ON", "Account alerts are enabled.", "🔔"),
    "risk": ("#ffb347", "EXTENSION ALERT", "SLOW DOWN", "Check your risk before adding.", "⚠️"),
    "halt": ("#ff554c", "EXTENSION ALERT", "STOP TRADING", "Step away. Check your limits.", "🛑"),
    "test": ("#75baff", "DELIVERY TEST", "TEST ONLY", "Your alert channel works.", "🔔"),
}


class Notice(str):
    """A short plain-text notification remains usable when images are disabled."""
    def __new__(cls, kind, reason, context, note="Alert only. No orders changed.", *, recent_loss=False):
        # The extension queue has no reliable close timestamp. Only a caller with
        # a current, independently timestamped close can request a pause.
        if kind=="loss" and recent_loss is not True:
            kind="closed"
        _, _, title, action, emoji = STYLES[kind]
        heading = f"{emoji} {title}"
        detail = f"{reason}\n{context}\n{note}"
        item = super().__new__(cls, f"{heading}\n{detail}")
        item.kind, item.reason, item.context = kind, reason, context
        stamp=re.search(r"(?:[A-Z][a-z]{2} [0-9]{2} )?[0-9]{2}:[0-9]{2}(?::[0-9]{2})? UTC",note)
        item.stamp=stamp[0] if stamp else ""
        item.caption = f"<b>{html.escape(heading)}</b>\n{html.escape(detail)}"
        return item


@lru_cache(maxsize=45)
def _face(size, bold):
    for name in (("DejaVuSans-Bold.ttf", "Arial Bold.ttf") if bold else
                 ("DejaVuSans.ttf", "Arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


class Proposal(str):
    """Keep the plain proposal usable for notifications and accessibility."""
    def __new__(cls, symbol, side, trail, current, target):
        why = "Trailing stop" if trail else "Entry before costs"
        item = str.__new__(cls, f"{symbol} · {side} · {why}\n"
                           f"Observed stop {current} → Simulated {target}")
        item.symbol, item.side, item.trail = symbol, side, trail
        def price(value):
            number = format(value, ",f")
            return number.rstrip("0").rstrip(".") if "." in number else number
        item.actual, item.proposed = price(current), price(target)
        return item


class ShadowNotice(Notice):
    def __new__(cls, lines, suffix, stamp):
        plain = (f"Guardian · SIMULATION · •{suffix} · {stamp:%H:%M:%S UTC}\n"
                 + "\n\n".join(lines) + "\nNo trade changed.")
        item = str.__new__(cls, plain)
        item.lines, item.suffix = lines, suffix
        item.caption = html.escape(plain)
        return item


def _shadow_image(line, suffix):
    trail = line.trail
    actual, proposed = line.actual, line.proposed
    accent=(85,228,191) if trail else (98,193,255)
    base=(14,25,40)
    def tint(f):
        return tuple(round(x+(y-x)*f) for x,y in zip(base,accent))
    im=Image.new("RGB",(1080,540),base)
    d=ImageDraw.Draw(im)
    for r in range(780,0,-3):
        d.ellipse((953-r,155-r,953+r,155+r),fill=tint(.14*(1-r/780)**2))
    def label(x,y,txt,size,col='#f4f9ff',bold=True,anchor='lm'):
        width = {52:370, 592:445, 1024:482}.get(x, 600)
        while size > 22 and d.textlength(txt, font=_face(size,bold)) > width:
            size -= 1
        if d.textlength(txt, font=_face(size,bold)) > width:
            raise ValueError("Use text for long values")
        d.text((x,y),txt,font=_face(size,bold),anchor=anchor,fill=col)
    d.polygon([(55,48),(80,39),(105,48),(102,75),(95,87),(80,98),(65,87),(58,75)],fill=accent)
    d.line([(68,68),(77,77),(93,58)],fill=base,width=6)
    label(124,68,'TaliTrade',39)
    label(341,69,f'Guardian  ·  •{suffix}',36,'#afc0d4',False)
    d.rounded_rectangle((763,37,1024,98),30,fill=tint(.09),outline=tint(.45),width=2)
    label(894,68,'SIMULATION',30,accent,True,'mm')
    d.line((56,134,1024,134),fill=tint(.18),width=2)
    label(55,205,'Trailing stop' if trail else 'Break-even',62)
    label(1024,206,f'{line.symbol}  ·  {line.side}',40,accent,True,'rm')
    label(57,303,'Current stop',35,'#aac1d4',False)
    label(600,303,'Proposed stop',35,accent,False)
    label(52,379,actual,84,'#dae5ee')
    label(592,378,proposed,94,accent)
    d.line((446,380,528,380),fill=accent,width=7)
    d.line([(502,354),(529,380),(502,406)],fill=accent,width=7,joint='curve')
    d.rectangle((0,454,1080,540),fill=tint(.075))
    label(56,497,'From 1.5R  ·  0.5R trail' if trail else '1R  ·  Entry before costs',32,accent)
    label(1024,497,'No trade changed',32,'#e0ebf6',False,'rm')
    return im


def _shadow_png(notice):
    image = Image.new("RGB", (1080, 540 * len(notice.lines)))
    for index, line in enumerate(notice.lines):
        image.paste(_shadow_image(line, notice.suffix), (0, 540 * index))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def render(notice):
    if isinstance(notice, ShadowNotice):
        return _shadow_png(notice)
    accent, label, title, action, _ = STYLES[notice.kind]
    footer=notice.kind not in ("test","linked")
    img = Image.new("RGB", (1080, 504 if footer else 442), "#101721")
    d = ImageDraw.Draw(img)
    rgb = bytes.fromhex(accent[1:])
    def tint(a):
        return tuple(int(v*(1-a)+c*a) for v,c in zip((16,23,33), rgb))
    for radius in range(425, 0, -3):
        d.ellipse((928-radius,202-radius,928+radius,202+radius),
                  fill=tint(.26*(1-radius/425)**2))
    for i in range(9):
        x = 773+i*42
        d.line((x,0,x-162,332),fill=tint(.08),width=2)
    d.rectangle((0,0,12,442),fill=accent)
    def put(x,y,s,size,fill,bold=True,width=970):
        s = " ".join(str(s).split())[:100]
        while size > 26 and d.textlength(s,font=_face(size,bold)) > width:
            size -= 2
        face = _face(size,bold)
        if d.textlength(s,font=face)>width:
            while s and d.textlength(s+"…",font=face)>width:
                s=s[:-1]
            s+="…"
        stroke = 1 if bold and getattr(face,"path",None) is None else 0
        d.text((x,y),s,font=face,fill=fill,anchor="lt",stroke_width=stroke)
    # Compact shield and check, distinct from the large action icon.
    d.polygon([(55,37),(76,30),(97,37),(95,58),(88,70),(76,78),(64,70),(57,58)], fill=accent)
    d.line([(65,52),(73,60),(87,44)],fill="#101721",width=5)
    put(112,40,"TaliTrade",32,"#f5f7fa")
    put(285,42,"GUARDIAN",28,"#aab9ca",width=210)
    d.line((56,100,1028,100), fill="#36404b",width=2)
    put(56,128,label,30,accent)
    put(51,182,title,88,"#ffffff",width=742)
    put(56,278,action,41,"#e1e7ee",False,740)
    x,y=920,221
    def octagon(r):
        return [(x+round(r*math.cos(math.pi*(2*i+1)/8)),
                 y+round(r*math.sin(math.pi*(2*i+1)/8))) for i in range(8)]
    if notice.kind in ("limit","stop","critical","halt"):
        d.polygon(octagon(112),fill=accent)
        d.polygon(octagon(102),outline="#ffffff",width=4)
        d.rounded_rectangle((858,207,982,235),radius=7,fill="white")
    else:
        d.ellipse((825,126,1015,316),fill=tint(.20),outline=accent,width=7)
        if notice.kind=="loss":
            for a in (883,932):
                d.rounded_rectangle((a,177,a+25,265),radius=6,fill=accent)
        elif notice.kind in ("near","risk"):
            d.rounded_rectangle((911,169,929,232),radius=8,fill=accent)
            d.ellipse((909,248,931,270),fill=accent)
        else:
            d.line([(875,219),(906,250),(963,191)],fill=accent,width=16,joint="curve")
    d.rectangle((13,350,1080,442),fill=tint(.10))
    put(56,379,notice.reason,36,accent,width=620)
    put(715,382,notice.context,30,"#eef3fb",width=326)
    if footer:
        put(56,460,notice.stamp or "Time unavailable",26,"#b1bfd0",False,490)
        put(715,460,"No orders blocked",26,"#b1bfd0",False,326)
    out=BytesIO()
    img.save(out,format="PNG")
    return out.getvalue()


async def photo(notice):
    try:
        return await asyncio.to_thread(render,notice)
    except Exception:
        log.warning("Guardian card unavailable. Using caption only.")
        return None


async def send(bot, client, uid, notice, markup=None):
    data = {"chat_id":uid,"parse_mode":"HTML"}
    if markup:
        data["reply_markup"]=markup
    png = await photo(notice)
    if png:
        try:
            photo_data = data if isinstance(notice, ShadowNotice) else {**data, "caption": notice.caption}
            return await bot.api(client,"sendPhoto",data=photo_data,
                                 files={"photo":("guardian.png",png,"image/png")})
        except bot.TelegramApiError as exc:
            # Only a confirmed media rejection can fall back. A timeout might have delivered.
            if exc.error_code != 400:
                raise
    return await bot.api(client,"sendMessage",data={**data,"text":notice.caption,
                                                   "disable_web_page_preview":"true"})
