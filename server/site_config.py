"""Non-secret site configuration shared by the central and mobile services."""
import ipaddress
import json
import re
from pathlib import Path

HOST_ROOT = Path.home() / 'vicecam-server/0.1.0'
PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
FIELDS = {'nvr_host','nvr_user','tapo_host','tapo_user','https_host'}

def unique(items):
    result = {}
    for key, val in items:
        if key in result: raise ValueError('DUPLICATE_FIELD')
        result[key] = val
    return result

def private_ipv4(value):
    if not isinstance(value, str): raise ValueError('INVALID_HOST')
    addr = ipaddress.IPv4Address(value)
    if not any(addr in net for net in PRIVATE_NETS): raise ValueError('PRIVATE_IPV4_REQUIRED')
    return str(addr)

def account(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}', value):
        raise ValueError('INVALID_CAMERA_ACCOUNT')
    return value

def https_host(value):
    if not isinstance(value,str) or len(value)>253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}ts\.net',value):
        raise ValueError('TAILSCALE_DNS_REQUIRED')
    return value

def load(path=None):
    if path is None:
        # The container has a fixed read-only bind mount; the host uses the same source file.
        container_path = Path('/run/vicecam/site.json')
        path = container_path if container_path.is_file() else HOST_ROOT/'site.json'
    with Path(path).open('rb') as stream: raw=stream.read(8193)
    if len(raw)>8192: raise ValueError('SITE_TOO_LARGE')
    data=json.loads(raw,object_pairs_hook=unique)
    if type(data) is not dict or set(data)!=FIELDS: raise ValueError('INVALID_SITE_FIELDS')
    return {'nvr_host':private_ipv4(data['nvr_host']), 'nvr_user':account(data['nvr_user']),
            'tapo_host':private_ipv4(data['tapo_host']), 'tapo_user':account(data['tapo_user']),
            'https_host':https_host(data['https_host'])}
