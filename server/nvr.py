#!/usr/bin/env python3
"""One RTMP session, legitimate login, optional read-only NVR1 substream probe."""
import getpass, hashlib, json, os, socket, struct, sys, time, warnings
import re, tempfile, hmac
from pathlib import Path

from site_config import load as load_site
SITE=load_site()
HOST=SITE['nvr_host']; PORT=80; USER=SITE['nvr_user']
LIVE_SECONDS=90
CHANNEL_SECONDS=30
CHANNELS={"NVR1":"ch0_1.264","NVR2":"ch1_1.264","NVR3":"ch2_1.264","NVR4":"ch3_1.264"}
HD_CHANNELS={k:v.replace("_1.264","_0.264") for k,v in CHANNELS.items()}
KNOWN_CODES={'NetConnection.Connect.Success','NetConnection.Connect.Rejected','NetConnection.Connect.Failed','NetConnection.Connect.Closed','NetConnection.Connect.InvalidApp','NetConnection.Connect.AppShutdown'}
class ProtocolError(Exception): pass

def enc(v):
    if v is None: return b'\x05'
    if isinstance(v,bool): return b'\x01'+bytes([v])
    if isinstance(v,(float,int)): return b'\x00'+struct.pack('>d',v)
    if isinstance(v,str):
        b=v.encode('utf8'); return b'\x02'+len(b).to_bytes(2,'big')+b
    if isinstance(v,dict):
        return b'\x03'+b''.join(enc(k)[1:]+enc(x) for k,x in v.items())+b'\0\0\x09'
    raise ProtocolError('AMF_TIPO')

def decode(data):
    p=0
    def read(n):
        nonlocal p
        if p+n>len(data): raise ProtocolError('AMF_TRUNCADO')
        b=data[p:p+n];p+=n;return b
    def string(n=2): return read(int.from_bytes(read(n),'big')).decode('utf8')
    def val(depth=0):
        if depth>8: raise ProtocolError('AMF_PROFUNDO')
        t=read(1)[0]
        if t==0:return struct.unpack('>d',read(8))[0]
        if t==1:
            b=read(1)[0]
            if b not in (0,1):raise ProtocolError('AMF_BOOL')
            return bool(b)
        if t==2:return string()
        if t==12:return string(4)
        if t in (5,6):return None
        if t in (3,8):
            if t==8:read(4)
            d={}
            while True:
                k=string()
                if not k and data[p:p+1]==b'\x09':read(1);return d
                if k in d or len(d)>=128:raise ProtocolError('AMF_OBJETO')
                d[k]=val(depth+1)
        if t==10:
            n=int.from_bytes(read(4),'big')
            if n>128:raise ProtocolError('AMF_ARRAY')
            return [val(depth+1) for _ in range(n)]
        raise ProtocolError('AMF_TIPO_NO_ADMITIDO')
    out=[]
    while p<len(data):
        if len(out)>=64:raise ProtocolError('AMF_LIMITE')
        out.append(val())
    return out

def digest(nonce,pwd):return hashlib.md5((nonce+':'+pwd).encode('utf-16-le','surrogatepass')[::2]).hexdigest()

