"""Manual local adapter demonstration; never contacts the team gateway or robot."""
import argparse
import json
import urllib.request
import urllib.error
from src.utils.file_manager import ROOT


def request(port, path, body=None):
    token = (ROOT / 'data/integration/service.token').read_text().strip()
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=data,
                                 headers={'Authorization': 'Bearer '+token, 'Content-Type': 'application/json'})
    # Do not send local biometric results through an environment-configured proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as response:
        return json.load(response)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--health', action='store_true')
    a = p.parse_args()
    try:
        if a.health:
            print(json.dumps(request(a.port, '/health'), indent=2))
            return
        print('Ensure only the consenting volunteer is in view. This demo saves no camera images.')
        if input('Confirm consent for this session; type YES: ') != 'YES':
            return
        session = request(a.port, '/v1/sessions', {'consent_confirmed': True})
        sid = session['session_id']
        while True:
            input('Press Enter to request one recognition attempt...')
            result = request(a.port, f'/v1/sessions/{sid}/recognize', {})
            print(json.dumps(result, indent=2))
            if result['status'] == 'candidate':
                answer = input('Check the person and displayed alias. Type CONFIRM to accept or RETRY to reject: ')
                if answer not in ('CONFIRM', 'RETRY'):
                    print('No decision sent. Session will expire.')
                    return
                result = request(a.port, f'/v1/sessions/{sid}/decision',
                                 {'request_id': result['request_id'], 'accepted': answer == 'CONFIRM'})
                print(json.dumps(result, indent=2))
            if result['status'] in ('confirmed', 'blocked'):
                return
    except urllib.error.HTTPError as exc:
        print(f'Local service rejected request ({exc.code}):', exc.read().decode())
        raise SystemExit(1)
    except (OSError, ValueError) as exc:
        raise SystemExit(f'Local service unavailable: {exc}')
    except (KeyboardInterrupt, EOFError):
        print('\nStopped. No confirmation sent for an unfinished request.')

if __name__ == '__main__':
    main()
