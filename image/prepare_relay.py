"""Set a hostname and public certificate for a future build, after a health check."""
import argparse
from pathlib import Path
import json
import os
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from relay_identity import load, SETTINGS, RelayConnection


def prepare(host, certificate, target=SETTINGS):
    if certificate.stat().st_size>4096:
        raise ValueError("Only a public PEM certificate is accepted.")
    payload={'hostname': host.strip().lower(), 'certificate': certificate.read_text('ascii')}
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        trial=Path(temp)/'config'
        trial.write_text(json.dumps(payload,indent=2)+'\n',encoding='ascii')
        host,pem=load(trial)
        conn=RelayConnection(host,pem)
        try:
            conn.request('GET','/v1/health')
            with conn.getresponse() as response:
                if response.status!=200 or response.read(32)!=b'RADIO1':
                    raise ValueError('The target did not return the expected relay response.')
        finally:
            conn.close()
        os.replace(trial,target)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('hostname')
    p.add_argument('public_certificate',type=Path)
    args=p.parse_args()
    prepare(args.hostname,args.public_certificate)
    print('Verified relay and wrote image/relay-public.json. Rebuild and test before release.')
