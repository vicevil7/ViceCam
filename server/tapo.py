#!/usr/bin/env python3
"""Bounded read-only RTSP/TCP diagnostic for the owned Tapo camera."""
import base64, getpass, hashlib, json, re, secrets, socket, struct, sys, time
from urllib.parse import urlsplit
from urllib.request import parse_http_list, parse_keqv_list

from site_config import load as load_site
SITE=load_site()
HOST=SITE['tapo_host']; PORT=554; SECONDS=30
URI=f'rtsp://{HOST}:{PORT}/stream2'
class Stop(Exception): pass

def md5(s): return hashlib.md5(s.encode('utf-8')).hexdigest()
def quoted(s): return '"'+s.replace('\\','\\\\').replace('"','\\"')+'"'
def digest_params(challenge):
    parts=challenge.split(None,1)
    if len(parts)!=2: raise Stop('DESAFIO_DIGEST_INVALIDO')
    scheme,params=parts
    if scheme.lower()!='digest': raise Stop('AUTENTICACION_NO_ADMITIDA_SOLO_DIGEST')
    p={}
    for item in parse_http_list(params):
        key,sep,_=item.partition('='); key=key.strip().lower()
        if not sep or not re.fullmatch(r'[a-z][a-z0-9_-]*',key) or key in p: raise Stop('PARAMETRO_DIGEST_INVALIDO_O_DUPLICADO')
        value=parse_keqv_list([item.strip()])[item.partition('=')[0].strip()]
        p[key]=value
    if 'realm' not in p or not p.get('nonce'): raise Stop('DESAFIO_DIGEST_INVALIDO')
    return p

def digest_metadata(challenge):
    p=digest_params(challenge)
    return {'AlgoritmoAnunciado': 'MD5' if p.get('algorithm','').lower()=='md5' else ('OTRO' if 'algorithm' in p else None), 'AlgoritmoExplicito':'algorithm' in p, 'LongitudNonce':len(p['nonce']), 'RealmTapo':p['realm']=='TP-Link IP-Camera', 'QopPresente':bool(p.get('qop')), 'QopAuthOfrecido':'auth' in [x.strip().lower() for x in p.get('qop','').split(',')], 'OpaquePresente':'opaque' in p, 'Stale':p.get('stale','').lower()=='true','CharsetUTF8':p.get('charset','').lower()=='utf-8'}

def auth_header(challenge,user,pwd,method,uri,nc=1,cnonce=None):
    p=digest_params(challenge)
    if p.get('algorithm','MD5').lower()!='md5': raise Stop('ALGORITMO_DIGEST_NO_ADMITIDO')
    if any(ord(c)<32 or ord(c)==127 for c in user+p['realm']+p['nonce']+p.get('opaque','')): raise Stop('CAMPO_DIGEST_INVALIDO')
    ha1=md5(user+':'+p['realm']+':'+pwd); ha2=md5(method+':'+uri)
    fields={'username':user,'realm':p['realm'],'nonce':p['nonce'],'uri':uri}
    if p.get('qop'):
        if 'auth' not in [x.strip().lower() for x in p['qop'].split(',')]: raise Stop('QOP_NO_ADMITIDO')
        cnonce=cnonce or secrets.token_hex(16); n=f'{nc:08x}'
        fields['response']=md5(f"{ha1}:{p['nonce']}:{n}:{cnonce}:auth:{ha2}")
    else: fields['response']=md5(f"{ha1}:{p['nonce']}:{ha2}")
    if 'opaque' in p: fields['opaque']=p['opaque']
    value='Digest '+', '.join(k+'='+quoted(v) for k,v in fields.items())
    if 'algorithm' in p: value+=', algorithm=MD5'
    if p.get('qop'): value+=', qop=auth, nc='+n+', cnonce='+quoted(cnonce)
    return value

