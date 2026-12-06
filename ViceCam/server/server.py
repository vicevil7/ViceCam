"""ViceCam persistent control plane; bounded independent NVR/Tapo sessions."""
import hmac, json, os, re, secrets, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import nvr, tapo

PORTS = {**nvr.PORTS, 'TAPO': 18769}
CHANNELS = [*PORTS]
LOCK = threading.Lock()
AUTH_LOCK = threading.Lock()
STATES = {}

def summarize_result(channel,result,seconds):
    summary = {'state':'finished','result':result.get('Resultado'),'error':result.get('Error'), 'frames':result.get('FotogramasEnviados',result.get('UnidadesEnviadas',0)), 'seconds':result.get('TiempoRecepcionSegundos',0),'validated':bool(result.get('CanalValidado'))}
    summary['completed'] = bool(result.get('HTTPCierreCompleto') and not result.get('Error') and summary['frames']>=2 and summary['seconds']>=seconds-.1 and (channel=='TAPO' or result.get('Fin')=='LIMITE_TIEMPO'))
    if channel != 'TAPO':
        summary['diagnostic'] = {k:result.get(k) for k in ('Fin','FalloTimestamp','ExposicionTimestamp','CalidadDirecto','DuracionVideoMs')}
        if result.get('Error') in ('TIMESTAMP_EXTENDIDO_INCONSISTENTE','RELOJ_SALIDA_LIMITE'):
            # Only structured parser metadata; no video, credentials or tokens.
            print(json.dumps({'Diagnostico':'VICECAM-RTMP-30B','Canal':channel,'Error':result.get('Error'),'Detalle':summary['diagnostic']},ensure_ascii=True),flush=True)
    return summary

# 36B: SD-only shared origin, one-shot authenticated tickets, bounded queues.
import collections, select
SHARED = {}
JOIN_REJECTIONS = {}
MAX_QUEUE = 512*1024
MAX_UNIT = 256*1024
FLV_HEADER = b'FLV\x01\x01\x00\x00\x00\x09\x00\x00\x00\x00'

class OriginSink:
    """The existing workers emit exactly one HTTP header or chunk per sendall."""
    def __init__(self, stream, token):
        self.stream=stream;self.request=('GET /'+token+' HTTP/1.1\r\nHost: localhost\r\n\r\n').encode();self.started=False
    def settimeout(self, value):pass
    def recv(self,n):
        b,self.request=self.request[:n],self.request[n:];return b
    def close(self):pass
    def sendall(self,b):
        if self.stream.cancel.is_set():raise BrokenPipeError()
        if not self.started:
            if b.startswith(b'HTTP/1.1 502 '):return
            if not b.startswith(b'HTTP/1.1 200 OK\r\n') or b'Transfer-Encoding: chunked\r\n' not in b or not b.endswith(b'\r\n\r\n'):raise ValueError('ORIGEN_HTTP')
            self.started=True;return
        head,sep,body=b.partition(b'\r\n')
        if not sep or not re.fullmatch(b'[0-9a-fA-F]{1,8}',head):raise ValueError('ORIGEN_CHUNK')
        n=int(head,16)
        if n>MAX_UNIT or len(body)!=n+2 or not body.endswith(b'\r\n'):raise ValueError('ORIGEN_UNIDAD')
        if n:self.stream.publish(body[:-2])

class OriginListener:
    def __init__(self,sink):self.sink=sink;self.used=False
    def settimeout(self,value):pass
    def accept(self):
        if self.used:raise OSError('ORIGEN_DUPLICADO')
        self.used=True;return self.sink,('127.0.0.1',0)
    def close(self):pass

def close_socket(s):
    if s is None:return
    try:s.shutdown(socket.SHUT_RDWR)
    except OSError:pass
    try:s.close()
    except OSError:pass

