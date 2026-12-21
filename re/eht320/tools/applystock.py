"""Write the stock firmware's (test-mode idle, stable) values over ours, for chosen groups. May set TX state;
dummy loads. applystock.py GROUP[,GROUP...]   groups: mac tpc chain bn rx all; env SAVE=file (our old values)"""
import sys, json, os
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
S = '/tmp/claude-1000/s/893765047286/scratchpad/'
si = json.load(open(S + 'stock5760_wide_idle.json')); st = json.load(open(S + 'stock5760_wide_tx.json')); st2 = json.load(open(S + 'stock5760_wide_tx2.json'))
o = json.load(open(S + os.environ.get('OURS', 'our_wide_rx.json')))
if os.environ.get('SRC'):
    _d = json.load(open(S + os.environ['SRC'])); si = dict(_d['tx']); st = dict(_d['tx']); st2 = dict(_d['tx']); st2.update(_d['tx2'])
    o.update(json.load(open(S + 'our_w2_rx.json')))
else:
  si.update(json.load(open(S + 'stock5760_w2_idle.json'))); st.update(json.load(open(S + 'stock5760_w2_tx.json')))
  st2.update(json.load(open(S + 'stock5760_w2_tx.json'))); o.update(json.load(open(S + 'our_w2_rx.json')))
G = {'mac': ('830e0', '830e1', '830e2', '830e3', '830e4'), 'tpc': ('8328e', '8328f'),
     'chain': tuple(f'832{x}{y}' for x in '0123' for y in 'cd'), 'bn': ('83280', '83281', '83282', '83288', '832a0', '832ad'),
     'rx': ('83285', '83286', '830e5'),
     'rfi': tuple(f'832{x}7' for x in '0123'), 'chlo': tuple(f'832{x}{y}' for x in '0123' for y in '012ef'), 'tbl': tuple(f'832{x}{y}' for x in '0123' for y in '9ab')}
want = sys.argv[1].split(',')
pages = tuple(p for g in (G if 'all' in want else want) for p in G[g])
def skip(k):
    a = int(k, 16)
    return (0x830e4400 <= a < 0x830e4500) or (0x832862a0 <= a < 0x832862e0) or k[:5] in ('8328a', '8328c')
todo = [(int(k, 16), si[k]) for k in sorted(si) if k[:5] in pages and si[k] == st[k] == st2[k] and o.get(k) != si[k] and not skip(k)]
if os.environ.get('ONLY'):
    rr = [tuple(int(x, 16) for x in r.split('-')) for r in os.environ['ONLY'].split(',')]
    todo = [t for t in todo if any(lo <= t[0] < hi for lo, hi in rr)]
print(len(todo), 'words to write in', pages)
refused = []
with Wm(Unit(c.load().unit)) as w:
    w.unlock_tx()
    if os.environ.get('SAVE'):
        json.dump({f'{a:08x}': v for a, v in zip([a for a, _ in todo], [x for i in range(0, len(todo), 64) for x in w.run([rf.r32(a) for a, _ in todo[i:i+64]])])}, open(os.environ['SAVE'], 'w'))
    for i in range(0, len(todo), 32):
        part = todo[i:i + 32]
        try:
            w.run([rf.w32(a, v) for a, v in part])
        except Exception:
            for a, v in part:
                try: w.run([rf.w32(a, v)])
                except Exception as e: refused.append(a)
    back = [x for i in range(0, len(todo), 64) for x in w.run([rf.r32(a) for a, _ in todo[i:i + 64]])]
bad = [(a, v, b) for (a, v), b in zip(todo, back) if v != b and a not in refused]
print('refused', len(refused), [hex(a) for a in refused[:20]])
print('did not stick', len(bad), ' '.join(f'{a:08x}:{v:08x}->{b:08x}' for a, v, b in bad[:30]))
