"""Adapted scenario, no bypass of the candidate's confirmation check.
Model a second complete read with the same data between successive scans.
Never mark an outage fresh. Raw probes and the real-time replay are separate.
"""
import pytest

@pytest.fixture(autouse=True)
def second_read(monkeypatch, request):
    telegram = request.module.Telegram
    original = telegram.scan

    async def refreshed(self, times=3):
        result = await original(self,1)
        await self.sql("UPDATE mtapi_account_summary SET fetched_at=now() WHERE fetched_at>now()-interval '60 seconds'")
        await self.sql("UPDATE mtapi_sync_state SET last_success_at=now(),last_attempt_at=now(),snapshot_at=now() WHERE last_success_at>now()-interval '60 seconds'")
        return result + await original(self,max(1,times-1))

    monkeypatch.setattr(telegram,"scan",refreshed)
