#!/usr/bin/env python3
"""Prepare a NEW isolated installation; no service start or sudo. Ubuntu 24.04."""
import argparse, getpass, hashlib, json, os, pathlib, re, secrets, shutil, socket, stat, subprocess, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'))
from site_config import load

def need(ok,msg):
    if not ok: raise RuntimeError(msg)

def write(path,data,mode=0o600):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'wb') as f: f.write(data)

def prepare(config):
    need(os.getuid()!=0,'DO_NOT_RUN_AS_ROOT')
    need(getpass.getuser()=='vicecam-public','DEDICATED_ACCOUNT_REQUIRED')
    home=pathlib.Path.home(); need(re.fullmatch(r'/home/vicecam-public',str(home)) is not None,'DEDICATED_HOME_REQUIRED')
    base=home/'vicecam-server'; central=base/'0.1.0'; mobile=base/'mobile-public'; unitdir=home/'.config/systemd/user'; unit=unitdir/'vicecam-public-mobile.service'
    need(not os.path.lexists(base) and not os.path.lexists(unit),'EXISTING_INSTALLATION_REFUSED')
    for cmd in ('docker','ffmpeg','findmnt','systemctl','ssh-keygen'): need(shutil.which(cmd), 'MISSING_'+cmd.upper())
    # Explicit rootless socket; do not use a system-wide or remote daemon.
    sock=pathlib.Path('/run/user')/str(os.getuid())/'docker.sock'; need(sock.is_socket(),'ROOTLESS_SOCKET_MISSING')
    env={**os.environ,'DOCKER_HOST':'unix://'+str(sock)}; env.pop('DOCKER_CONTEXT',None)
    security=json.loads(subprocess.check_output(['docker','info','--format','{{json .SecurityOptions}}'],env=env,timeout=15))
    need(any('name=rootless' in x for x in security),'ROOTLESS_REQUIRED')
    for port in (*range(18764,18770),18772):
        with socket.socket() as s:
            try:s.bind(('127.0.0.1',port))
            except OSError:raise RuntimeError('PORT_BUSY_'+str(port))
    cfg=load(config)
    pw=getpass.getpass('New mobile password (14–128 characters): '); confirm=getpass.getpass('Repeat: ')
    need(14<=len(pw)<=128 and pw==confirm,'PASSWORD_INVALID')
    salt=secrets.token_bytes(16); digest=hashlib.scrypt(pw.encode(),salt=salt,n=16384,r=8,p=1).hex(); del pw,confirm
    os.umask(0o077)
    # No overwrite; on a failure leave the newly created tree for inspection, never recursively delete.
    base.mkdir(mode=0o700); central.mkdir(mode=0o700); mobile.mkdir(mode=0o700); (central/'secrets').mkdir(mode=0o700)
    for name in ('server.py','nvr.py','tapo.py','site_config.py','Dockerfile','compose.yaml','.dockerignore'):write(central/name,(ROOT/'server'/name).read_bytes())
    write(central/'site.json',json.dumps(cfg).encode());write(central/'secrets/control.key',(secrets.token_hex(32)+'\n').encode())
    for name in ('mobile.py','site_config.py'):write(mobile/name,(ROOT/'mobile'/name).read_bytes())
    write(mobile/'auth.json',json.dumps({'salt':salt.hex(),'hash':digest}).encode());write(base/'gateway.py',(ROOT/'ssh/gateway.py').read_bytes())
    unitdir.mkdir(parents=True,exist_ok=True)
    for path in (home/'.config',home/'.config/systemd',unitdir):need(not path.is_symlink() and path.stat().st_uid==os.getuid() and not path.stat().st_mode & 0o022,'UNSAFE_UNIT_DIRECTORY')
    text='[Unit]\nDescription=ViceCam public review mobile\nAfter=network.target\n[Service]\nType=simple\nExecStart=/usr/bin/python3 -B %h/vicecam-server/mobile-public/mobile.py\nWorkingDirectory=%h/vicecam-server/mobile-public\nRuntimeDirectory=vicecam-public-mobile\nRuntimeDirectoryMode=0700\nUMask=0077\nNoNewPrivileges=yes\nMemoryMax=256M\nMemorySwapMax=0\nTasksMax=48\nCPUQuota=100%\nRestart=on-failure\n[Install]\nWantedBy=default.target\n'
    write(unit,text.encode())
    print(json.dumps({'result':'STAGED_NOT_STARTED','root':str(base),'services_started':False,'ssh_authorized':False,'serve_changed':False}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('config',type=pathlib.Path);a=p.parse_args()
    try:prepare(a.config)
    except Exception as e: print(json.dumps({'result':'ERROR','type':type(e).__name__,'reason':str(e) if isinstance(e,RuntimeError) else 'CHECK_LOCAL_SETUP','partial_stage_may_exist':True}));sys.exit(1)