class SharedOrigin:
    def __init__(self,channel,username,password,seconds):
        self.channel=channel;self.seconds=seconds;self.kind='h264' if channel=='TAPO' else 'flv'
        self.cv=threading.Condition();self.key=secrets.token_bytes(32);self.proof=self.credential(username,password)
        self.username=username;self.password=password;self.cancel=threading.Event();self.pending={};self.viewers={}
        self.done=False;self.config=None;self.header_seen=False;self.origin=None;self.source=None;self.started=False;self.total=0;self.peak=0;self.dropped=0;self.normal=False;self.attempts=0;self.connections=0
        self.listener=socket.socket()
        try:
            self.listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            self.listener.bind(('0.0.0.0',PORTS[channel]));self.listener.listen(4);self.listener.settimeout(.25)
        except BaseException:self.listener.close();raise
    def credential(self,u,p):return hmac.digest(self.key,json.dumps([u,p],ensure_ascii=False).encode(),'sha256')
    def reserve(self,u,p,seconds):
        with self.cv:
            if self.done or self.cancel.is_set():raise RuntimeError('ORIGEN_CERRANDO')
            if not hmac.compare_digest(self.proof,self.credential(u,p)):raise RuntimeError('CREDENCIAL_NO_COINCIDE')
            if seconds!=self.seconds:raise RuntimeError('DURACION_DISTINTA')
            if len(self.pending)+len(self.viewers)>=2:raise RuntimeError('LIMITE_VISORES')
            token=secrets.token_hex(16);self.pending[token]=time.monotonic()+60
            return {'channel':self.channel,'port':PORTS[self.channel],'path':'/'+token+'/'+self.channel,'seconds':seconds,'quality':'SD'}
    def snapshot(self):
        with self.cv:return {'viewers':len(self.viewers),'pending_viewers':len(self.pending),'origin_connections':self.connections,'origin_attempts':self.attempts,'shared':True,'peak_viewers':self.peak}
    def check_empty(self):
        # Called under cv. The camera socket is shut down only after last ticket/viewer.
        if not self.viewers and not self.pending and not self.done:
            self.cancel.set();close_socket(self.source);self.cv.notify_all()
    def drop(self,token):
        with self.cv:
            v=self.viewers.pop(token,None)
            if v:close_socket(v['socket'])
            self.check_empty();self.cv.notify_all()
    def dial(self,*args):
        with self.cv:
            if self.cancel.is_set():raise BrokenPipeError()
            self.attempts+=1
        s=nvr.dial_nvr(self.channel) if self.kind=='flv' else socket.create_connection((tapo.HOST,tapo.PORT),timeout=5)
        with self.cv:
            if self.cancel.is_set():close_socket(s);raise BrokenPipeError()
            self.source=s;self.connections+=1
        return s
    def put(self,v,b):
        if v['bytes']+len(b)>MAX_QUEUE or len(v['q'])>=128:return False
        v['q'].append(b);v['bytes']+=len(b);return True
    def publish(self,b):
        if not 0<len(b)<=MAX_UNIT:raise ValueError('UNIDAD_LIMITE')
        config=False;key=False
        if self.kind=='flv':
            if not self.header_seen:
                if b!=FLV_HEADER:raise ValueError('FLV_CABECERA')
                self.header_seen=True;return
            if len(b)<15 or int.from_bytes(b[1:4],'big')+15!=len(b) or int.from_bytes(b[-4:],'big')!=len(b)-4:raise ValueError('FLV_TAG')
            if b[0]!=9 or len(b)<20 or b[11]&15!=7:return
            config=b[12]==0;key=(b[11]>>4)==1 and b[12]==1
        else:
            types={m[1][0]&31 for m in re.finditer(rb'\x00\x00(?:\x00)?\x01([^\x00])',b)}
            key={5,7,8}.issubset(types)
        with self.cv:
            if self.cancel.is_set():raise BrokenPipeError()
            if config:self.config=b
            for token,v in list(self.viewers.items()):
                if v['waiting']:
                    if not key or self.kind=='flv' and self.config is None:continue
                    if self.kind=='flv' and not self.put(v,FLV_HEADER+self.config):self.dropped+=1;self.drop(token);continue
                    v['waiting']=False
                if not self.put(v,b):self.dropped+=1;self.drop(token)
            self.cv.notify_all()
    def serve_viewer(self,token,v):
        s=v['socket'];sent=False
        try:
            s.settimeout(3)
            while True:
                with self.cv:
                    if token not in self.viewers:return
                    if not v['q'] and not self.done:self.cv.wait(.25)
                    if token not in self.viewers:return
                    b=v['q'].popleft() if v['q'] else None
                    if b is not None:v['bytes']-=len(b)
                    done=self.done;normal=self.normal
                if b is not None:
                    if not sent:
                        typ='video/x-flv' if self.kind=='flv' else 'video/h264'
                        s.sendall(('HTTP/1.1 200 OK\r\nContent-Type: '+typ+'\r\nTransfer-Encoding: chunked\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n').encode());sent=True
                    s.sendall(('%x\r\n'%len(b)).encode()+b+b'\r\n')
                elif done:
                    if not sent:s.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                    elif normal:s.sendall(b'0\r\n\r\n')
                    return
                else:
                    # No data expected from an HTTP viewer after its GET.
                    if select.select([s],[],[],0)[0] and not s.recv(1,socket.MSG_PEEK):return
        except (OSError,ValueError):pass
        finally:self.drop(token)
    def admit(self,s):
        admitted=False
        try:
            buf=bytearray();deadline=time.monotonic()+3
            while b'\r\n\r\n' not in buf:
                s.settimeout(max(.01,deadline-time.monotonic()));b=s.recv(1024)
                if not b or len(buf)+len(b)>8192 or time.monotonic()>deadline:return
                buf.extend(b)
            line=bytes(buf).split(b'\r\n',1)[0]
            m=re.fullmatch(rb'GET /([a-f0-9]{32})/'+self.channel.encode()+rb' HTTP/1\.[01]',line)
            if not m:return
            token=m[1].decode()
            with self.cv:
                if self.done or self.cancel.is_set() or self.pending.get(token,0)<time.monotonic():return
                del self.pending[token];v={'socket':s,'q':collections.deque(),'bytes':0,'waiting':True};self.viewers[token]=v;self.total+=1;self.peak=max(self.peak,len(self.viewers))
                t=threading.Thread(target=self.serve_viewer,args=(token,v),daemon=True);t.start();admitted=True
                if not self.started:
                    self.started=True;self.origin=threading.Thread(target=self.produce,daemon=True);self.origin.start()
        except (OSError,ValueError):pass
        finally:
            if not admitted:close_socket(s)
    def produce(self):
        try:
            token=secrets.token_hex(16);sink=OriginSink(self,token+'/'+self.channel);listener=OriginListener(sink);gate=threading.Barrier(1)
            u,p=self.username,self.password;self.username=self.password=None
            if self.kind=='h264':result=tapo.run_live(token,listener,u,p,gate,self.seconds,dial=self.dial,quality='SD')
            else:result=nvr.multi_worker(self.channel,listener,token+'/'+self.channel,p,gate,self.dial,60,self.seconds,AUTH_LOCK,quality='SD')
            summary=summarize_result(self.channel,result,self.seconds)
        except Exception as e:summary={'state':'finished','error':type(e).__name__}
        finally:self.source=None
        self.finish(summary)
    def finish(self,summary):
        with self.cv:
            if self.done:return
            self.done=True;self.normal=bool(summary.get('completed'));self.pending.clear();self.config=None;self.proof=b'';self.key=b'';self.username=self.password=None
            summary.update(quality='SD',shared=True,peak_viewers=self.peak,viewers_served=self.total,slow_viewers_dropped=self.dropped,origin_connections=self.connections,origin_attempts=self.attempts);self.cv.notify_all()
        close_socket(self.listener)
        # Preserve state until existing readers have drained the old stream.
        until=time.monotonic()+4
        with self.cv:
            while self.viewers and time.monotonic()<until:self.cv.wait(max(.01,until-time.monotonic()))
            for token in list(self.viewers):self.drop(token)
        with LOCK:
            if SHARED.get(self.channel) is self:SHARED.pop(self.channel,None);STATES[self.channel]=summary
    def accept_loop(self):
        try:
            while not self.done and not self.cancel.is_set():
                with self.cv:
                    for token,deadline in list(self.pending.items()):
                        if deadline<=time.monotonic():self.pending.pop(token,None)
                    self.check_empty()
                if self.cancel.is_set():break
                try:s,_=self.listener.accept()
                except socket.timeout:continue
                except OSError:break
                self.admit(s)
        finally:
            close_socket(self.listener)
            with self.cv:
                if not self.done and self.started and not self.cancel.is_set():
                    self.cancel.set();close_socket(self.source);self.cv.notify_all()
            if not self.started:self.finish({'state':'finished','result':'SIN_VISOR','frames':0,'completed':False})