class Wire:
    def __init__(self,s,seconds=12):
        self.s=s;self.end=time.monotonic()+seconds;self.chunk=128;self.states={};self.total=0;self.control=[];self.control_limit=64;self.first_header=None;self.last_header=None;self.header_failure=None;self.response_prefix_class=None;self.provisional=None;self.allow_second_type1=False;self.playback=False;self.compat=[];self.control_events=[];self.limit=1048576;self.last_timestamp=None;self.ack_window=0;self.ack_at=0;self.acks=0;self.continuous=False;self.pending=bytearray();self.ts_compat=[];self.ts_failure=None;self.verified_video_sid=None;self.last_video_header=None;self.video_nal_size=None;self.final_recovered=0;self.ts_exposure=dict(CabecerasVideoExtendidas=0,ContinuacionesVideoExtendidas=0,ContinuacionesValorDistinto=0,MayorTimestampOriginalVideo=None)
    def timeout(self):
        rem=self.end-time.monotonic()
        if rem<=0:raise TimeoutError()
        self.s.settimeout(min(rem,15.0) if self.playback else rem)
    def read(self,n):
        if n<0 or self.total+max(0,n-len(self.pending))>self.limit:raise ProtocolError('LIMITE_BYTES')
        b=bytearray(self.pending[:n]);del self.pending[:len(b)]
        while len(b)<n:
            self.timeout();x=self.s.recv(n-len(b))
            if not x:raise EOFError()
            b.extend(x);self.total+=len(x)
            if self.continuous and self.ack_window and self.total-self.ack_at>=self.ack_window:
                self.message(3,(self.total & 0xffffffff).to_bytes(4,'big'),cs=2);self.ack_at=self.total;self.acks+=1
        return bytes(b)
    def unread(self,b):
        if len(self.pending)+len(b)>65541:raise ProtocolError('LOOKAHEAD_LIMITE')
        self.pending[:0]=b
    def send(self,b):self.timeout();self.s.sendall(b)
    def handshake(self,server=False):
        block=b'\0'*8+os.urandom(1528)
        if server:
            c=self.read(1537)
            if c[0]!=3:raise ProtocolError('RTMP_VERSION')
            self.send(b'\x03'+block+c[1:]);echo=self.read(1536)
        else:
            self.send(b'\x03'+block);r=self.read(3073)
            if r[0]!=3:raise ProtocolError('RTMP_VERSION')
            self.send(r[1:1537]);echo=r[1537:]
        if echo[8:]!=block[8:]:raise ProtocolError('RTMP_ECO')
    def message(self,typ,payload,cs=3,sid=0,chunk=128):
        if not 2<=cs<=63 or len(payload)>65536:raise ProtocolError('LIMITE_MENSAJE')
        h=bytes([cs])+b'\0'*3+len(payload).to_bytes(3,'big')+bytes([typ])+sid.to_bytes(4,'little')
        self.send(h+payload[:chunk]+b''.join(bytes([0xc0|cs])+payload[i:i+chunk] for i in range(chunk,len(payload),chunk)))
    def command(self,*a):self.message(20,b''.join(map(enc,a)))
    def observe_initial_type1(self,cs):
        # Diagnostic only: a type 1 header does not carry a message stream ID.
        # Never fabricate that field or insert this message into receive history.
        self.provisional={'ChunkStreamID':cs,'MessageStreamID':None,
                          'MessageStreamIDVerificado':False,'PayloadCompleto':False}
        m=self.provisional
        h=self.read(7)
        delta=int.from_bytes(h[:3],'big');n=int.from_bytes(h[3:6],'big');typ=h[6]
        m.update(TimestampDelta=delta,LongitudDeclarada=n,TipoMensaje=typ)
        ext=delta==0xffffff
        if ext:m['TimestampDeltaExtendido']=int.from_bytes(self.read(4),'big')
        if not 1<=n<=65536:raise ProtocolError('LONGITUD_PROVISIONAL_INVALIDA')
        if typ not in (20,17):raise ProtocolError('TIPO_PROVISIONAL_NO_AMF')
        data=bytearray(self.read(min(self.chunk,n)))
        # Accept only same-message type 3 continuations on the observed channel.
        # No guesses about other channels, new messages or negotiated chunk size.
        while len(data)<n:
            if self.read(1)[0]!=(0xc0|cs):raise ProtocolError('CONTINUACION_PROVISIONAL_NO_ADMITIDA')
            if ext and int.from_bytes(self.read(4),'big')!=m['TimestampDeltaExtendido']:
                raise ProtocolError('TIMESTAMP_PROVISIONAL_INCONSISTENTE')
            data.extend(self.read(min(self.chunk,n-len(data))))
        m['PayloadCompleto']=True
        if typ==17:
            if data[0]!=0:raise ProtocolError('AMF3_NO_ADMITIDO')
            data=data[1:];m['FormatoCandidato']='AMF0_CON_PREFIJO_TIPO17'
        else:m['FormatoCandidato']='AMF0'
        return decode(data)

    def receive(self, envelope=False):
        for _ in range(2048):
            basic=self.read(1)[0];fmt=basic>>6;cs=basic&63
            if cs==0:cs=64+self.read(1)[0]
            elif cs==1:cs=64+int.from_bytes(self.read(2),'little')
            old=self.states.get(cs)
            meta={'ByteCabecera':basic,'Formato':fmt,'ChunkStreamID':cs,'EstadoPrevio':old is not None,'BytesDespuesHandshake':self.total-3073}
            if self.first_header is None:self.first_header=dict(meta)
            self.last_header=dict(meta)
            missing=fmt==1 and old is None and self.playback
            if fmt!=0 and old is None and not missing:
                self.header_failure='CABECERA_COMPRIMIDA_SIN_ESTADO_PREVIO'
                if basic==0x43 and ((self.first_header==meta and self.total==3074) or self.allow_second_type1):
                    self.allow_second_type1=False
                    a=self.observe_initial_type1(cs);self.last_timestamp=None
                    return (self.provisional['TipoMensaje'],None,a) if envelope else a
                # Only test for a fixed HTTP signature; never retain or print bytes of a body.
                if basic==0x48 and self.first_header==meta:
                    saved_end=self.end
                    self.end=min(saved_end,time.monotonic()+1)
                    try:self.response_prefix_class='HTTP' if self.read(4)==b'TTP/' else 'NO_HTTP'
                    except (TimeoutError,EOFError,OSError):self.response_prefix_class='PREFIJO_INCOMPLETO'
                    finally:self.end=saved_end
                raise ProtocolError('CHUNK_CABECERA')
            if missing:
                h=self.read(7);ts=int.from_bytes(h[:3],'big');typ=h[6]
                # Explicit compatibility only after successful login and assigned stream.
                # Missing stream IDs stay unknown, even for control messages.
                if (cs==2 and typ not in (1,3,4,5,6)) or (cs!=2 and typ not in (8,9,17,18,20)):
                    raise ProtocolError('TIPO_COMPATIBILIDAD_NO_ADMITIDO')
                st=dict(n=int.from_bytes(h[3:6],'big'),t=typ,sid=None,b=bytearray(),ext=ts==0xffffff)
                if len(self.compat)>=64:raise ProtocolError('COMPATIBILIDAD_LIMITE')
                self.compat.append(dict(ChunkStreamID=cs,TipoMensaje=typ,LongitudDeclarada=st['n'],MessageStreamID=None))
            elif fmt==0:
                if old and len(old['b'])!=old['n']:raise ProtocolError('CHUNK_INCOMPLETO')
                h=self.read(11);ts=int.from_bytes(h[:3],'big')
                st=dict(n=int.from_bytes(h[3:6],'big'),t=h[6],sid=int.from_bytes(h[7:],'little'),b=bytearray(),ext=ts==0xffffff)
            elif fmt in (1,2):
                if not old or len(old['b'])!=old['n']:
                    self.header_failure='CABECERA_NUEVA_CON_MENSAJE_PENDIENTE';raise ProtocolError('CHUNK_CABECERA')
                h=self.read(7 if fmt==1 else 3);ts=int.from_bytes(h[:3],'big')
                st=dict(n=int.from_bytes(h[3:6],'big') if fmt==1 else old['n'],t=h[6] if fmt==1 else old['t'],sid=old['sid'],b=bytearray(),ext=ts==0xffffff)
            elif fmt==3 and old:
                st=old if len(old['b'])<old['n'] else dict(old,b=bytearray(),omit_ext_confirmed=False)
            else:raise ProtocolError('CHUNK_CABECERA')
            if len(self.states)>=64 and cs not in self.states:raise ProtocolError('CHUNK_LIMITE')
            self.states[cs]=st
            raw_ext=self.read(4) if st['ext'] else None
            extval=int.from_bytes(raw_ext,'big') if raw_ext is not None else None
            if fmt==0:
                value=extval if extval is not None else ts
                st['timestamp']=value;st['delta']=value;st['extended_value']=extval
            elif fmt in (1,2):
                value=extval if extval is not None else ts
                prev=old.get('timestamp') if old else None
                st['timestamp']=((prev+value)&0xffffffff) if prev is not None else None
                st['delta']=value;st['extended_value']=extval
            elif fmt==3:
                if self.continuous and self.playback and self.verified_video_sid is not None and st['sid']==self.verified_video_sid and st['t']==9 and st is old and st['ext']:
                    self.ts_exposure['ContinuacionesVideoExtendidas']+=1
                    if extval!=st.get('extended_value'):self.ts_exposure['ContinuacionesValorDistinto']+=1
                if extval is not None and extval!=st.get('extended_value'):
                    remaining=st['n']-len(st['b'])
                    continuation=st is old
                    self.ts_failure=dict(ChunkStreamID=cs,TipoMensaje=st['t'],Continuacion=continuation,BytesPendientes=remaining,ChunkSize=self.chunk,StreamIDVerificado=st['sid'] is not None,ValorCoincideTimestamp=extval==st.get('timestamp'),ValorCoincideDelta=extval==st.get('delta'))
                    # Compatibility restricted to already authorized video on the assigned stream.
                    # A mismatch may be payload, not a timestamp. Check competing boundaries
                    # without losing bytes; never guess when both or neither fit.
                    if not (self.continuous and self.playback and self.verified_video_sid is not None and st['sid']==self.verified_video_sid and st['t']==9 and continuation and remaining>=4 and 2<=cs<=63):
                        raise ProtocolError('TIMESTAMP_EXTENDIDO_INCONSISTENTE')
                    take=min(self.chunk,remaining)
                    if remaining>take:
                        # Both candidate boundaries must be observed. This conservative
                        # branch accepts a same-channel continuation only, not interleaving.
                        look=raw_ext+self.read(take+1)
                        marker=0xc0|cs
                        omitted=look[take]==marker
                        present=look[take+4]==marker
                        if omitted==present:
                            self.ts_failure['Causa']='LIMITES_AMBIGUOS_O_NO_COINCIDENTES'
                            self.ts_failure['EvidenciaLimites']=boundary_evidence(self,st,cs,look,take,omitted,present)
                            raise ProtocolError('TIMESTAMP_EXTENDIDO_INCONSISTENTE')
                        if not omitted:
                            self.ts_failure['Causa']='CAMPO_PRESENTE_CON_VALOR_DISTINTO'
                            raise ProtocolError('TIMESTAMP_EXTENDIDO_INCONSISTENTE')
                        self.unread(look)
                    else:
                        # If earlier chunks of this same message independently showed
                        # omission, apply that observed layout to its last fragment.
                        if not st.get('omit_ext_confirmed'):
                            # A two-chunk AVC message has no internal boundary to learn from.
                            # Look ahead to both candidate next-message boundaries; require
                            # a full same-CSID video header on the verified stream plus valid AVC.
                            if self.video_nal_size not in (1,2,4):
                                self.ts_failure['Causa']='FRAGMENTO_FINAL_SIN_CONFIG_AVC'
                                raise ProtocolError('TIMESTAMP_EXTENDIDO_INCONSISTENTE')
                            try:look=raw_ext+self.read(take+18)
                            except (TimeoutError,EOFError):
                                self.ts_failure['Causa']='FRAGMENTO_FINAL_LOOKAHEAD_INCOMPLETO'
                                raise ProtocolError('TIMESTAMP_EXTENDIDO_INCONSISTENTE')
                            omitted=next_video_header(look,take,cs,st)
                            present=next_video_header(look,take+4,cs,st)
                            candidate=bytes(st['b'])+look[:take]
                            valid=False
                            if len(candidate)==st['n'] and len(candidate)>=5 and candidate[0]&15==7 and candidate[1]==1 and candidate[0]>>4 in (1,2):
                                try:check_nals(candidate,self.video_nal_size);valid=True
                                except ProtocolError:pass
                            self.ts_failure.update(LimiteOmitidoValido=omitted,LimitePresenteValido=present,AVCEstructuraValida=valid)
                            if not (omitted and not present and valid):
                                self.ts_failure['Causa']='FRAGMENTO_FINAL_LIMITE_NO_UNIVOCO'
                                raise ProtocolError('TIMESTAMP_EXTENDIDO_INCONSISTENTE')
                            self.unread(look);self.final_recovered+=1
                            if len(self.ts_compat)<32:self.ts_compat.append(dict(ChunkStreamID=cs,Modo='FRAGMENTO_FINAL_VALIDADO_POR_CABECERA_SIGUIENTE',BytesPendientes=remaining))
                        else:self.unread(raw_ext)
                    st['omit_ext_confirmed']=True
                    if len(self.ts_compat)<32:self.ts_compat.append(dict(ChunkStreamID=cs,Modo='EXTENSION_OMITIDA_CONTINUACION',BytesPendientes=remaining))
                    self.ts_failure=None
                if st is not old and old.get('timestamp') is not None:
                    st['timestamp']=(old['timestamp']+old['delta'])&0xffffffff
            if fmt!=3 or st is not old:st['initial_fmt']=fmt
            if self.continuous and self.playback and self.verified_video_sid is not None and st['sid']==self.verified_video_sid and st['t']==9:
                if st['ext'] and (fmt!=3 or st is not old):self.ts_exposure['CabecerasVideoExtendidas']+=1
                value=st.get('timestamp')
                if value is not None:
                    prev=self.ts_exposure['MayorTimestampOriginalVideo']
                    self.ts_exposure['MayorTimestampOriginalVideo']=value if prev is None else max(prev,value)
            self.last_timestamp=st.get('timestamp')
            if st['n']>(262144 if envelope and st['t'] in (8,9,18) else 65536):raise ProtocolError('MENSAJE_LIMITE')
            st['b'].extend(self.read(min(self.chunk,st['n']-len(st['b']))))
            if len(st['b'])!=st['n']:continue
            b=bytes(st['b']);typ=st['t']
            if cs==2 and typ not in (1,3,4,5,6):raise ProtocolError('CONTROL_TIPO_INVALIDO')
            if typ in (1,3,4,5,6):
                if cs!=2 or st['sid'] not in (0,None):raise ProtocolError('CONTROL_STREAM_INVALIDO')
                self.control.append(typ)
                if len(self.control)>self.control_limit:raise ProtocolError('CONTROL_LIMITE')
                if typ==1:
                    if len(b)!=4 or not 1<=int.from_bytes(b,'big')<=65536:raise ProtocolError('CHUNK_SIZE')
                    self.chunk=int.from_bytes(b,'big')
                elif typ in (3,5):
                    if len(b)!=4:raise ProtocolError('CONTROL_FORMATO')
                    if typ==5 and self.continuous:
                        self.ack_window=int.from_bytes(b,'big')
                        if self.ack_window<1024:raise ProtocolError('ACK_WINDOW_NO_ADMITIDA')
                elif typ==6 and len(b)!=5:raise ProtocolError('CONTROL_FORMATO')
                elif typ==4:
                    if len(b)<2:raise ProtocolError('CONTROL_FORMATO')
                    event=int.from_bytes(b[:2],'big')
                    if event in (0,1,2,4,6,7,31,32) and len(b)!=6:raise ProtocolError('CONTROL_FORMATO')
                    if event==3 and len(b)!=10:raise ProtocolError('CONTROL_FORMATO')
                    if event not in (0,1,2,3,4,6,7,31,32):raise ProtocolError('EVENTO_CONTROL_NO_ADMITIDO')
                    item=dict(Evento=event,CabeceraStreamIDVerificada=st['sid']==0)
                    if event in (0,1,2,3,4,31,32):item['StreamIDEnPayload']=int.from_bytes(b[2:6],'big')
                    self.control_events.append(item)
                    if event==6:self.message(4,b'\0\x07'+b[2:],cs=2)
                continue
            if envelope:
                if typ==20:return typ,st['sid'],decode(b)
                if typ==17 and b[:1]==b'\0':return typ,st['sid'],decode(b[1:])
                if typ in (8,9,18):
                    if typ==9:self.last_video_header=dict(ChunkStreamID=cs,FormatoInicial=st.get('initial_fmt'),FormatoFinal=fmt,Timestamp=st.get('timestamp'),Delta=st.get('delta'),Extendido=st.get('ext'),StreamID=st.get('sid'))
                    return typ,st['sid'],b
                raise ProtocolError('MENSAJE_NO_ADMITIDO')
            if typ!=20 or st['sid']!=0:raise ProtocolError('MENSAJE_NO_ADMITIDO')
            return decode(b)
        raise ProtocolError('CHUNK_LIMITE')

