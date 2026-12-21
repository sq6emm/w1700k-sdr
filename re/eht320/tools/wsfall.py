"""wsfall.py OUT FPS CMD... : collect the unit's averaged spectrum frames over the WebSocket while CMD runs -> waterfall png"""
import sys, ssl, json, struct, asyncio, subprocess, time, numpy as np, websockets
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
TOKEN = open('/tmp/claude-1000/s/893765047286/scratchpad/token').read().strip()
out, fps, cmd = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
rows = []
async def main():
    ctx = ssl._create_unverified_context()
    async with websockets.connect('wss://192.168.12.83/ws', ssl=ctx, additional_headers={'Authorization': f'Bearer {TOKEN}'}, max_size=None) as ws:
        await ws.send(json.dumps({'op': 'spectrum', 'fft': 1024, 'fps': fps, 'id': 1}))
        await ws.send(json.dumps({'op': 'watch', 'spectrum': True, 'id': 2}))
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE)
        t0 = time.time(); done = False
        while True:
            try: m = await asyncio.wait_for(ws.recv(), 0.5)
            except asyncio.TimeoutError: m = None
            if isinstance(m, bytes) and m[0] == 1:
                _, fl, _, seq, centre, rate, bins, tr, _, db0 = struct.unpack_from('<BBHIdIHHIf', m, 0)
                mean = np.frombuffer(m, np.uint8, bins, 32).astype(float) * 0.5 + db0
                rows.append((time.time() - t0, mean))
            if proc.returncode is None:
                try: await asyncio.wait_for(proc.wait(), 0.001)
                except asyncio.TimeoutError: pass
            elif not done: done = time.time()
            if done and time.time() - done > 1: break
        print((await proc.stdout.read()).decode()[-300:])
asyncio.run(main())
W = np.array([r for _, r in rows]); ts = [t for t, _ in rows]
np.save(out + '.npy', W)
plt.figure(figsize=(7, 9)); plt.imshow(W, aspect='auto', extent=[-160, 160, ts[-1], ts[0]], cmap='viridis', vmin=np.percentile(W, 30), vmax=np.percentile(W, 99.8))
plt.xlabel('MHz from 5760 (band-1 RX, unit spectrum mean)'); plt.ylabel('s'); plt.title(out); plt.tight_layout(); plt.savefig(out + '.png', dpi=80)
print(len(rows), 'rows')
