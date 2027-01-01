"""Run real extension polls on a local synthetic broker page with deferred browser storage."""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("content", type=Path)
parser.add_argument("--chromium", required=True)
parser.add_argument("--expect", choices=("inversion", "serialized"), required=True)
args = parser.parse_args()
source = args.content.read_text(encoding="utf-8")
fixture = r"""
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'">
<pre id="broker"></pre><output id="result"></output>
<script>
const reads=[], emitted=[], sleep=ms=>new Promise(resolve=>window.setTimeout(resolve,ms));
window.chrome ??= {};
chrome.storage={local:{get:()=>new Promise(resolve=>reads.push(resolve))},onChanged:{addListener(){}}};
chrome.runtime={sendMessage:async msg=>{
  if(msg.op==='data') emitted.push(structuredClone(msg.payload));
  return {ok:true,status:200,body:{}};
}};
</script><script>SOURCE</script>
<script>
(async()=>{
  const page=rows=>{
    broker.textContent='Balance 10000.00\nEquity 10000.00\nProfit 2.00\nOpen Positions\n'+rows.length+'\n'+
      rows.map(s=>s+'\nBuy\n1\n42.00\n2.00').join('\n');
  };
  detectAccountConfig=()=>({accountId:'FP-1000001',accountType:'2step_eval',accountTypeSource:'reported',
    accountSize:10000,accountSizeSource:'reported',limits:{dailyLoss:500,overallLoss:1000}});
  page(['US30']);
  const start=Date.now(), first=poll();
  await sleep(25);
  page(['US30','EURUSD']);
  const second=poll();
  if(reads.length===2) reads[1]({tali_telegram_uid:'5550001'});
  await second;
  await sleep(30);
  reads[0]({tali_telegram_uid:'5550001'});
  await first;
  if(emitted.length===1) await poll();
  result.textContent=JSON.stringify(emitted.map(p=>({
    symbols:p.positions.map(row=>row.symbol), count:p.openPositionCount,
    stamp_ms:Date.parse(p.timestamp)-start
  })));
})().catch(e=>result.textContent='ERROR '+e.message);
</script>
"""
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    page = root / "probe.html"
    page.write_text(fixture.replace("SOURCE", source), encoding="utf-8")
    run = subprocess.run([args.chromium, "--headless", "--disable-gpu", "--disable-background-networking",
                          "--no-first-run", "--no-default-browser-check", "--user-data-dir="+str(root/"profile"),
                          "--virtual-time-budget=500", "--dump-dom", page.as_uri()],
                         capture_output=True, timeout=45, check=True)
    result = re.search(rb'<output id="result">([^<]*)</output>', run.stdout).group(1)
    print(result.decode())
    rows = json.loads(result)
    expected = [2, 1] if args.expect == "inversion" else [1, 2]
    assert [r["count"] for r in rows] == [len(r["symbols"]) for r in rows] == expected
    assert rows[0]["stamp_ms"] < rows[1]["stamp_ms"]
    if args.expect == "serialized":
        assert rows[0]["stamp_ms"] < 25