def select_challenge(raw):
    # Split challenges only on commas outside quoted parameters.
    groups=[]
    for part in parse_http_list(raw):
        part=part.strip()
        if re.match(r"^[A-Za-z][A-Za-z0-9_-]*(?:\s+|$)",part) and not re.match(r"^[A-Za-z][A-Za-z0-9_-]*\s*=",part):
            groups.append([part])
        elif groups: groups[-1].append(part)
        else: raise Stop('DESAFIO_NO_ADMITIDO')
    pairs=[(g[0].split()[0].lower(),', '.join(g)) for g in groups]
    names=[{'digest':'Digest','basic':'Basic'}.get(k,'Otro') for k,_ in pairs]
    # Never silently downgrade when Digest is offered.
    for scheme in ('digest','basic'):
        found=[c for k,c in pairs if k==scheme]
        if len(found)>1: raise Stop('DESAFIOS_DUPLICADOS')
        if found: return scheme,found[0],names
    raise Stop('ESQUEMA_AUTENTICACION_NO_ADMITIDO')

def basic_header(user,pwd):
    if ':' in user or any(ord(c)<32 or ord(c)==127 for c in user+pwd): raise Stop('CREDENCIALES_BASIC_INVALIDAS')
    return 'Basic '+base64.b64encode((user+':'+pwd).encode('utf-8')).decode('ascii')

def confirm_basic():
    with open('/dev/tty','r') as tty, open('/dev/tty','w') as out:
        out.write('Tapo ofrece Basic: usuario y contrasena viajaran sin cifrar entre el servidor y Tapo. Escribe BASIC para autorizar, o Enter para cancelar: '); out.flush()
        return tty.readline().strip()=='BASIC'

class Wire:
    def __init__(self,s,approve_basic=confirm_basic): self.s=s; self.b=bytearray(); self.cseq=0; self.challenge=None; self.nc=0; self.session=None; self.results=[]; self.scheme=None; self.offered=[]; self.approve_basic=approve_basic; self.basic_approved=False; self.initial_digest=None; self.rejected_digest=None; self.algorithm_sent=None
    def fill(self,n,deadline):
        while len(self.b)<n:
            remaining=deadline-time.monotonic()
            if remaining<=0: raise TimeoutError()
            self.s.settimeout(remaining)
            b=self.s.recv(min(65536,max(4096,n-len(self.b))))
            if not b: raise Stop('EOF_RTSP')
            self.b.extend(b)
    def take(self,n,deadline):
        self.fill(n,deadline); b=bytes(self.b[:n]); del self.b[:n]; return b
    def item(self,deadline):
        self.fill(1,deadline)
        if self.b[0]==36:
            self.fill(4,deadline); n=int.from_bytes(self.b[2:4],'big'); self.fill(4+n,deadline)
            b=self.take(4+n,deadline); return ('rtp',b[1],b[4:])
        while b'\r\n\r\n' not in self.b:
            if len(self.b)>65536: raise Stop('CABECERA_RTSP_EXCESIVA')
            self.fill(len(self.b)+1,deadline)
        end=self.b.index(b'\r\n\r\n')+4
        lines=bytes(self.b[:end]).decode('iso-8859-1').split('\r\n')
        m=re.fullmatch(r'RTSP/1\.[01] (\d{3})(?: .*)?',lines[0]);
        if not m: raise Stop('RESPUESTA_RTSP_INVALIDA')
        h={}
        for line in lines[1:]:
            if not line: continue
            k,sep,v=line.partition(':')
            if not sep: raise Stop('CABECERA_RTSP_INVALIDA')
            key=k.lower(); h[key]=h.get(key,'')+(' , ' if key in h else '')+v.strip()
        try: n=int(h.get('content-length','0'))
        except ValueError: raise Stop('LONGITUD_RTSP_INVALIDA')
        if not 0<=n<=262144: raise Stop('LONGITUD_RTSP_INVALIDA')
        self.fill(end+n,deadline); data=self.take(end+n,deadline)[end:]
        return ('response',int(m.group(1)),h,data)
    def request(self,method,uri,user,pwd,headers=None,challenge_allowed=False):
        for attempt in range(2 if challenge_allowed else 1):
            self.cseq+=1; h={'CSeq':str(self.cseq),'User-Agent':'ViceCam-DIAG27D'}; h.update(headers or {})
            if self.challenge:
                self.nc+=1
                h['Authorization']=basic_header(user,pwd) if self.scheme=='basic' else auth_header(self.challenge,user,pwd,method,uri,self.nc)
            if self.challenge and self.scheme=='digest': self.algorithm_sent='algorithm' in digest_params(self.challenge)
            req=f'{method} {uri} RTSP/1.0\r\n'+''.join(f'{k}: {v}\r\n' for k,v in h.items())+'\r\n'
            self.s.settimeout(5); self.s.sendall(req.encode('utf-8')); deadline=time.monotonic()+5
            for _ in range(512):
                item=self.item(deadline)
                if item[0]=='response': break
            else: raise Stop('RESPUESTA_RTSP_NO_ENCONTRADA')
            _,code,resp,body=item
            if resp.get('cseq')!=str(self.cseq): raise Stop('CSEQ_NO_COINCIDE')
            self.results.append({'Metodo':method,'Codigo':code,'AutorizacionEnviada':bool(self.challenge)})
            if code==401 and challenge_allowed and attempt==0 and not self.challenge:
                raw=resp.get('www-authenticate','')
                if not raw: raise Stop('DESAFIO_NO_RECIBIDO')
                self.scheme,self.challenge,self.offered=select_challenge(raw)
                if self.scheme=='digest': self.initial_digest=digest_metadata(self.challenge)
                if self.scheme=='basic':
                    self.basic_approved=self.approve_basic()
                    if not self.basic_approved: raise Stop('BASIC_NO_AUTORIZADO')
                continue
            if code==401 and self.challenge and self.scheme=='digest':
                try:
                    scheme,ch,_=select_challenge(resp.get('www-authenticate',''))
                    if scheme=='digest':
                        self.rejected_digest=digest_metadata(ch)
                        self.rejected_digest['NonceIgualAlInicial']=digest_params(ch)['nonce']==digest_params(self.challenge)['nonce']
                except (Stop,ValueError,KeyError): self.rejected_digest={'MetadatosDisponibles':False}
            if code!=200: raise Stop('RTSP_'+str(code)+'_'+method)
            return resp,body
        raise Stop('AUTENTICACION_RECHAZADA')