def next_video_header(data,offset,cs,st):
    h=data[offset:offset+18]
    if len(h)<18 or h[0]!=cs or h[7]!=9 or int.from_bytes(h[8:12],'little')!=st['sid']:return False
    n=int.from_bytes(h[4:7],'big')
    if not 5<=n<=262144:return False
    ts=int.from_bytes(h[1:4],'big');pos=12
    if ts==0xffffff:ts=int.from_bytes(h[12:16],'big');pos=16
    if st.get('timestamp') is None or ((ts-st['timestamp'])&0xffffffff)>10000:return False
    return h[pos]&15==7 and h[pos]>>4 in (1,2) and h[pos+1] in (0,1,2)

def inspect(a):
    out=dict(Comando='NO_RECONOCIDO',TransaccionCoincide=False,CodigoRTMP='NO_RECONOCIDO',Nivel='NO_RECONOCIDO',DesafioValido=False,LongitudNonce=0,ParametrosDesafio=0,Resultado='RESPUESTA_NO_CONCLUYENTE')
    if len(a)!=4:return out,None
    cmd,tx,props,info=a
    if cmd in ('_result','_error','onStatus'):out['Comando']=cmd
    out['TransaccionCoincide']=type(tx) is float and tx==1
    if not isinstance(info,dict) or not isinstance(props,(dict,type(None))):return out,None
    code=info.get('code');level=info.get('level');desc=info.get('description','')
    if isinstance(code,str) and code in KNOWN_CODES:out['CodigoRTMP']=code
    if level in ('status','error','warning'):out['Nivel']=level
    if not out['TransaccionCoincide'] or not isinstance(desc,str) or len(desc)>2048:return out,None
    if 'reason=badauth' in desc or 'code=403' in desc:
        out['Resultado']='AUTENTICACION_RECHAZADA';return out,None
    if 'reason=needauth' in desc:
        out['Resultado']='DESAFIO_NO_ADMITIDO'
        if cmd not in ('_result','_error') or code!='NetConnection.Connect.Rejected' or level not in ('status','error'):return out,None
        # Match the SWF's literal split, not URL decoding. Reject duplicates,
        # unknown parameters and non-unreserved challenge bytes.
        prefix,sep,query=desc.partition('?')
        if not sep or '?' in query:return out,None
        fields=query.split('&');out['ParametrosDesafio']=len(fields)
        if not 1<=len(fields)<=16:return out,None
        d={}
        for field in fields:
            k,sep,v=field.partition('=')
            if not sep or k in d:return out,None
            d[k]=v
        n=d.get('challenge','');out['LongitudNonce']=len(n)
        if set(d)!={'reason','code','challenge'} or d['reason']!='needauth' or d['code']!='401' or not re.fullmatch(r'[0-9a-fA-F]{32}',n):return out,None
        out['CodigoDesafio']=401
        out.update(DesafioValido=True,Resultado='DESAFIO_VALIDO');return out,n
    if cmd=='_error' or level=='error' or (isinstance(code,str) and code in KNOWN_CODES-{'NetConnection.Connect.Success'}):
        out['Resultado']='AUTENTICACION_RECHAZADA';return out,None
    if cmd=='_result' and code=='NetConnection.Connect.Success' and level=='status':
        out['Resultado']='CONNECT_ACEPTADO_EXPLICITAMENTE'
    return out,None

