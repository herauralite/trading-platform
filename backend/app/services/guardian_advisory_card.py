"""Private behavioral notices. Only the existing review route, never a trade action."""
import html
import json
from decimal import Decimal
from io import BytesIO

from PIL import Image, ImageDraw

from app.services.guardian_cards import Notice, _face

REVIEW = "https://talitrade.com/founder-beta#guardian-review"
MARKUP = json.dumps({"inline_keyboard": [[{"text": "Open Guardian", "url": REVIEW}]]})
STYLE = {
    "cooldown": ("#FFBF63", "LOSS STREAK", "Pause new entries"),
    "personal_cap": ("#FF7975", "PERSONAL LOSS CAP", "Stop for the day"),
    "recovery_giveback": ("#53DECA", "RECOVERY GIVEBACK", "Protect the recovery"),
    "rapid_reversal": ("#FFAB7C", "RAPID REVERSAL", "Review your plan"),
}


class Advisory(Notice):
    def __new__(cls, message, events, suffix, pnl, deadline, *, test=False):
        # Preserve all simultaneous causes in the notification, including text fallback.
        event = max(events, key=lambda e: {
            "personal_cap": 4, "recovery_giveback": 3, "rapid_reversal": 2, "cooldown": 1
        }[e.kind])
        item = str.__new__(cls, message)
        item.kind, item.test = event.kind, test
        item.suffix, item.deadline = suffix, deadline
        item.markup = MARKUP
        badge = "TEST ONLY · " if test else ""
        item.caption = "<b>" + badge + html.escape(message.split("\n", 1)[0]) + "</b>\n" + html.escape(message.split("\n", 1)[1])
        info = event.details
        if event.kind == "recovery_giveback":
            lost, recovered = Decimal(info["given_back"]), Decimal(info["recovery"])
            item.metric = f"${lost:,.2f}"
            item.detail = f"of ${recovered:,.2f} recovered"
        elif event.kind == "rapid_reversal":
            item.metric, item.detail = "Within 90s", "opposite entry after a loss"
        else:
            item.metric = ("−" if pnl < 0 else "") + f"${abs(pnl):,.2f}"
            item.detail = "closed P&L today"
            if event.kind == "cooldown":
                item.detail += f"  ·  {info['losses']} consecutive losses"
            else:
                item.detail += f"  ·  ${Decimal(info['cap_cents']) / 100:,.2f} cap"
        return item

    def image(self):
        accent, label, title = STYLE[self.kind]
        img = Image.new("RGB", (1080, 600), "#101C2B")
        draw = ImageDraw.Draw(img)
        rgb = bytes.fromhex(accent[1:])
        for radius in range(550, 0, -5):
            color = tuple(int(v + (c-v)*.2*(1-radius/550)**2) for v,c in zip((16,28,43),rgb))
            draw.ellipse((963-radius,62-radius,963+radius,62+radius),fill=color)
        draw.rectangle((0,0,12,600),fill=accent)

        def put(x,y,value,size,color="#F6FAFF",width=960,bold=True):
            while size > 27 and draw.textlength(value,font=_face(size,bold)) > width:
                size -= 1
            if draw.textlength(value,font=_face(size,bold)) > width:
                raise ValueError("Use complete text fallback")
            draw.text((x,y),value,anchor="lt",font=_face(size,bold),fill=color)

        draw.polygon([(57,41),(81,33),(105,41),(102,68),(93,81),(81,89),(69,81),(60,68)], fill=accent)
        draw.line([(69,58),(78,67),(94,49)],fill="#101C2B",width=5)
        put(121,44,"TaliTrade   /   Guardian",34)
        put(716,46,"ADVISORY  •"+self.suffix,31,accent,width=318)
        draw.line((58,115,1025,115),fill="#425368",width=2)
        put(58,148,("TEST ONLY   /   " if self.test else "")+label,34,accent)
        put(54,213,title,76)
        put(55,325,self.metric,59,accent,width=390)
        put(463,339,self.detail,34,width=560,bold=False)
        draw.rounded_rectangle((53,427,1027,511),radius=18,fill="#233347")
        put(79,451,"Pause until "+self.deadline if self.deadline else "Check your plan before re-entry",38,width=912)
        put(58,546,"Estimated  ·  No entries blocked or trades changed",31,"#BFCEE0",bold=False)
        stream = BytesIO()
        img.save(stream, format="PNG", optimize=True)
        return stream.getvalue()
