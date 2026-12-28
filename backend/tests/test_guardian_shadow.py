from decimal import Decimal as D

import pytest

from app.services import guardian_shadow as shadow


def position(side="BUY", mark=110, stop=90):
    return dict(side=side, symbol="TEST", open_price=D(100), volume=D(1),
                current_price=D(mark), sl_price=D(stop), trailing_distance=None)


@pytest.mark.parametrize("sign", [1,-1])
def test_shadow_levels(sign):
    def step(gain, prior, distance=-10):
        return shadow.propose(position("BUY" if sign==1 else "SELL", 100+sign*gain,
                                       100+sign*distance), prior)
    state, msg = step(9, {})
    assert not msg
    state, msg = step(10, state)
    assert "Simulated 100" in msg
    assert not step(10, state)[1]
    state, msg = step(15, state)
    assert str(100+sign*10) in msg
    assert not step(15, state, 12)[1]
    assert not step(14, state)[1]
    state, msg = step(9, state)
    assert state["stopped"] and not msg
    assert not step(30, state)[1]


def test_shadow_unusable():
    for value in [0, D("NaN"), D("Infinity"), -1]:
        assert shadow.propose(position(stop=value), {}) == ({}, None)
    assert not shadow.propose(position(stop=101), {})[1]
    assert not shadow.propose(position("UNKNOWN"), {})[1]


def test_shadow_session(monkeypatch):
    for key in ("ENABLED", "ACCOUNTS"):
        monkeypatch.delenv("TALITRADE_GUARDIAN_PRO_EXECUTION_"+key, raising=False)
    monkeypatch.setattr(shadow.time,"time", lambda: 1800000000)
    for raw in ("", "1234", "1234:1800000001", "1234:1799913600", "1234:1800000000 "):
        monkeypatch.setenv(shadow.FLAG, raw)
        assert not shadow.session()
    monkeypatch.setenv(shadow.FLAG, "1234:1800000000")
    assert shadow.session() == ("1234",1800000000)
    monkeypatch.setenv("TALITRADE_GUARDIAN_PRO_EXECUTION_ENABLED","true")
    assert not shadow.session()