def connect_object(tcurl):
    # Profile captured from FFmpeg 7.1.5 using synthetic local credentials.
    # This is not a verified Flash Player wire capture.
    return {'app':'','flashVer':'LNX 9,0,124,2','tcUrl':tcurl,
            'fpad':False,'capabilities':15,'audioCodecs':4071,
            'videoCodecs':252,'videoFunction':1}

def login_result(a):
    out=dict(Comando='NO_RECONOCIDO',TransaccionCoincide=False,CodigoNumerico=None,Resultado='LOGIN_NO_CONCLUYENTE')
    if len(a)!=4:return out
    cmd,tx,obj,value=a
    if cmd in ('_result','_error','onStatus'):out['Comando']=cmd
    out['TransaccionCoincide']=type(tx) is float and tx==2
    if not out['TransaccionCoincide'] or obj is not None:return out
    if type(value) is float and value in (200,401,403):out['CodigoNumerico']=int(value)
    if cmd=='_error' or out['CodigoNumerico'] in (401,403):out['Resultado']='LOGIN_RECHAZADO';return out
    if isinstance(value,dict):
        if value.get('code') in ('NetConnection.Connect.Rejected','NetConnection.Connect.Failed') or value.get('level')=='error':out['Resultado']='LOGIN_RECHAZADO'
        return out
    if cmd=='_result' and type(value) is float and value==200:out['Resultado']='LOGIN_200_EXPLICITO'
    return out


def record():
    return dict(Diagnostico='VICECAM-DIAG-24-RE6',Equipo=socket.gethostname(),Destino=HOST,Puerto=PORT,
        Resultado='NO_VERIFICADO',ConexionesIntentadas=0,MaximoConexiones=1,TCPConectado=False,
        HandshakeCompleto=False,ConnectEnviado=False,RespuestaDesafioEnviada=False,
        Login200Explicito=False,LoginCabeceraCompleta=False,AutenticacionVerificada=False,
        CreateStreamEnviado=False,StreamIDAsignado=None,CreateStreamCabeceraCompleta=False,
        VideoSolicitado=False,Canal='NVR1',Flujo='ch0_1.264',PlayStartVerificado=False,
        PlayStartProvisional=False,MensajesVideo=0,BytesVideo=0,PaquetesAVCNALU=0,
        MensajesVideoSinStreamID=0,PaquetesAVCSinStreamID=0,ReintentosAutomaticos=0,SocketCerrado=False,Error=None)

def stream_result(a):
    if len(a)!=4:return None
    cmd,tx,obj,value=a
    if cmd!='_result' or type(tx) is not float or tx!=3 or obj is not None:return None
    if type(value) is not float or not 1<=value<=2147483647 or not value.is_integer():return None
    return int(value)

def examine(s,pwd,r,tcurl,permit_play,capture=None):
    w=Wire(s,12)
    try:
        w.handshake();r['HandshakeCompleto']=True
        w.command('connect',1,connect_object(tcurl),100,'',USER,digest('',pwd));r['ConnectEnviado']=True
        a=w.receive();obs,nonce=inspect(a);r['Respuesta']=obs
        if obs['Resultado']!='DESAFIO_VALIDO' or nonce is None:
            r['Resultado']='SIN_DESAFIO_VALIDO';return
        w.allow_second_type1=w.provisional is not None;w.provisional=None
        w.command('login?method=md5&nonce='+nonce+'&username='+USER+'&digest='+digest(nonce,pwd),2,None)
        r['RespuestaDesafioEnviada']=True
        a=w.receive();ans=login_result(a);r['RespuestaLogin']=ans
        if ans['Resultado']!='LOGIN_200_EXPLICITO':r['Resultado']=ans['Resultado'];return
        r['Login200Explicito']=True;r['LoginCabeceraCompleta']=w.provisional is None
        r['AutenticacionVerificada']=r['LoginCabeceraCompleta']
        # An application-level 200 is explicit; missing incoming stream ID remains unverified.
        w.allow_second_type1=w.provisional is not None;w.provisional=None
        w.command('createStream',3,None);r['CreateStreamEnviado']=True
        a=w.receive();sid=stream_result(a)
        if sid is None:r['Resultado']='CREATESTREAM_NO_VALIDADO';return
        r['StreamIDAsignado']=sid;r['CreateStreamCabeceraCompleta']=w.provisional is None
        if not permit_play:r['Resultado']='STREAM_ASIGNADO_SIN_PLAY';return
        # Only the assigned stream, one play request, live only. Never send play on login error.
        w.message(20,b''.join(map(enc,['play',0,None,'ch0_1.264',-1])),cs=8,sid=sid)
        r['VideoSolicitado']=True;w.playback=True;w.end=min(w.end,time.monotonic()+5)
        w.allow_second_type1=w.provisional is not None;w.provisional=None
        r['Resultado']='PLAY_SIN_VIDEO_VALIDADO'
        for _ in range(128):
            try:typ,msid,data=w.receive(envelope=True)
            except (TimeoutError,EOFError):break
            if typ in (20,17):
                if not data:raise ProtocolError('COMANDO_VACIO')
                if data[0]=='_error':r['Resultado']='PLAY_RECHAZADO';return
                if data[0]=='onStatus':
                    if len(data)!=4 or not isinstance(data[3],dict):raise ProtocolError('STATUS_AMBIGUO')
                    info=data[3];code=info.get('code');level=info.get('level')
                    if level=='error' or code in ('NetStream.Play.Failed','NetStream.Play.StreamNotFound','NetStream.Play.Stop','NetStream.Play.UnpublishNotify','NetConnection.Connect.Rejected','NetConnection.Connect.Closed','NetConnection.Connect.Failed'):
                        r['Resultado']='PLAY_RECHAZADO_O_FINALIZADO';return
                    if code=='NetStream.Play.Start' and level=='status':
                        if msid==sid:r['PlayStartVerificado']=True
                        elif msid is None:r['PlayStartProvisional']=True
                        else:raise ProtocolError('STATUS_STREAM_DISTINTO')
                continue
            if msid not in (sid,None):raise ProtocolError('MEDIA_STREAM_DISTINTO')
            if typ==9:
                if capture is not None and msid==sid:
                    capture.feed(data)
                r['MensajesVideo']+=1;r['BytesVideo']+=len(data)
                if msid is None:r['MensajesVideoSinStreamID']+=1
                if len(data)>5 and data[0]&15==7 and data[1]==1 and data[0]>>4 in (1,2):
                    r['PaquetesAVCNALU']+=1
                    if msid is None:r['PaquetesAVCSinStreamID']+=1
                if capture is not None:
                    if capture.ready and r['PlayStartVerificado']:
                        r['Resultado']='MUESTRA_AVC_VALIDADA_PARA_DECODIFICAR';return
                elif r['PaquetesAVCNALU']-r['PaquetesAVCSinStreamID']>=2 and r['PlayStartVerificado']:
                    r['Resultado']='VIDEO_AVC_RECIBIDO_STREAM_VALIDADO';return
        if r['PaquetesAVCNALU']>0:r['Resultado']='VIDEO_AVC_RECIBIDO_CONFIRMACION_PARCIAL'
        elif r['MensajesVideo']>0:r['Resultado']='MENSAJES_VIDEO_RECIBIDOS_CODEC_NO_VERIFICADO'
        elif r['PlayStartVerificado']:r['Resultado']='PLAY_START_SIN_VIDEO'
    finally:
        r.update(BytesRecibidos=w.total,PrimeraCabeceraRespuesta=w.first_header,UltimaCabeceraRespuesta=w.last_header,MensajesControl=w.control,EventosControl=w.control_events,CabecerasCompatibilidad=w.compat)