def video_track(sdp,base):
    tracks=[]; current=None
    for raw in sdp.decode('utf-8','replace').splitlines():
        line=raw.strip()
        if line.startswith('m='):
            parts=line[2:].split(); current={'media':parts[0] if parts else '', 'pt':parts[3:], 'maps':{},'control':None}; tracks.append(current)
        elif current is not None and line.startswith('a=rtpmap:'):
            a=line[9:].split(None,1)
            if len(a)==2: current['maps'][a[0]]=a[1].split('/')[0].upper()
        elif current is not None and line.startswith('a=control:'): current['control']=line[10:]
    for t in tracks:
        if t['media']!='video' or not t['control'] or t['control']=='*': continue
        for pt in t['pt']:
            codec=t['maps'].get(pt)
            if codec not in ('H264','H265','HEVC'): continue
            c=t['control']; u=c if c.startswith('rtsp://') else (f'rtsp://{HOST}:{PORT}'+c if c.startswith('/') else base.rstrip('/')+'/'+c)
            parsed=urlsplit(u)
            if parsed.scheme!='rtsp' or parsed.hostname!=HOST or (parsed.port or 554)!=PORT or parsed.username or parsed.password or any(ord(x)<33 for x in u): raise Stop('CONTROL_SDP_NO_AUTORIZADO')
            return u,int(pt),codec
    raise Stop('PISTA_VIDEO_NO_ADMITIDA')

def rtp_parse(p,pt):
    if len(p)<12 or p[0]>>6!=2 or p[1]&127!=pt: return None
    n=12+4*(p[0]&15)
    if len(p)<n: return None
    if p[0]&16:
        if len(p)<n+4: return None
        n+=4+4*int.from_bytes(p[n+2:n+4],'big')
    end=len(p)
    if p[0]&32:
        if not p[-1] or p[-1]>end-n: return None
        end-=p[-1]
    if n>=end: return None
    seq,ts,ssrc=struct.unpack('!HII',p[2:12]); return seq,ts,ssrc,bool(p[1]&128),end-n


