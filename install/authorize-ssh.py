#!/usr/bin/env python3
"""Append a single dedicated public key with forced command; no sshd changes."""
import os,pathlib,re,stat,sys,subprocess
if os.getuid()==0 or pathlib.Path.home()!=pathlib.Path('/home/vicecam-public'):sys.exit('DEDICATED_ACCOUNT_REQUIRED')
home=pathlib.Path.home(); gateway=home/'vicecam-server/gateway.py'; ssh=home/'.ssh'; authorized=ssh/'authorized_keys'
if len(sys.argv)!=2 or not gateway.is_file() or gateway.is_symlink():sys.exit('USAGE_OR_GATEWAY_INVALID')
pub=pathlib.Path(sys.argv[1]); line=pub.read_text().strip(); m=re.fullmatch(r'ssh-ed25519 ([A-Za-z0-9+/=]+)(?: [^\r\n]*)?',line)
if not m or len(line)>1024:sys.exit('PUBLIC_KEY_INVALID')
subprocess.run(['ssh-keygen','-lf',str(pub)],check=True,stdout=subprocess.DEVNULL)
os.umask(0o077);ssh.mkdir(mode=0o700,exist_ok=True)
if ssh.is_symlink() or ssh.stat().st_uid!=os.getuid() or stat.S_IMODE(ssh.stat().st_mode)!=0o700:sys.exit('SSH_DIRECTORY_UNSAFE')
entry='restrict,command="/usr/bin/python3 -B '+str(gateway)+'" ssh-ed25519 '+m[1]+' vicecam-public-review'
fd=os.open(authorized,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,'r+',encoding='utf-8') as f:
    import fcntl
    fcntl.flock(f,fcntl.LOCK_EX);s=os.fstat(f.fileno())
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>1048576:sys.exit('AUTHORIZED_KEYS_UNSAFE')
    old=f.read();matches=[x for x in old.splitlines() if m[1] in x.split()]
    if matches==[entry]: print('ALREADY_AUTHORIZED');sys.exit(0)
    if matches:sys.exit('KEY_ALREADY_PRESENT_WITH_DIFFERENT_RESTRICTIONS')
    f.seek(0,2);f.write(('\n' if old and not old.endswith('\n') else '')+entry+'\n');f.flush();os.fsync(f.fileno())
print('RESTRICTED_KEY_AUTHORIZED')