def start(channel, password, username, seconds, quality="SD"):
    if quality not in ("SD","HD"):raise ValueError("CALIDAD_INVALIDA")
    with LOCK:
        if quality=='SD' and channel in SHARED:
            stream=SHARED[channel]
            try:return stream.reserve(username,password,seconds)
            except RuntimeError as e:
                reason=str(e)
                if reason in ('ORIGEN_CERRANDO','CREDENCIAL_NO_COINCIDE','DURACION_DISTINTA','LIMITE_VISORES'):
                    JOIN_REJECTIONS[channel]={'reason':reason,'requested_seconds':seconds,'origin_seconds':stream.seconds,'time':round(time.time(),3),**stream.snapshot()}
                raise
        if STATES.get(channel, {}).get('state') == 'active':
            JOIN_REJECTIONS[channel]={'reason':'CALIDAD_INCOMPATIBLE','time':round(time.time(),3),'requested_quality':quality,'origin_quality':STATES[channel].get('quality')}
            raise RuntimeError('CALIDAD_INCOMPATIBLE')
        if quality=='HD' and sum(v.get('state')=='active' and v.get('quality')=='HD' for v in STATES.values())>=2:
            raise RuntimeError('HD_OCUPADO')
        if quality=='SD':
            stream=SharedOrigin(channel,username,password,seconds)
            try:
                response=stream.reserve(username,password,seconds)
                SHARED[channel]=stream;STATES[channel]={'state':'active','started':time.time(),'quality':'SD'}
                threading.Thread(target=stream.accept_loop,daemon=True).start()
            except BaseException:
                close_socket(stream.listener);SHARED.pop(channel,None);STATES.pop(channel,None);raise
            return response
        listener = socket.socket()
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(('0.0.0.0', PORTS[channel]))
            listener.listen(1)
        except BaseException:
            listener.close(); raise
        token = secrets.token_hex(16)
        STATES[channel] = {'state':'active','started':time.time(),'quality':quality}
        def work():
            try:
                gate = threading.Barrier(1)
                if channel == 'TAPO':
                    result = tapo.run_live(token, listener, username, password, gate, seconds, quality=quality)
                else:
                    result = nvr.multi_worker(channel, listener, token+'/'+channel, password, gate, nvr.dial_nvr, 60, seconds, AUTH_LOCK, quality=quality)
                summary = summarize_result(channel,result,seconds)
            except Exception as e:
                summary = {'state':'finished','error':type(e).__name__}
            finally:
                listener.close()
            summary["quality"]=quality
            with LOCK: STATES[channel]=summary
        try: threading.Thread(target=work,daemon=True,name='camera-'+channel).start()
        except BaseException:
            listener.close(); STATES.pop(channel,None); raise
        return {'channel':channel,'port':PORTS[channel],'path':'/'+token+'/'+channel,'seconds':seconds,'quality':quality}

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def setup(self):
        super().setup(); self.connection.settimeout(8)
    def log_message(self,*a): pass
    def reply(self,code,body):
        payload=json.dumps(body,ensure_ascii=True,separators=(',',':')).encode()
        self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(payload)));self.send_header('Cache-Control','no-store');self.send_header('Connection','close');self.end_headers();self.wfile.write(payload);self.close_connection=True
    def authorized(self):
        return hmac.compare_digest(self.headers.get('Authorization','').encode('utf-8'), ('Bearer '+self.server.control_key).encode('ascii'))
    def do_GET(self):
        if self.path=='/health':
            return self.reply(200,{'service':'ViceCam','version':'0.1.0','state':'ready','camera_autostart':False,'revision':'30H-r3','max_nvr_seconds':nvr.MAX_EXTENDED_SECONDS,'quality_modes':['SD','HD'],'max_hd_seconds':120,'max_hd_sessions':2,'shared_sd':True,'max_sd_viewers':2,'shared_join_diagnostics':True})
        if not self.authorized():return self.reply(401,{'error':'NO_AUTORIZADO'})
        if self.path!='/channels':return self.reply(404,{'error':'NO_ENCONTRADO'})
        with LOCK:
            channels={c:dict(STATES.get(c,{'state':'idle'})) for c in CHANNELS}
            for c,stream in SHARED.items():channels[c].update(stream.snapshot())
            for c,rej in JOIN_REJECTIONS.items():channels[c]['last_join_rejection']=dict(rej)
        return self.reply(200,{'channels':channels})
    def do_POST(self):
        if not self.authorized():return self.reply(401,{'error':'NO_AUTORIZADO'})
        if self.path!='/session':return self.reply(404,{'error':'NO_ENCONTRADO'})
        try:
            if self.headers.get('Transfer-Encoding'):raise ValueError()
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=4096:raise ValueError()
            body=json.loads(self.rfile.read(length));channel=body['channel'];password=body['password'];username=body.get('username','');seconds=body.get('seconds',30);quality=body.get('quality','SD')
            if not isinstance(channel,str) or channel not in PORTS or not isinstance(password,str) or not 1<=len(password)<=256 or type(seconds) is not int or not 10<=seconds<=(120 if channel=='TAPO' or quality=='HD' else nvr.MAX_EXTENDED_SECONDS) or quality not in ('SD','HD') or not isinstance(username,str) or len(username)>128 or any(c in password+username for c in '\r\n\x00') or (channel=='TAPO' and not username):raise ValueError()
        except (ValueError,TypeError,KeyError,OSError):return self.reply(400,{'error':'SOLICITUD_INVALIDA'})
        try:result=start(channel,password,username,seconds,quality)
        except RuntimeError as e:return self.reply(409,{'error':str(e) if str(e) in ('CANAL_OCUPADO','HD_OCUPADO','ORIGEN_CERRANDO','CREDENCIAL_NO_COINCIDE','DURACION_DISTINTA','LIMITE_VISORES','CALIDAD_INCOMPATIBLE') else 'CANAL_OCUPADO'})
        except OSError:return self.reply(503,{'error':'PUERTO_NO_DISPONIBLE'})
        return self.reply(201,result)

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

def main():
    key=Path('/run/vicecam/control.key').read_text().strip()
    if not re.fullmatch('[a-f0-9]{64}',key):raise SystemExit('CONTROL_KEY_INVALIDA')
    server=Server(('0.0.0.0',18764),Handler);server.control_key=key
    server.serve_forever()

if __name__=='__main__':main()
