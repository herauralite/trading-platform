"""Guardian pilot. Synthetic data only."""
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
from app.services import guardian_alerts as g

now = datetime.now(timezone.utc)
since = now - timedelta(hours=1)


def trade(start, end, net="-1", symbol="INDEX"):
    return dict(open_time=now+timedelta(seconds=start),close_time=now+timedelta(seconds=end),
                symbol=symbol,side="BUY",position_id=str(start),volume=Decimal("1"),net_profit=Decimal(net))


def test_private_only(monkeypatch):
    for bad in ("", "1,2", "global", "true", "0", "-77"):
        monkeypatch.setenv(g.discipline.ENV_FLAG,bad)
        assert g.owner() is None


def test_three_intervals_only():
    seq=[trade(-310,-260),trade(-224,-180),trade(-114,-10)]
    assert g.detect(seq,now,since)==[("INDEX",seq[-1]["close_time"])]
    for data in (seq[:2], seq+[trade(-9,-1)], [trade(-300,-235),trade(-250,-210),seq[-1]],
                 [trade(-300,-260,"-0.10"),trade(-300,-255,"-0.20"),trade(-300,-250,"0.30"),*seq[1:]],
                 [trade(-400,-315),*seq[1:]], [trade(-310,-260,symbol="OTHER"),*seq[1:]],
                 [dict(seq[0],volume=None),*seq[1:]]):
        assert not g.detect(data,now,since)
    # Another instrument closed at the same instant is not ambiguous. A repeated fill of one position is.
    assert g.detect([*seq,trade(-300,-10,"5","OTHER")],now,since)==[("INDEX",seq[-1]["close_time"])]
    assert not g.detect([*seq,seq[-1]],now,since)
    assert not g.detect([trade(-7000-i,-6990-i,"1") for i in range(g.MAX_FILLS)]+seq,now,since)
    assert not g.detect(seq,now+timedelta(minutes=4),since)
    assert not g.detect(seq,now,seq[1]["open_time"])
