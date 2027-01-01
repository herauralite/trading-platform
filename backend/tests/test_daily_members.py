from app.services import telegram_limits as limits


def test_named_daily_only(monkeypatch):
    monkeypatch.delenv(limits.FLAG, raising=False)
    monkeypatch.setattr(limits.config, "worker_enabled", lambda: True)
    monkeypatch.setattr(limits.setup, "enabled", lambda: True)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN","synthetic")
    for raw in ("", "all","123,all","123,", "0123","123, 02", "１２３","*", "123,456x"):
        monkeypatch.setenv(limits.DAILY_MEMBERS,raw)
        assert not limits.daily_members()
        assert not limits.running("123")
    monkeypatch.setenv(limits.DAILY_MEMBERS,"123, 456")
    assert limits.running("123") and limits.running("456")
    assert not limits.running("1234")
    assert not limits.released("123")
    assert not limits.cohort()
    monkeypatch.setenv(limits.FLAG,"789")
    assert limits.running("789") and limits.running("123")
    assert not limits.released("456")
    monkeypatch.delenv(limits.DAILY_MEMBERS)
    assert not limits.running("123")


def test_named_members_do_not_grant_reset_eligibility(monkeypatch):
    monkeypatch.setenv(limits.DAILY_MEMBERS, "123,456")
    monkeypatch.setenv(limits.config.FIRM_RESET_PILOT_VAR, "7:123,8:456")
    assert limits.config.firm_reset_enabled(7, "123")
    assert limits.config.firm_reset_enabled(8, "456")
    assert not limits.config.firm_reset_enabled(7, "456")
    assert not limits.config.firm_reset_enabled(8, "123")
    assert not limits.config.firm_reset_enabled(9, "456")