# RFC 6184 modes 0/1; complete access units only, resync on IDR after loss.
MAX_AU=8*1024*1024
START=b'\0\0\0\1'
def sdp_params(sdp,pt):
    active=False; params={}
    for line in sdp.decode('utf-8','replace').splitlines():
        if line.startswith('m='): active=line.startswith('m=video ')
        if active and line.startswith(f'a=fmtp:{pt} '):
            for field in line.split(' ',1)[1].split(';'):
                k,eq,v=field.strip().partition('=')
                if eq: params[k.lower()]=v.strip()
    if params.get('packetization-mode','0') not in ('0','1'): raise Stop('MODO_RTP_NO_ADMITIDO')
    nals=[]
    for b in params.get('sprop-parameter-sets','').split(','):
        if b:
            try: n=base64.b64decode(b,validate=True)
            except ValueError: raise Stop('PARAMETROS_SDP_INVALIDOS')
            if not n or n[0]&128 or n[0]&31 not in (7,8) or len(n)>65536: raise Stop('PARAMETROS_SDP_INVALIDOS')
            nals.append(n)
    return nals

class H264:
    def __init__(self,params=()):
        self.params={n[0]&31:n for n in params}; self.ts=None; self.seq=None; self.ssrc=None; self.au=[]; self.size=0; self.fu=None; self.bad=False; self.ready=False; self.frames=0; self.dropped=0; self.gaps=0; self.kinds={}; self.idr=0
    def lose(self): self.bad=True; self.fu=None; self.ready=False
    def add(self,n):
        if not n or n[0]&128 or not 1<=n[0]&31<=23: raise Stop('NAL_INVALIDA')
        self.size+=len(n)+4
        if self.size>MAX_AU: raise Stop('UNIDAD_VIDEO_EXCESIVA')
        self.au.append(n)
    def feed(self,p,pt):
        x=rtp_parse(p,pt)
        if x is None: raise Stop('RTP_VIDEO_INVALIDO')
        seq,ts,ss,mark,n=x; off=12+4*(p[0]&15)
        if p[0]&16: off+=4+4*int.from_bytes(p[off+2:off+4],'big')
        v=p[off:off+n]
        if self.ssrc is None: self.ssrc=ss
        if ss!=self.ssrc: raise Stop('SSRC_VIDEO_CAMBIANTE')
        if self.ts!=ts:
            if self.au or self.fu is not None: self.dropped+=1; self.ready=False
            self.ts=ts;self.au=[];self.size=0;self.fu=None;self.bad=False
        if self.seq is not None and seq!=(self.seq+1)&65535: self.gaps+=1;self.lose()
        self.seq=seq; kind=v[0]&31;self.kinds[str(kind)]=self.kinds.get(str(kind),0)+1
        if v[0]&128: self.lose()
        if not self.bad:
            if 1<=kind<=23:
                if self.fu is not None: self.lose()
                else: self.add(v)
            elif kind==24:
                if self.fu is not None: self.lose()
                else:
                    i=1
                    while i<len(v):
                        if i+2>len(v): raise Stop('STAP_A_INVALIDO')
                        l=int.from_bytes(v[i:i+2],'big');i+=2
                        if not l or i+l>len(v): raise Stop('STAP_A_INVALIDO')
                        self.add(v[i:i+l]);i+=l
            elif kind==28:
                if len(v)<3 or v[1]&32 or not 1<=v[1]&31<=23 or v[1]&192==192: raise Stop('FU_A_INVALIDO')
                header=(v[0]&224)|(v[1]&31)
                if v[1]&128:
                    if self.fu is not None: self.lose()
                    else: self.fu=bytearray(bytes([header])+v[2:])
                elif self.fu is None or self.fu[0]!=header: self.lose()
                else:
                    self.fu.extend(v[2:])
                    if len(self.fu)>MAX_AU: raise Stop('NAL_EXCESIVA')
                    if v[1]&64: self.add(bytes(self.fu));self.fu=None
            else: raise Stop('TIPO_RTP_H264_NO_ADMITIDO')
        if not mark: return None
        if self.fu is not None: self.lose()
        au=self.au;bad=self.bad; self.au=[]; self.size=0;self.fu=None;self.bad=False
        if bad: self.dropped+=1;return None
        for nal in au:
            if nal[0]&31 in (7,8): self.params[nal[0]&31]=nal
        types={n[0]&31 for n in au}
        if not types.intersection(range(1,6)): return None
        if 5 in types and 7 in self.params and 8 in self.params:
            self.ready=True;self.idr+=1
            au=[self.params[7],self.params[8]]+[n for n in au if n[0]&31 not in (7,8)]
        if not self.ready: self.dropped+=1;return None
        self.frames+=1
        return b''.join(START+n for n in au)

