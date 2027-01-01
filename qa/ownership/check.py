from playwright.sync_api import sync_playwright
from pathlib import Path
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND'])
 for version in ['original/content.js','content.js']:
  for flat in [False,True]:
   for first in [False,True]:
    page=b.new_page()
    page.route('**/*',lambda r:r.abort())
    page.set_content('<header style="white-space:pre"></header><section style="white-space:pre"></section>')
    page.evaluate("""() => {
      window.out=[]; window.mockBrowser={runtime:{id:'fake',sendMessage:async m=>{
        if(m.op==='data')out.push(structuredClone(m.payload))
        return {ok:true,status:200,body:m.op==='confirmTurnover'?{confirmed:false}:{}}
      }},storage:{local:{get:async()=>({})}}}
    }""")
    page.add_script_tag(content="const chrome=window.mockBrowser;\n"+Path(version).read_text().split('// ─── Boot')[0])
    def sample(uid,value,owner=None):
     return page.evaluate(r"""async ([id,b,owner,flat])=>{
       document.querySelector('header').textContent='2-Step Phase 1 100K\nAccount '+id
       const panel=document.querySelector('section')
       if(owner)panel.dataset.accountId=owner;else delete panel.dataset.accountId
       panel.textContent='Balance '+b+'\nEquity '+b+'\nProfit 0\nOpen Positions '+(flat?'0':'1\nXAUUSD\nBuy\n1\n42000\n0')
       await poll()
       return [out.at(-1)?.balance, out.at(-1)?.alerts?.length,out.at(-1)?.closedTrades?.length]
     }""",[uid,value,owner,flat])
    start=sample(1000001,100000)
    mid=[sample(1000002 if first else 1000001,94500) for _ in range(3)]
    end=sample(1000002,99600,1000002)
    print(version,flat,first,start,mid,end,flush=True)
    if version=='content.js':
     assert all(v==[None,0,0] for v in [start,*mid])
     assert end==[99600,0,0]
    else:
     assert start[0]==100000 and mid[-1][0]==94500
    page.close()
 b.close()
