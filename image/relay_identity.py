"""Validate the public relay settings. This module never needs a station secret."""
from pathlib import Path
import hmac
import http.client
import json
import re
import socket
import ssl

NAME = 'radio.adsb-platform.invalid'  # identity of the pinned leaf, independent of DNS
PORT = 48479
SETTINGS = Path(__file__).with_name('relay-public.json')


def valid_username(name):
    """A user-chosen display name, never a machine or login identifier."""
    return isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{2,23}', name) is not None


def load(path=SETTINGS):
    if not path.exists():
        return '', ''
    data = json.loads(path.read_text('ascii'))
    if set(data) != {'hostname','certificate'}:
        raise ValueError('Only the hostname and public certificate belong in this file.')
    name, pem = data['hostname'], data['certificate']
    if (not isinstance(name,str) or not 4<=len(name)<=253 or
            not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',name) or
            name.endswith(('.invalid','.local','.localhost','.internal','.test'))):
        raise ValueError('Enter a public DNS hostname without scheme or port.')
    if (not isinstance(pem,str) or len(pem)>4096 or
            not re.fullmatch(r'-----BEGIN CERTIFICATE-----[a-zA-Z0-9+/=\r\n]+-----END CERTIFICATE-----\s*',pem)):
        raise ValueError('Use only the public relay certificate.')
    context(pem)
    return name,pem


def context(pem):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=pem)
    return ctx


class RelayConnection(http.client.HTTPConnection):
    """TLS with an exact leaf pin. Never use the system roots or a proxy."""
    def __init__(self,host,pem,timeout=6):
        super().__init__(host,PORT,timeout=timeout)
        self.expected = ssl.PEM_cert_to_DER_cert(pem)
        self.context = context(pem)

    def connect(self):
        if self._tunnel_host:
            raise ValueError('Proxies are not supported.')
        raw=socket.create_connection((self.host,self.port),self.timeout)
        try:
            self.sock=self.context.wrap_socket(raw,server_hostname=NAME)
            if not hmac.compare_digest(self.sock.getpeercert(binary_form=True), self.expected):
                raise ssl.SSLError('Wrong relay certificate.')
        except BaseException:
            raw.close()
            self.close()
            raise
