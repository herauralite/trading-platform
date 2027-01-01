"""Run the same three independent turnover assertions with an extra simulated
owned read model. Keep the original tests unmodified in their own shards."""
from pathlib import Path
import json
import pytest
from tests import test_fp_fifth as fifth
from tests.test_fp_fourth import base, ctx, pytestmark  # noqa: F401

@pytest.mark.parametrize("turn", ["stop and reverse", "into another symbol", "two into one"])
@pytest.mark.parametrize("ticks", [False, True])
def test_owned_turnover(ctx, monkeypatch, turn, ticks):
    worker = Path("../source374/extension/background.js").read_text()
    symbol, price = ("US30","41990.5") if turn == "stop and reverse" else ("XAUUSD","42000.5")
    stub = """
;(() => {
  const old = chrome.runtime.sendMessage;
  chrome.runtime.id = "fixture";
  const verify = (() => {
    const noop = {addListener(){}};
    const chrome = {runtime:{onInstalled:noop,onMessage:noop,onMessageExternal:noop},
      storage:{local:{get:async()=>({tali_session_token:"fixture"})}}};
    const fetch = async (url, options) => {
      if (options.method !== 'GET') throw Error('read only');
      const at = new Date().toISOString();
      const state = {status:'fresh',last_success_at:at,last_attempt_at:at};
      const snapshot = {connection:{id:23,status:'active',currency:'USD'},server_time:at,
        freshness:{summary:state,positions:state},
        summary:{balance:'94800',equity:'94800',profit:'0',fetched_at:at},
        positions:[{symbol:SYMBOL,side:'SELL',open_price:PRICE,volume:'1',profit:'-12.5'}]};
      return {ok:true,json:async()=>url.endsWith('/23/snapshot')?snapshot:
        {connections:[{id:23,login:'1000001',platform_host:'mtr-platform.fundingpips.com',status:'active'}]}};
    };
    WORKER
    return taliRelay;
  })();
  chrome.runtime.sendMessage = m => m.op === 'confirmTurnover' ? verify(m) : old(m);
})();
"""
    if ticks:
        stub = stub.replace("equity:'94800',profit:'0'", "equity:'94790.25',profit:'-9.75'").replace("profit:'-12.5'", "profit:'-9.75'")
    monkeypatch.setattr(base, "STUB", base.STUB + stub.replace("SYMBOL",json.dumps(symbol)).replace("PRICE",json.dumps(price)).replace("WORKER",worker))
    fifth.test_open_X1_a_true_turnover_keeps_being_watched(ctx, turn)
