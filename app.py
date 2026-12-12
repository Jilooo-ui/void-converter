import os,re,tempfile,uuid,threading,time,shutil
from urllib.parse import urlparse
from flask import Flask,request,jsonify,send_file,render_template_string
import yt_dlp
app=Flask(__name__)
jobs={}; lock=threading.Lock()
def work(i,url,kind,q):
 j=jobs[i]
 def hook(d):
  if d['status']=='downloading':
   total=d.get('total_bytes') or d.get('total_bytes_estimate') or 1
   j.update(progress=min(94,int(100*d.get('downloaded_bytes',0)/total)),status='Downloading')
  elif d['status']=='finished': j.update(status='Processing',progress=95)
 try:
  opts={'outtmpl':j['dir']+'/media.%(ext)s','noplaylist':True,'progress_hooks':[hook],'max_filesize':250*1024*1024,'socket_timeout':20,'retries':2,'quiet':True}
  if kind=='mp3': opts.update(format='bestaudio/best',postprocessors=[{'key':'FFmpegExtractAudio','preferredcodec':'mp3','preferredquality':q}])
  else: opts.update(format=f'bestvideo[height<={q}][ext=mp4]+bestaudio[ext=m4a]/best[height<={q}][ext=mp4]',merge_output_format='mp4')
  with yt_dlp.YoutubeDL(opts) as y:
   info=y.extract_info(url,download=False)
   if (info.get('duration') or 0)>1200 or info.get('is_live'): raise ValueError('Only non-live videos up to 20 minutes are supported.')
   y.download([url])
  path=os.path.join(j['dir'],'media.'+kind)
  if not os.path.isfile(path): raise ValueError('No output file was produced. Try another quality.')
  j.update(status='Ready',progress=100,path=path,name=re.sub(r'[^\w .-]','_',info.get('title','video'))[:100]+'.'+kind)
 except Exception as e: j.update(status='Error',error=str(e)[:500])
 finally: j['finished']=time.time()
@app.post('/api/jobs')
def start():
 d=request.get_json(silent=True) or {}; url=str(d.get('url','')); kind=d.get('kind'); q=str(d.get('quality'))
 try: u=urlparse(url); valid=u.scheme=='https' and u.hostname in ('youtube.com','www.youtube.com','m.youtube.com','youtu.be') and not u.username and not u.password and u.port in (None,443)
 except ValueError: valid=False
 if not valid or kind not in ('mp4','mp3') or q not in ({'360','480','720','1080','1440','2160'} if kind=='mp4' else {'128','192','320'}) or d.get('permission') is not True: return jsonify(error='Enter a valid YouTube HTTPS link and confirm permission.'),400
 with lock:
  for k,v in list(jobs.items()):
   if time.time()-v.get('finished',time.time())>900: shutil.rmtree(v['dir'],ignore_errors=True); del jobs[k]
  if sum(v['status'] not in ('Ready','Error') for v in jobs.values())>=2 or len(jobs)>=20: return jsonify(error='Server busy. Try again later.'),429
  i=uuid.uuid4().hex; jobs[i]={'dir':tempfile.mkdtemp(),'status':'Starting','progress':0}; threading.Thread(target=work,args=(i,url,kind,q),daemon=True).start()
 return jsonify(id=i)
@app.get('/api/jobs/<i>')
def status(i):
 j=jobs.get(i)
 if not j:return jsonify(error='Job expired'),404
 return jsonify({k:v for k,v in j.items() if k in ('status','progress','error','name')})
@app.get('/api/jobs/<i>/download')
def download(i):
 j=jobs.get(i)
 if not j or j['status']!='Ready':return 'Not ready',404
 return send_file(j['path'],as_attachment=True,download_name=j['name'])
@app.get('/')
def home():return open(os.path.join(os.path.dirname(__file__),'index.html')).read()