def avcc_length(data):
    # AVCDecoderConfigurationRecord: require at least one SPS and PPS.
    if len(data)<7 or data[0]!=1 or data[4]&0xfc!=0xfc or data[5]&0xe0!=0xe0:
        raise ProtocolError('AVCC_INVALIDO')
    size=(data[4]&3)+1
    if size==3:raise ProtocolError('AVCC_LONGITUD_NAL_INVALIDA')
    pos=6
    def entries(count,kind):
        nonlocal pos
        if not count:raise ProtocolError('AVCC_SIN_PARAMETROS')
        for _ in range(count):
            if pos+2>len(data):raise ProtocolError('AVCC_TRUNCADO')
            n=int.from_bytes(data[pos:pos+2],'big');pos+=2
            if n<1 or pos+n>len(data) or data[pos]&31!=kind:raise ProtocolError('AVCC_NAL_INVALIDA')
            pos+=n
    entries(data[5]&31,7)
    if pos>=len(data):raise ProtocolError('AVCC_TRUNCADO')
    count=data[pos];pos+=1;entries(count,8)
    # High-profile extension is preserved unchanged, decoded by FFmpeg later.
    return size

class Sample:
    def __init__(self):self.config=None;self.frame=None;self.nalsize=None
    @property
    def ready(self):return self.config is not None and self.frame is not None
    def feed(self,data):
        if len(data)<5 or data[0]&15!=7:return
        if data[1]==0:
            self.nalsize=avcc_length(data[5:]);self.config=b'\x17\x00\0\0\0'+data[5:];self.frame=None
        elif data[1]==1 and self.config is not None and data[0]>>4==1:
            p=5;idr=False
            while p<len(data):
                if p+self.nalsize>len(data):raise ProtocolError('NAL_TRUNCADA')
                n=int.from_bytes(data[p:p+self.nalsize],'big');p+=self.nalsize
                if n<1 or p+n>len(data):raise ProtocolError('NAL_LONGITUD_INVALIDA')
                if data[p]&0x80:raise ProtocolError('NAL_CABECERA_INVALIDA')
                idr=idr or data[p]&31==5;p+=n
            if idr and p==len(data):self.frame=b'\x17\x01\0\0\0'+data[5:]
    def flv(self):
        if not self.ready:raise ProtocolError('MUESTRA_INCOMPLETA')
        def tag(b):return b'\x09'+len(b).to_bytes(3,'big')+b'\0'*7+b+(11+len(b)).to_bytes(4,'big')
        # Single-frame diagnostic, deliberately normalized DTS/PTS=0, no audio.
        return b'FLV\x01\x01\0\0\0\x09\0\0\0\0'+tag(self.config)+tag(self.frame)



class VideoClock:
    # Remux only; preserve input DTS for diagnosis, never modify NAL payload or CTS.
    # On a discontinuity use a monotonic reception clock for the rest of this session.
    def __init__(self):
        self.base=None;self.last=None;self.last_raw=None;self.last_arrival=None
        self.anchor_arrival=None;self.anchor_output=None;self.mode='RTMP_ORIGINAL';self.switch=None;self.trace=[];self.adjusted=0
    def timestamp(self,raw,arrival,header=None):
        if type(raw) is not int or not 0<=raw<=0xffffffff:raise ProtocolError('TIMESTAMP_VIDEO_NO_VERIFICADO')
        if self.base is None:self.base=raw
        original=(raw-self.base)&0xffffffff
        if self.last is None:out=0
        elif self.mode=='RTMP_ORIGINAL':
            elapsed=max(0,round((arrival-self.last_arrival)*1000))
            max_step=max(2000,elapsed+500)
            if original<self.last or original-self.last>max_step:
                self.mode='RECEPCION_MONOTONICA';self.anchor_arrival=arrival
                self.anchor_output=self.last+max(1,elapsed)
                self.switch=dict(TimestampOriginalAnterior=self.last_raw,TimestampOriginal=raw,RelativoCandidato=original,UltimoEmitido=self.last,IntervaloRecepcionMs=elapsed,LimiteSaltoMs=max_step,SalidaMs=self.anchor_output,Causa='RETROCESO' if original<self.last else 'SALTO_ADELANTE',Cabecera=header)
                out=self.anchor_output;self.adjusted+=1
            else:out=original
        else:
            out=max(self.last+1,self.anchor_output+round((arrival-self.anchor_arrival)*1000));self.adjusted+=1
        # Output timestamps are FLV uint32, independent of the capture deadline.
        if not 0<=out<=0xffffffff:raise ProtocolError('RELOJ_SALIDA_LIMITE')
        self.last=out;self.last_raw=raw;self.last_arrival=arrival
        self.trace.append(dict(Original=raw,RelativoCandidato=original,SalidaMs=out,Modo=self.mode,Cabecera=header))
        if len(self.trace)>12:self.trace.pop(0)
        return out
    def report(self):return dict(Modo=self.mode,FotogramasAjustados=self.adjusted,PrimeraDiscontinuidad=self.switch,UltimosFotogramas=self.trace)

class FrameHealth:
    def __init__(self,start):self.start=start;self.last=start;self.count=0;self.maxgap=0.;self.longgaps=0;self.first=None
    def frame(self,now):
        gap=max(0.,now-self.last);self.maxgap=max(self.maxgap,gap);self.longgaps+=int(gap>5)
        if self.first is None:self.first=now-self.start
        self.last=now;self.count+=1
    def report(self,now):
        elapsed=max(0.,now-self.start);tail=max(0.,now-self.last);gap=max(self.maxgap,tail)
        fps=self.count/elapsed if elapsed>0 else 0.
        return dict(Fotogramas=self.count,FPSRecepcion=round(fps,3),MayorPausaSegundos=round(gap,3),PausasMayores5s=self.longgaps+int(tail>5),PrimerFotogramaSegundos=round(self.first,3) if self.first is not None else None,ColaSinFotogramasSegundos=round(tail,3),UmbralFPS=5,UmbralPausaSegundos=5,DirectoFluido=(fps>=5 and gap<=5 and self.count>=2))

MAX_PLAY_MESSAGES=16384
MAX_EXTENDED_SECONDS=600
MAX_EXTENDED_MESSAGES=131072

