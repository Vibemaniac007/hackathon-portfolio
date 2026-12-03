"""Read one fresh JPEG from the organizer gateway; never control shared capture."""
import base64
from datetime import datetime
from email.utils import parsedate_to_datetime
import ipaddress
from urllib.parse import urlsplit, quote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class GatewayCamera:
    def __init__(self, base, robot_id, source='front', opener=None):
        url = urlsplit(base)
        try:
            address = ipaddress.ip_address(url.hostname or '')
        except ValueError:
            raise ValueError('Gateway must use a private LAN IP address')
        if (url.scheme not in ('http', 'https') or not address.is_private or
                address.is_loopback or address.is_unspecified or url.username or url.password or
                url.path not in ('', '/') or url.query or url.fragment):
            raise ValueError('Use a private LAN gateway base URL without credentials or a path')
        if not robot_id or source not in ('front', 'tray-1', 'tray-2'):
            raise ValueError('Robot ID and valid camera source required')
        self.url = base.rstrip('/') + '/api/acu/robots/' + quote(robot_id, safe='') + '/cameras/' + source + '/latest'
        self.opener = opener or build_opener(NoRedirect())

    def snapshot(self):
        from src.integration.service import decode_robot_jpeg
        try:
            with self.opener.open(Request(self.url, headers={'Accept': 'image/jpeg', 'Cache-Control': 'no-cache'}), timeout=2) as response:
                if response.headers.get('Content-Type', '').split(';')[0] != 'image/jpeg':
                    raise ValueError('Gateway did not return a JPEG')
                # Gateway receipt time is not sensor exposure time. Require <=3 seconds
                # relative to gateway Date to avoid accepting its full 10-second cache.
                received = datetime.fromisoformat(response.headers.get('X-Received-At', '').replace('Z', '+00:00'))
                server_time = parsedate_to_datetime(response.headers.get('Date', ''))
                if received.tzinfo is None or server_time.tzinfo is None:
                    raise ValueError('Missing timezone on gateway timestamps')
                age = (server_time - received).total_seconds()
                if not -1 <= age <= 3:
                    raise ValueError('Gateway camera frame is stale')
                raw = response.read(2 * 1024 * 1024 + 1)
                return decode_robot_jpeg(base64.b64encode(raw).decode('ascii'))
        except HTTPError as exc:
            raise RuntimeError('Gateway camera unavailable (HTTP %s); organizer must publish fresh frames' % exc.code) from exc
        except (URLError, OSError, ValueError) as exc:
            raise RuntimeError('Gateway camera unavailable: %s' % exc) from exc
