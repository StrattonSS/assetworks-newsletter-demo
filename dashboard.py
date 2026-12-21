import sqlite3,json,html,datetime,urllib.parse,time,threading,pathlib
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from zoneinfo import ZoneInfo
DB=pathlib.Path(__file__).with_name('marketing.db')
def db():
 c=sqlite3.connect(DB);c.row_factory=sqlite3.Row;return c
def setup():
 with db() as c:
  c.execute("CREATE TABLE IF NOT EXISTS drafts(id INTEGER PRIMARY KEY,subject TEXT, intro TEXT, stories TEXT,status TEXT,scheduled TEXT,notes TEXT)")
  if not c.execute('SELECT 1 FROM drafts').fetchone():c.execute('INSERT INTO drafts(subject,intro,stories,status,notes) VALUES(?,?,?,?,?)',('Campus Facilities: This Week','Ideas for campus facilities teams.',json.dumps([{'heading':'Is Your Campus Facilities Data Ready for AI?','summary':'Explore how facilities data quality affects AI readiness.','url':'https://www.goassetworks.com/blog'}]),'pending',''))
def e(s):return html.escape(str(s or ''),quote=True)
def render(selected=None):
 with db() as c:rows=c.execute('SELECT * FROM drafts ORDER BY id DESC').fetchall()
 if not rows:return '<p>No drafts yet</p>'
 r=next((x for x in rows if str(x['id'])==str(selected)),rows[0]);id=r['id'];status=r['status']
 menu=''.join('<a class="item" href="/?id='+str(x['id'])+'">'+e(x['subject'])+' <small>'+e(x['status'])+'</small></a>' for x in rows)
 stories=''.join('<article><h3>'+e(x['heading'])+'</h3><p>'+e(x['summary'])+'</p><a target="_blank" rel="noopener" href="'+e(x['url'])+'">View source</a></article>' for x in json.loads(r['stories']))
 form='<form method="post" action="/action"><input type="hidden" name="id" value="'+str(id)+'">'
 if status in ('pending','rejected'):form+='<label>Reviewer notes<textarea name="notes">'+e(r['notes'])+'</textarea></label><button name="action" value="approve">Approve</button><button name="action" value="reject">Request revisions</button>'
 elif status=='approved':form+='<label>Send date and time (Eastern)<input type="datetime-local" name="when" required></label><button name="action" value="schedule">Schedule</button>'
 elif status=='scheduled':form+='<p>Scheduled UTC: '+e(r['scheduled'])+'</p><button name="action" value="unschedule">Cancel schedule</button>'
 else:form+='<p>Scheduled time reached. Ready for delivery. No email was sent.</p>'
 form+='</form>'
 upload='<form method="post" action="/import"><label>Paste editorial_report.json contents<textarea name="json" required placeholder="Paste agent JSON here"></textarea></label><button>Import agent draft</button></form>'
 style='<style>body{font:16px system-ui;background:#edf3f7;color:#18374a;margin:0}header{background:#12445e;color:white;padding:24px}main{max-width:1100px;margin:25px auto;padding:0 16px;display:grid;grid-template-columns:290px 1fr;gap:20px}.card{background:white;border-radius:12px;padding:22px;margin-bottom:18px;box-shadow:0 2px 10px #2342}.item{display:block;padding:12px;border-bottom:1px solid #ddd;color:#12445e;text-decoration:none}small{display:block;color:#577}article{border-top:1px solid #ddd;padding:10px 0}button{background:#087ba7;border:0;color:white;border-radius:6px;padding:11px 16px;margin:8px 8px 8px 0;cursor:pointer}textarea,input{display:block;box-sizing:border-box;width:100%;padding:10px;margin:8px 0 14px;border:1px solid #bbcbd4;border-radius:5px}textarea{min-height:85px}label{font-weight:bold}@media(max-width:700px){main{grid-template-columns:1fr}}</style>'
 return '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Editorial Desk</title>'+style+'<header><h1>AssetWorks Facilities | Editorial Desk</h1>Marketing review and scheduling · Local demo · No customer sending</header><main><aside class="card"><h2>Review queue</h2>'+menu+'</aside><section><div class="card"><h2>'+e(r['subject'])+'</h2><p>Status: <strong>'+e(status)+'</strong></p><p>'+e(r['intro'])+'</p>'+stories+'</div><div class="card"><h2>Approval & scheduling</h2>'+form+'</div><div class="card"><h2>Import AI-generated newsletter</h2>'+upload+'</div></section></main></html>'
def import_draft(raw):
 data=json.loads(raw);d=data.get('draft',data);stories=d['stories']
 if not 1<=len(stories)<=5:raise ValueError('Expected 1-5 stories')
 cleaned=[]
 for s in stories:
  url=s['url']
  if not url.startswith('https://www.goassetworks.com/blog'):raise ValueError('Only official blog URLs allowed')
  cleaned.append({'heading':str(s['heading'])[:180],'summary':str(s['summary'])[:1200],'url':url})
 with db() as c:c.execute('INSERT INTO drafts(subject,intro,stories,status,notes) VALUES(?,?,?,?,?)',(str(d['subject'])[:180],str(d['intro'])[:1600],json.dumps(cleaned),'pending',''))
def tick():
 while True:
  with db() as c:c.execute("UPDATE drafts SET status='ready_for_delivery' WHERE status='scheduled' AND scheduled<=?",(datetime.datetime.now(datetime.timezone.utc).isoformat(),))
  time.sleep(10)
class Handler(BaseHTTPRequestHandler):
 def reply(self,s,status=200):
  b=s.encode();self.send_response(status);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):self.reply(render(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get('id',[None])[0]))
 def do_POST(self):
  try:
   size=int(self.headers.get('Content-Length','0'))
   if size>1000000:raise ValueError('Input too large')
   p=urllib.parse.parse_qs(self.rfile.read(size).decode())
   if self.path=='/import':import_draft(p['json'][0])
   elif self.path=='/action':
    id=int(p['id'][0]);action=p['action'][0]
    with db() as c:
     r=c.execute('SELECT * FROM drafts WHERE id=?',(id,)).fetchone()
     if r is None:raise ValueError('Unknown draft')
     if action in ('approve','reject') and r['status'] in ('pending','rejected'):
      c.execute('UPDATE drafts SET status=?,notes=? WHERE id=?',('approved' if action=='approve' else 'rejected',p.get('notes',[''])[0],id))
     elif action=='schedule' and r['status']=='approved':
      when=datetime.datetime.fromisoformat(p['when'][0]).replace(tzinfo=ZoneInfo('America/New_York')).astimezone(datetime.timezone.utc)
      if when<=datetime.datetime.now(datetime.timezone.utc):raise ValueError('Choose a future time')
      c.execute('UPDATE drafts SET status=?,scheduled=? WHERE id=?',('scheduled',when.isoformat(),id))
     elif action=='unschedule' and r['status']=='scheduled':c.execute('UPDATE drafts SET status=?,scheduled=NULL WHERE id=?',('approved',id))
     else:raise ValueError('Invalid approval state transition')
   else:raise ValueError('Unknown action')
   self.send_response(303);self.send_header('Location','/');self.end_headers()
  except Exception as ex:self.reply('<h2>Action failed</h2><p>'+e(ex)+'</p><a href="/">Back</a>',400)
if __name__=='__main__':
 setup();threading.Thread(target=tick,daemon=True).start();print('Dashboard: http://127.0.0.1:8765');ThreadingHTTPServer(('127.0.0.1',8765),Handler).serve_forever()