def continuous(s,pwd,r,tcurl,output,seconds=25,auth_done=None):
    if r.get('Canal') not in CHANNELS or r.get('Flujo') not in (CHANNELS[r['Canal']],HD_CHANNELS[r['Canal']]):
        raise ProtocolError('CANAL_NO_ADMITIDO')
    w=Wire(s,12);w.limit=(64 if seconds>120 or r["Flujo"]==HD_CHANNELS[r["Canal"]] else 8)*1024*1024;w.control_limit=1024 if seconds>120 or r["Flujo"]==HD_CHANNELS[r["Canal"]] else 64;w.continuous=True;clock=VideoClock();health=None
    try:
        w.handshake();r['HandshakeCompleto']=True
        w.command('connect',1,connect_object(tcurl),100,'',USER,digest('',pwd));r['ConnectEnviado']=True
        a=w.receive();obs,nonce=inspect(a);r['Respuesta']=obs
        if obs['Resultado']!='DESAFIO_VALIDO' or nonce is None:
            r['Resultado']='SIN_DESAFIO_VALIDO';return
        w.allow_second_type1=w.provisional is not None;w.provisional=None
        w.command('login?method=md5&nonce='+nonce+'&username='+USER+'&digest='+digest(nonce,pwd),2,None)
        r['RespuestaDesafioEnviada']=True
        a=w.receive();ans=login_result(a);r['RespuestaLogin']=ans
        if ans['Resultado']!='LOGIN_200_EXPLICITO':r['Resultado']=ans['Resultado'];return
        r['Login200Explicito']=True;r['LoginCabeceraCompleta']=w.provisional is None
        r['AutenticacionVerificada']=r['LoginCabeceraCompleta']
        if auth_done is not None:auth_done()
        # An application-level 200 is explicit; missing incoming stream ID remains unverified.
        w.allow_second_type1=w.provisional is not None;w.provisional=None
        w.command('createStream',3,None);r['CreateStreamEnviado']=True
        a=w.receive();sid=stream_result(a)
        if sid is None:r['Resultado']='CREATESTREAM_NO_VALIDADO';return
        r['StreamIDAsignado']=sid;r['CreateStreamCabeceraCompleta']=w.provisional is None
        # Only the assigned stream, one play request, live only. Never send play on login error.
        w.message(20,b''.join(map(enc,['play',0,None,r['Flujo'],-1])),cs=8,sid=sid)
        r['VideoSolicitado']=True;w.playback=True
        w.end=time.monotonic()+seconds
        w.allow_second_type1=w.provisional is not None;w.provisional=None
        r['Resultado']='PLAY_SIN_VIDEO_VALIDADO'
        cfg=None;nal_size=None;base=None;last=None;started=time.monotonic();health=FrameHealth(started)
        if 'InicioRecepcion' in r:r['InicioRecepcion']=started
        message_limit=MAX_EXTENDED_MESSAGES if seconds>120 or r["Flujo"]==HD_CHANNELS[r["Canal"]] else MAX_PLAY_MESSAGES
        r['LimiteMensajesRTMP']=message_limit;r['MensajesRTMPProcesados']=0;r['TiposMensajesRTMP']={}
        for _ in range(message_limit):
            try:typ,msid,data=w.receive(envelope=True)
            except TimeoutError:
                if time.monotonic()<w.end:raise
                r['Fin']='LIMITE_TIEMPO';break
            except EOFError:
                r['Fin']='CIERRE_NVR';break
            r['MensajesRTMPProcesados']+=1
            key=str(typ);r['TiposMensajesRTMP'][key]=r['TiposMensajesRTMP'].get(key,0)+1
            if typ in (20,17):
                if not data:raise ProtocolError('COMANDO_VACIO')
                if data[0]=='_error':r['Resultado']='PLAY_RECHAZADO';return
                if data[0]=='onStatus':
                    if len(data)!=4 or not isinstance(data[3],dict):raise ProtocolError('STATUS_AMBIGUO')
                    info=data[3];code=info.get('code');level=info.get('level')
                    if level=='error' or code in ('NetStream.Play.Failed','NetStream.Play.StreamNotFound','NetStream.Play.Stop','NetStream.Play.UnpublishNotify','NetConnection.Connect.Rejected','NetConnection.Connect.Closed','NetConnection.Connect.Failed'):
                        r['EstadoPlayFinal']={'Codigo':code if code in ('NetStream.Play.Failed','NetStream.Play.StreamNotFound','NetStream.Play.Stop','NetStream.Play.UnpublishNotify','NetConnection.Connect.Rejected','NetConnection.Connect.Closed','NetConnection.Connect.Failed') else 'OTRO','Nivel':level if level in ('error','status','warning') else 'OTRO','StreamIDCoincide':msid==sid}
                        r['Resultado']='PLAY_RECHAZADO_O_FINALIZADO';return
                    if code=='NetStream.Play.Start' and level=='status':
                        if msid==sid:r['PlayStartVerificado']=True;w.verified_video_sid=sid
                        elif msid is None:r['PlayStartProvisional']=True
                        else:raise ProtocolError('STATUS_STREAM_DISTINTO')
                continue
            if msid not in (sid,None):raise ProtocolError('MEDIA_STREAM_DISTINTO')
            if typ!=9:continue
            r['MensajesVideo']+=1;r['BytesVideo']+=len(data)
            if msid is None:r['MensajesVideoSinStreamID']+=1;continue
            if len(data)<5 or data[0]&15!=7:continue
            if data[1]==0:
                nal_size=avcc_length(data[5:]);w.video_nal_size=nal_size;cfg=data;r['ConfiguracionAVC']=True
                if base is not None:output.tag(cfg,last)
                continue
            if data[1]!=1 or cfg is None or data[0]>>4 not in (1,2):continue
            idr=check_nals(data,nal_size)
            if not r['PlayStartVerificado']:continue
            ts=w.last_timestamp
            if ts is None:raise ProtocolError('TIMESTAMP_VIDEO_NO_VERIFICADO')
            if base is None:
                if not idr or data[0]>>4!=1:continue
                base=ts;last=0;output.start();output.tag(cfg,0);r['FotogramaIDR']=True
            arrival=time.monotonic();dt=clock.timestamp(ts,arrival,w.last_video_header)
            output.tag(data,dt);last=dt;health.frame(arrival)
            r['FotogramasEnviados']+=1;r['PaquetesAVCNALU']+=1;r['DuracionVideoMs']=dt
        else:r['Fin']='LIMITE_MENSAJES'
        r['TiempoRecepcionSegundos']=round(time.monotonic()-started,3)
        if r['FotogramasEnviados']>=2 and r['DuracionVideoMs']>0:
            r['Resultado']='VIDEO_CONTINUO_ENVIADO_AL_REPRODUCTOR'
        elif r['FotogramasEnviados']:r['Resultado']='SOLO_FOTOGRAMA_INICIAL_ENVIADO'
    finally:
        if health is not None:r['CalidadDirecto']=health.report(time.monotonic())
        r.update(BytesRecibidos=w.total,AcknowledgementsEnviados=w.acks,MensajesControl=w.control,EventosControl=w.control_events,CabecerasCompatibilidad=w.compat,CompatibilidadTimestamp=w.ts_compat,FalloTimestamp=w.ts_failure,FragmentosFinalesRecuperados=w.final_recovered,ExposicionTimestamp=w.ts_exposure,RelojVideo=clock.report())


FLV_HEADER=b'FLV\x01\x01\0\0\0\x09\0\0\0\0'
def flv_tag(data,ts):
    if not 0<=ts<=0xffffffff or len(data)>0xffffff:raise ProtocolError('FLV_LIMITE')
    return b'\x09'+len(data).to_bytes(3,'big')+(ts&0xffffff).to_bytes(3,'big')+bytes([ts>>24])+b'\0'*3+data+(11+len(data)).to_bytes(4,'big')

