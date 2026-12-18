from pathlib import Path
import sys
import hashlib
baseline = Path(sys.argv[1]).read_bytes()
assert hashlib.sha1(b"blob "+str(len(baseline)).encode()+b"\0"+baseline).hexdigest()=="7166ad40335462d9e9d9dddbf8b3ab086b577a6f", "Use the exact approved handoff baseline"
src = baseline.decode("utf-8")
base = Path(__file__).parent
def replace(old,new):
    global src
    assert src.count(old)==1, f"Expected unique baseline marker: {old[:80]}"
    src=src.replace(old,new,1)
replace('</style></head>', '\n/* BEGIN TRIS visual studio */\n'+(base/'visual-studio.css').read_text()+'\n/* END TRIS visual studio */\n</style></head>')
replace(" case 'whyLearn':coachOptions();break", """ case 'visualStudio':tvOpen();break
 case 'tvAsk':tvSetPrompt($('#tv-question').value);break
 case 'tvPrompt':tvSetPrompt(tvPrompts[+idx]??'');break
 case 'tvMode':if(idx==='account'||idx==='catalog'){tvMode=idx;tvParams={};tvRefresh(true)}break
 case 'tvExport':tvCSV();break
 case 'whyLearn':coachOptions();break""")
replace("menu('learn','Learning preferences','TRIS suggestions and topic focus','whyLearn')+", "menu('learn','Learning preferences','TRIS suggestions and topic focus','whyLearn')+\n menu('intelligence','IntelliTrade','Explore visual responses from this sample','visualStudio')+")
replace("+action('Why this?','whyLearn')+'</div>'", "+action('Why this?','whyLearn')+action('Ask IntelliTrade','visualStudio')+'</div>'")
# Add only the existing Learn coach's action, not the Home compact coach card.
replace("(rec.kind==='Learning path'?'':action('Skip','skipLesson'))+'</div></section>'", "(rec.kind==='Learning path'?'':action('Skip','skipLesson'))+(!compact?action('Ask IntelliTrade','visualStudio'):'')+'</div></section>'")
replace("action('Try a sample replay','coachReplay'))", "action('Try a sample replay','coachReplay')+action('Ask IntelliTrade','visualStudio'))")
replace("\nrender()\n\nfunction firstVisit()", "\n/* BEGIN TRIS visual engine */\n"+(base/'visual-engine.js').read_text()+"\n"+(base/'account-reader.js').read_text()+'\n'+(base/'visual-studio.js').read_text()+"\n/* END TRIS visual engine */\nrender()\n\nfunction firstVisit()")
Path(sys.argv[2]).write_text(src)
