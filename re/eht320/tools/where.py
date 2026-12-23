"""where.py: the unit (host/w1700k's configuration) and its web token: the file W1700K_TOKEN_FILE, or asked from the unit over ssh."""
import functools, os, re, subprocess, sys
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../host'))
from w1700k import config
_u = config.load().unit; HOST = os.environ.get('W1700K_HOST') or _u.host; UNIT = f'{_u.user}@{HOST}'
@functools.cache
def token():
    f = os.environ.get('W1700K_TOKEN_FILE')
    if f:
        with open(f) as h: return h.read().strip()
    r = subprocess.run(['ssh', '-o', 'BatchMode=yes', UNIT, 'w1700k-web --token'], capture_output=True, text=True); m = re.search(r'(?<![\w-])[\w-]{20,}(?![\w-])', r.stdout)
    if not m: raise RuntimeError('no web token from the unit: '+r.stderr[-200:])
    return m.group()