def chunk(c,data): c.sendall(f'{len(data):X}\r\n'.encode()+data+b'\r\n')
def run_live(token, listener, user, pwd, gate, seconds=30, dial=None, quality="SD"):
    if quality not in ("SD","HD"):raise ValueError("CALIDAD_INVALIDA")
    stream="stream1" if quality=="HD" else "stream2"
    stream_uri=f"rtsp://{HOST}:{PORT}/{stream}" if quality=="HD" else URI
    r={'Diagnostico':'VICECAM-DIAG-27E','Canal':'TAPO','InicioRecepcion':None,'FinRecepcion':None,'CanalValidado':False,'Equipo':socket.gethostname(),'Destino':HOST,'Flujo':stream,'NVRContactado':False,'ConexionesIntentadas':0,'ReintentosAutomaticos':0,'ArchivoVideoGuardado':False,'AudioSolicitado':False,'Resultado':'NO_VALIDADO','Error':None,'RTSP':[],'PaquetesRTPVideo':0,'UnidadesEnviadas':0,'BytesH264Enviados':0,'ReproductorConectado':False,'HTTPCierreCompleto':False,'Teardown':False,'SocketCerrado':False,'TiempoRecepcionSegundos':0}
    s=w=c=assembler=None;beg=None;http_started=False
    try:
        if not re.fullmatch('[a-f0-9]{32}',token): raise Stop('TOKEN_INVALIDO')
        listener.settimeout(60)
        c,_=listener.accept();listener.close();listener=None;c.settimeout(5);request=bytearray()
        deadline=time.monotonic()+5
        while b'\r\n\r\n' not in request:
            c.settimeout(max(.01,deadline-time.monotonic()));b=c.recv(1024)
            if not b or len(request)+len(b)>8192 or time.monotonic()>deadline: raise Stop('HTTP_SOLICITUD_INVALIDA')
            request.extend(b)
        if bytes(request).split(b'\r\n',1)[0] not in [f'GET /{token}/TAPO HTTP/1.{i}'.encode() for i in (0,1)]: raise Stop('HTTP_SOLICITUD_INVALIDA')
        r['ReproductorConectado']=True
        gate.wait(timeout=65)
        r['ConexionesIntentadas']=1
        s=(dial or (lambda:socket.create_connection((HOST,PORT),timeout=5)))();w=Wire(s,lambda:False);r['RTSP']=w.results
        h,sdp=w.request('DESCRIBE',stream_uri,user,pwd,{'Accept':'application/sdp'},True)
        track,pt,codec=video_track(sdp,h.get('content-base',h.get('content-location',stream_uri)));r['Codec']=codec
        if codec!='H264': raise Stop('CODEC_NO_ADMITIDO')
        assembler=H264(sdp_params(sdp,pt))
        h,_=w.request('SETUP',track,user,pwd,{'Transport':'RTP/AVP/TCP;unicast;interleaved=0-1'})
        session=h.get('session','').split(';',1)[0].strip();tr=h.get('transport','')
        if not re.fullmatch(r'[A-Za-z0-9._+\-=/]{1,128}',session): raise Stop('SESION_INVALIDA')
        w.session=session;m=re.search(r'(?:^|;)\s*interleaved=(\d+)-(\d+)(?:;|$)',tr,re.I)
        if not m or 'RTP/AVP/TCP' not in tr.upper() or int(m[1])>255 or int(m[2])>255 or m[1]==m[2]: raise Stop('TRANSPORTE_TCP_NO_CONFIRMADO')
        ch=int(m[1]);w.request('PLAY',stream_uri,user,pwd,{'Session':session,'Range':'npt=0.000-'})
        c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: video/h264\r\nTransfer-Encoding: chunked\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n');http_started=True
        beg=time.monotonic();r['InicioRecepcion']=beg;deadline=beg+seconds;last=beg;maxgap=0;pauses=0
        while time.monotonic()<deadline:
            try: item=w.item(deadline)
            except TimeoutError: break
            if item[0]!='rtp': raise Stop('RESPUESTA_RTSP_INESPERADA_DURANTE_PLAY')
            if item[1]!=ch: continue
            r['PaquetesRTPVideo']+=1
            if r['PaquetesRTPVideo']>200000: raise Stop('LIMITE_PAQUETES')
            data=assembler.feed(item[2],pt)
            if data:
                now=time.monotonic();maxgap=max(maxgap,now-last);pauses+=int(now-last>5);last=now
                if r['BytesH264Enviados']+len(data)>64*1024*1024: raise Stop('LIMITE_BYTES')
                chunk(c,data);r['UnidadesEnviadas']+=1;r['BytesH264Enviados']+=len(data)
        r['FinRecepcion']=time.monotonic();r['TiempoRecepcionSegundos']=round(r['FinRecepcion']-beg,3);r['MayorPausaUnidadesSegundos']=round(max(maxgap,r['FinRecepcion']-last),3);r['PausasMayores5s']=pauses+int(r['FinRecepcion']-last>5)
        chunk(c,b'');r['HTTPCierreCompleto']=True
        r['Resultado']='TAPO_H264_ENVIADO_AL_VISOR' if r['UnidadesEnviadas'] else 'TAPO_SIN_UNIDADES_VALIDAS'
    except __import__('threading').BrokenBarrierError: r['Error']='GRUPO_INCOMPLETO_SIN_INICIO'
    except Stop as e: r['Error']=str(e)
    except (OSError,ValueError,UnicodeError) as e: r['Error']=type(e).__name__
    except KeyboardInterrupt: r['Error']='CANCELADO'
    finally:
        if not r['ConexionesIntentadas']:gate.abort()
        if beg is not None and r['FinRecepcion'] is None:r['FinRecepcion']=time.monotonic()
        if c:
            if not http_started:
                try:c.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                except OSError:pass
            c.close()
        if listener: listener.close()
        if w and w.session:
            try:w.request('TEARDOWN',stream_uri,user,pwd,{'Session':w.session});r['Teardown']=True
            except (Stop,OSError,ValueError):pass
        if s:s.close();r['SocketCerrado']=True
        if w:r['EsquemaSeleccionado']=w.scheme
        if assembler:r.update({'SPS':7 in assembler.params,'PPS':8 in assembler.params,'IDR':assembler.idr,'UnidadesDescartadas':assembler.dropped,'SaltosSecuenciaRTP':assembler.gaps,'TiposNALRTP':assembler.kinds})
        if beg is not None and not r['TiempoRecepcionSegundos']:r['TiempoRecepcionSegundos']=round(time.monotonic()-beg,3)
        r['FPSRecepcion']=round(r['UnidadesEnviadas']/max(r['TiempoRecepcionSegundos'],0.001),3)
        r['CanalValidado']=bool(r['Resultado']=='TAPO_H264_ENVIADO_AL_VISOR' and r['Error'] is None and r['HTTPCierreCompleto'] and r['Teardown'] and r['TiempoRecepcionSegundos']>=seconds-.1 and r['UnidadesEnviadas']>=2)
        r['DirectoFluido']=bool(r['CanalValidado'] and r['FPSRecepcion']>=5 and r.get('MayorPausaUnidadesSegundos',999)<=5)
    return r
