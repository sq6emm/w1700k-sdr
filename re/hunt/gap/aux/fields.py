import re,sys
t=open(sys.argv[1],errors='replace').read()
regs=re.findall(r'#define (\w+_ADDR)\s+\((\w+)\s*\+\s*0x([0-9A-Fa-f]+)\)',t)
seen={}
for n,b,o in regs:
    seen[n[:-5]]=int(o,16)
# fields: NAME_MASK 0x..., with _ADDR alias
al=dict(re.findall(r'#define (\w+)_ADDR\s+(\w+)_ADDR\b',t))
f={}
for n,m in re.findall(r'#define (\w+)_MASK\s+0x([0-9A-Fa-f]+)',t):
    r=al.get(n)
    if r is None: continue
    f.setdefault(r,[]).append((n,int(m,16)))
for r,o in sorted(seen.items(),key=lambda x:x[1]):
    fs=f.get(r,[])
    print(f'{o:04x} {r.split("_TOP_",1)[-1]}: '+' '.join(f'{n[len(r)+1:]}[{m.bit_length()-1}:{(m&-m).bit_length()-1}]' for n,m in sorted(fs,key=lambda x:x[1])))