def check_nals(data,size):
    p=5;idr=False;count=0
    while p<len(data):
        if p+size>len(data):raise ProtocolError('NAL_TRUNCADA')
        n=int.from_bytes(data[p:p+size],'big');p+=size
        if n<1 or p+n>len(data) or data[p]&0x80:raise ProtocolError('NAL_INVALIDA')
        idr=idr or data[p]&31==5;p+=n;count+=1
    if not count:raise ProtocolError('NAL_VACIA')
    return idr

class Output:
    def __init__(self,send):self.send=send;self.started=False
    def start(self):
        self.send(b'HTTP/1.1 200 OK\r\nContent-Type: video/x-flv\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n'+FLV_HEADER);self.started=True
    def tag(self,data,ts):self.send(flv_tag(data,ts))

class ChunkedOutput(Output):
    """HTTP/1.1 framing, with explicit EOF only after a normal capture end."""
    def __init__(self,send):
        super().__init__(send);self.finished=False
    def chunk(self,data):
        if self.finished or not data:raise ProtocolError('HTTP_CHUNK_INVALIDO')
        self.send(('%x\r\n'%len(data)).encode('ascii')+data+b'\r\n')
    def start(self):
        if self.started:raise ProtocolError('HTTP_INICIO_DUPLICADO')
        self.send(b'HTTP/1.1 200 OK\r\nContent-Type: video/x-flv\r\nCache-Control: no-store\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n')
        self.started=True;self.chunk(FLV_HEADER)
    def tag(self,data,ts):self.chunk(flv_tag(data,ts))
    def finish(self):
        if self.started and not self.finished:
            self.send(b'0\r\n\r\n');self.finished=True

def read_request(s,token,http11_only=False):
    s.settimeout(4);data=bytearray()
    while b'\r\n\r\n' not in data:
        chunk=s.recv(1024)
        if not chunk or len(data)+len(chunk)>8192:return False
        data.extend(chunk)
    line=bytes(data).split(b'\r\n',1)[0].split(b' ')
    return len(line)==3 and line[0]==b'GET' and hmac.compare_digest(line[1],('/'+token).encode('ascii')) and line[2] in ((b'HTTP/1.1',) if http11_only else (b'HTTP/1.0',b'HTTP/1.1'))

def record25():
    r=record();r.update(Diagnostico='VICECAM-DIAG-25D',DuracionObjetivoSegundos=LIVE_SECONDS,Estabilidad90sVerificada=False,ConfiguracionAVC=False,FotogramaIDR=False,FotogramasEnviados=0,DuracionVideoMs=0,Fin=None,Audio=False,ArchivoVideoGuardado=False,ReproductorConectado=False,HTTPServidorCerrado=False,DecodificacionClienteVerificada=False)
    return r

def endurance_ok(r):
    return (r.get('Resultado')=='VIDEO_CONTINUO_ENVIADO_AL_REPRODUCTOR'
            and r.get('Fin')=='LIMITE_TIEMPO'
            and r.get('TiempoRecepcionSegundos',0)>=LIVE_SECONDS-0.1
            and r.get('DuracionVideoMs',0)>=(LIVE_SECONDS-5)*1000
            and r.get('FotogramasEnviados',0)>=2
            and r.get('PlayStartVerificado') is True
            and r.get('Error') is None)

def channel_ok(r):
    return (r.get('Resultado')=='VIDEO_CONTINUO_ENVIADO_AL_REPRODUCTOR'
            and r.get('Fin')=='LIMITE_TIEMPO'
            and r.get('TiempoRecepcionSegundos',0)>=CHANNEL_SECONDS-0.1
            and r.get('DuracionVideoMs',0)>=(CHANNEL_SECONDS-5)*1000
            and r.get('FotogramasEnviados',0)>=2
            and r.get('PlayStartVerificado') is True
            and r.get('Error') is None)








# 26B: one isolated session per channel, no changes to the RTMP parser.
import threading
from concurrent.futures import ThreadPoolExecutor
PORTS={c:18765+i for i,c in enumerate(CHANNELS)}

def multi_record(channel):
    r=record25();r.pop('Estabilidad90sVerificada',None)
    r.update(Diagnostico='VICECAM-DIAG-26B',Canal=channel,Flujo=CHANNELS[channel],DuracionObjetivoSegundos=30,CanalValidado=False,InicioRecepcion=None,FinRecepcion=None)
    return r

def multi_worker(channel,listener,token,pwd,gate,dial,wait=60,seconds=30,auth_lock=None,quality="SD"):
    r=multi_record(channel);r.update(Diagnostico='VICECAM-DIAG-28D-RTMP',DuracionObjetivoSegundos=seconds,HTTPCierreCompleto=False,HTTPRespuestaError=None,AutenticacionSerializada=auth_lock is not None,EsperaTurnoAuthSegundos=None,DuracionAuthSegundos=None);viewer=None;s=None;held=False;auth_started=None
    if quality not in ("SD","HD"):raise ValueError("CALIDAD_INVALIDA")
    if quality=="HD":r["Flujo"]=HD_CHANNELS[channel]
    def release_auth():
        nonlocal held
        if held:
            r['DuracionAuthSegundos']=round(time.monotonic()-auth_started,3)
            held=False;auth_lock.release()
    try:
        listener.settimeout(wait)
        viewer,_=listener.accept();listener.close()
        if not read_request(viewer,token,http11_only=True):
            r['Resultado']='SOLICITUD_LOCAL_NO_ADMITIDA';return r
        viewer.settimeout(3);r['ReproductorConectado']=True
        # No camera connections until all four authorized HTTP clients are ready.
        gate.wait(timeout=wait+5)
        if auth_lock is not None:
            before=time.monotonic()
            if not auth_lock.acquire(timeout=50):raise TimeoutError()
            held=True;auth_started=time.monotonic();r['EsperaTurnoAuthSegundos']=round(auth_started-before,3)
        r['ConexionesIntentadas']=1
        s=dial(channel);r['TCPConectado']=True
        output=ChunkedOutput(viewer.sendall)
        continuous(s,pwd,r,'rtmp://'+HOST,output,seconds=seconds,auth_done=release_auth)
        release_auth()
        if not output.started:
            viewer.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n');r['HTTPRespuestaError']=502
        if r.get('Fin')=='LIMITE_TIEMPO' and output.started:
            output.finish();r['HTTPCierreCompleto']=output.finished
        r['CanalValidado']=(r.get('Resultado')=='VIDEO_CONTINUO_ENVIADO_AL_REPRODUCTOR' and r.get('Fin')=='LIMITE_TIEMPO' and r.get('TiempoRecepcionSegundos',0)>=seconds-0.1 and r.get('DuracionVideoMs',0)>=(seconds-5)*1000 and r.get('FotogramasEnviados',0)>=2 and r.get('PlayStartVerificado') is True and r.get('Error') is None and r['HTTPCierreCompleto'])
        if r['CanalValidado']:r['Resultado']='CANAL_%dS_SERVIDOR_VALIDADO'%seconds
    except threading.BrokenBarrierError:r['Resultado']='GRUPO_INCOMPLETO_SIN_INICIO'
    except ProtocolError as e:r['Resultado']='PROTOCOLO_NO_ADMITIDO';r['Error']=str(e)
    except TimeoutError:r['Resultado']='TIEMPO_LIMITE';r['Error']='TimeoutError'
    except Exception as e:r['Resultado']='CONEXION_INTERRUMPIDA';r['Error']=type(e).__name__
    finally:
        release_auth()
        if r['InicioRecepcion'] is not None:r['FinRecepcion']=time.monotonic()
        if s is not None:s.close();r['SocketCerrado']=True
        if viewer is not None:viewer.close()
        listener.close();r['HTTPServidorCerrado']=True
        if r['ConexionesIntentadas']==0:gate.abort()
    return r

