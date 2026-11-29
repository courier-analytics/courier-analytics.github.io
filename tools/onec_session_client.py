"""Local broker client. Never launch a browser, reconnect or retry a task."""
import json,socket
from onec_load_control import policy,Paused
from onec_session_service import SOCKET,validate


def request(payload):
    policy();validate(payload)
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2);client.connect(str(SOCKET))
            client.sendall(json.dumps(payload).encode()+b'\n');client.settimeout(270)
            data=b''
            while b'\n' not in data and len(data)<=4096:
                chunk=client.recv(4097-len(data))
                if not chunk:raise Paused('1C result unconfirmed; no task retry')
                data+=chunk
            if len(data)>4096:raise Paused('Invalid 1C result')
            result=json.loads(data)
            if result.get('ok') is not True:raise Paused('1C session refused task; review required')
            return result
    except (OSError,ValueError):raise Paused('1C session unavailable; no isolated browser fallback') from None