def dial_nvr(channel):
    return socket.create_connection((HOST,PORT),timeout=4)

def summarize_multi(rows,seconds=30):
    complete=all(r['CanalValidado'] for r in rows)
    starts=[r['InicioRecepcion'] for r in rows if r['InicioRecepcion'] is not None]
    ends=[r['FinRecepcion'] for r in rows if r['FinRecepcion'] is not None]
    overlap=max(0,min(ends)-max(starts)) if len(starts)==len(ends)==4 else 0
    quality=sum(bool(r.get('CalidadDirecto',{}).get('DirectoFluido')) and bool(r['CanalValidado']) for r in rows)
    return dict(CanalesDirectoEstable=quality,ResultadoCalidadDirecto='DIRECTO_4_CANALES_VALIDADO' if quality==4 and complete and overlap>=seconds-5 else 'DIRECTO_CALIDAD_PARCIAL',Resultado='CUATRO_CANALES_SIMULTANEOS_VALIDADOS' if complete and overlap>=seconds-5 else 'VALIDACION_SIMULTANEA_PARCIAL',CanalesValidados=sum(r['CanalValidado'] for r in rows),ConexionesIntentadas=sum(r['ConexionesIntentadas'] for r in rows),SolapamientoSesionesSegundos=round(overlap,3),FotogramasEnviados=sum(r['FotogramasEnviados'] for r in rows))

def run_multi(listeners,token,pwd,dial=dial_nvr,wait=60,seconds=30):
    gate=threading.Barrier(4);auth_lock=threading.Lock()
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs=[pool.submit(multi_worker,c,listeners[c],token+'/'+c,pwd,gate,dial,wait,seconds,auth_lock) for c in CHANNELS]
        return [j.result() for j in jobs]









# Metadata only; a candidate is not proof of a real RTMP header.
def describe_boundary(w, data, offset, current):
    h=data[offset:]; result={'Disponible':bool(h)}
    if not h:return result
    fmt=h[0]>>6; cs=h[0]&63; pos=1
    if cs==0:
        if len(h)<2:return result
        cs=64+h[1];pos=2
    elif cs==1:
        if len(h)<3:return result
        cs=64+int.from_bytes(h[1:3],'little');pos=3
    state=w.states.get(cs)
    result.update(Formato=fmt,ChunkStreamID=cs,MismoCanal=cs==current,EstadoPrevio=state is not None,MensajePendiente=bool(state and len(state['b'])<state['n']))
    if fmt==0 and len(h)>=pos+11:
        size=int.from_bytes(h[pos+3:pos+6],'big');typ=h[pos+6];sid=int.from_bytes(h[pos+7:pos+11],'little')
        plausible=(typ in (8,9,18) and sid==w.verified_video_sid and 1<=size<=262144) or (typ in (1,3,4,5,6) and cs==2 and sid==0 and 1<=size<=10)
        result.update(CabeceraCompleta=True,TipoCandidato=typ,LongitudCandidata=size,StreamCoincide=sid==w.verified_video_sid,CabeceraPlausible=plausible)
    elif fmt in (1,2,3) and state:
        result.update(TipoPrevio=state['t'],StreamPrevioCoincide=state['sid']==w.verified_video_sid,BytesPendientesPrevios=state['n']-len(state['b']))
    return result

def analyze_33d(st, cs, chunk, nal_size, data):
    # Metadata only. No raw bytes or payload hashes leave this function.
    rem=st['n']-len(st['b']); parts=(rem+chunk-1)//chunk if chunk>0 else 0
    if not (2<=parts<=12 and 0<rem<=32768 and nal_size in (1,2,4)):
        return {'Estado':'FUERA_DE_LIMITES'}
    out=[]; marker=0xc0|cs; nodes=0; deadline=time.monotonic()+.2
    class AnalysisLimit(Exception):pass
    def walk(i,pos,left,payload,layout,matching):
        nonlocal nodes
        nodes+=1
        if nodes>4096 or time.monotonic()>deadline:raise AnalysisLimit()
        if left==0:
            if not next_video_header(data,pos,cs,st):return
            full=bytes(st['b'])+payload
            if len(full)!=st['n'] or len(full)<5 or full[0] not in (0x17,0x27) or full[1]!=1:return
            try:check_nals(full,nal_size)
            except ProtocolError:return
            out.append((layout,matching));return
        if i and (pos>=len(data) or data[pos]!=marker):return
        pos+=bool(i);take=min(chunk,left)
        for ext in (0,4):
            end=pos+ext+take
            if end>len(data):continue
            eq=(ext==0 or int.from_bytes(data[pos:pos+4],'big')==st.get('extended_value'))
            walk(i+1,end,left-take,payload+data[pos+ext:end],layout+('E' if ext else 'O'),matching and eq)
    try:walk(0,0,rem,b'', '',True)
    except AnalysisLimit:return {'Estado':'LIMITE_ANALISIS','Nodos':nodes}
    return {'Estado':'ANALIZADO','Candidatos':len(out),'Omitidos':sum(x[0]=='O'*parts for x in out),'Presentes':sum(x[0]=='E'*parts for x in out),'Mixtos':sum('O' in x[0] and 'E' in x[0] for x in out),'CamposPresentesCoincidentes':sum(x[1] for x in out),'Unico':out[0][0] if len(out)==1 else None,'Nodos':nodes}

def boundary_evidence(w,st,cs,look,take,omitted,present):
    result=dict(MarcadorSinExtension=omitted,MarcadorConExtension=present,Caso='AMBOS_MARCADORES' if omitted else 'NINGUN_MARCADOR',OmisionesConfirmadasEnEsteMensaje=bool(st.get('omit_ext_confirmed')),OffsetPayload=len(st['b']),LongitudMensaje=st['n'],LookaheadAdicionalCompleto=False)
    # The original parser will stop regardless; inspect up to 17 additional bytes
    # within 0.3 seconds. No payload, nonce, digest or raw hex is reported.
    old=w.end;w.end=min(old,time.monotonic()+.3)
    try:
        look+=w.read(17);result['LookaheadAdicionalCompleto']=True
    except (TimeoutError,EOFError,OSError,ProtocolError):pass
    finally:w.end=old
    result['CandidatoSinExtension']=describe_boundary(w,look,take,cs)
    result['CandidatoConExtension']=describe_boundary(w,look,take+4,cs)
    if omitted and present:
        rem=st['n']-len(st['b']);parts=(rem+w.chunk-1)//w.chunk
        meta={'Estado':'FUERA_DE_LIMITES','FragmentosPendientes':parts,'NALSize':w.video_nal_size}
        if 2<=parts<=12 and 0<rem<=32768 and w.video_nal_size in (1,2,4):
            if not result['LookaheadAdicionalCompleto']:
                meta['Estado']='LOOKAHEAD_INCOMPLETO'
            else:
                old=w.end;w.end=min(old,time.monotonic()+1.5)
                try:
                    target=rem+4*parts+parts-1+18
                    look+=w.read(max(0,target-len(look)))
                    meta.update(analyze_33d(st,cs,w.chunk,w.video_nal_size,look))
                except (TimeoutError,EOFError,OSError,ProtocolError):meta['Estado']='LOOKAHEAD_INCOMPLETO'
                except Exception:meta['Estado']='ERROR_INSTRUMENTACION'
                finally:w.end=old
        result['Analisis33D']=meta
    return result


