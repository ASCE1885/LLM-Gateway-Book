"""Check rendered geometry, publication assets and data/prose agreement; requires Pillow."""
from pathlib import Path
import ast, hashlib, json, math, re, statistics
import xml.etree.ElementTree as ET
from PIL import Image
import sys
root=Path(__file__).resolve().parent.parent
preview=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent/'preview'
errors=[]
def overlap(a,b,gap=0):
    return min(a['x']+a['w'],b['x']+b['w'])-max(a['x'],b['x'])>gap and min(a['y']+a['h'],b['y']+b['h'])-max(a['y'],b['y'])>gap

def cuts(p,q,box):
    x0,y0,x1,y1=box['x']+1,box['y']+1,box['x']+box['w']-1,box['y']+box['h']-1
    if p[0]==q[0]: return x0<p[0]<x1 and max(min(p[1],q[1]),y0)<min(max(p[1],q[1]),y1)
    return y0<p[1]<y1 and max(min(p[0],q[0]),x0)<min(max(p[0],q[0]),x1)

names=['30-前缀感知路由','30-缓存事件与路由索引','30-LoRA服务资格与加载']
for name in names:
    g=json.loads((preview/f'{name}-geometry.json').read_text())
    for i,t in enumerate(g['texts']):
        if t['x']<0 or t['y']<0 or t['x']+t['w']>g['w'] or t['y']+t['h']>g['h']: errors.append((name,'bounds',t['s']))
        if t['size']<(9.5 if g.get('font_unit')=='pt' else 30): errors.append((name,'font',t['s']))
        for u in g['texts'][i+1:]:
            if overlap(t,u,1): errors.append((name,'text overlap',t['s'],u['s']))
        nodes=[n for n in g['nodes'] if n['x']<t['x']+t['w']/2<n['x']+n['w'] and n['y']<t['y']+t['h']/2<n['y']+n['h']]
        if nodes:
            n=min(nodes,key=lambda n:n['w']*n['h'])
            if t['x']<n['x']+12 or t['x']+t['w']>n['x']+n['w']-12 or t['y']<n['y']+12 or t['y']+t['h']>n['y']+n['h']-12: errors.append((name,'node padding',t['s']))
    segments=[]
    for path in g['paths']:
        for p,q in zip(path['pts'],path['pts'][1:]):
            assert p[0]==q[0] or p[1]==q[1]
            for t in g['texts']:
                if cuts(p,q,t): errors.append((name,'line text',t['s']))
            for n in g['nodes']:
                if cuts(p,q,n): errors.append((name,'line node',p,q))
            segments.append((p,q))
    for i,(p,q) in enumerate(segments):
        for r,s in segments[i+1:]:
            if p[0]==q[0] and r[1]==s[1]:
                if min(r[0],s[0])<p[0]<max(r[0],s[0]) and min(p[1],q[1])<r[1]<max(p[1],q[1]):errors.append((name,'line crossing'))
            if p[1]==q[1] and r[0]==s[0]:
                if min(p[0],q[0])<r[0]<max(p[0],q[0]) and min(r[1],s[1])<p[1]<max(r[1],s[1]):errors.append((name,'line crossing'))
    svg=(root/'配图/源文件'/f'{name}.svg')
    el=ET.parse(svg).getroot();assert el.attrib['width']=='150mm'
    assert 'ArchSynapse' not in svg.read_text()
    with Image.open(root/'配图'/f'{name}.png') as im:
        assert im.width==1772 and abs(im.info['dpi'][0]-300)<.1
        assert abs(im.height/im.width-g['h']/g['w'])<.002
    print(name,'geometry and file checks complete')
from prefix_routing_sim import Config, POLICIES, generate_workload, workload_hash, summarize
code=root/'30-配套代码'
data=json.loads((code/'results.json').read_text())
assert len(data['runs'])==150
assert data['source_sha256']==hashlib.sha256((code/'prefix_routing_sim.py').read_bytes()).hexdigest()
assert data['summary']==summarize(data['runs'])
cfg=Config(**data['config'])
for z in [0,1,1.5]:
    for seed in range(1,11):
        selected=[r for r in data['runs'] if r['zipf']==z and r['seed']==seed]
        assert {r['policy'] for r in selected}==set(POLICIES)
        workload=generate_workload(cfg,z,seed)
        assert {r['workload_sha256'] for r in selected}=={workload_hash(workload)}
        assert {r['arrivals'] for r in selected}=={len(workload)}
for r in data['runs']:
    assert r['completed']==r['arrivals']==sum(r['cutoff'].values())
    assert r['computed_tokens']+r['hit_tokens']==r['prompt_tokens']
    assert r['prompt_tokens']==r['arrivals']*(cfg.prefix_tokens+cfg.suffix_tokens)
    assert r['token_hit_fraction']==r['hit_tokens']/r['prompt_tokens']
    assert r['token_hit_fraction']<=cfg.prefix_tokens/(cfg.prefix_tokens+cfg.suffix_tokens)
    assert r['completed']==sum(p['completed'] for p in r['per_replica'])
    assert r['hit_tokens']==sum(p['hits'] for p in r['per_replica'])*cfg.prefix_tokens
    assert math.isclose(sum(p['busy_seconds'] for p in r['per_replica'])*cfg.prefill_tps,r['computed_tokens'],rel_tol=1e-9)
    assert r['cache_event_batches_sent']==r['cache_event_batches_received']
    assert r['prediction_true_positive']+r['prediction_false_positive']==r['predicted_positive']
    if r['policy'] in ('history','events'):
        assert r['prediction_true_positive']+r['prediction_false_negative']==sum(p['hits'] for p in r['per_replica'])
    assert all(p['final_cached_prefixes']<=cfg.cache_tokens//cfg.prefix_tokens for p in r['per_replica'])
article=(root/'30-调度-KV Cache感知路由与多LoRA适配器.md').read_text()
refs=re.findall(r'!\[[^\]]*\]\(([^)]+)\)',article)
assert refs==['配图/'+name+'.png' for name in names]
assert all((root/r).is_file() for r in refs)
assert article.index('### 一次模拟')<article.index('配图/30-前缀感知路由.png')<article.index('### 近似与精确')
assert re.findall(r'\*图 30-(\d)：',article)==['1','2','3']
assert not re.search(r'https?://',article)
for p in [root/'30-调度-KV Cache感知路由与多LoRA适配器.md',code/'README.md']:
    lines=p.read_text().splitlines();width=None
    for line in lines:
        if line.startswith('|'):
            n=len(line.split('|'))
            if width is not None: assert n==width,(p.name,line)
            width=n
        else:width=None
    assert sum(line.startswith('```') for line in lines)%2==0
names_z={0:'均匀',1:'Zipf 1.0',1.5:'Zipf 1.5'}
lines=[]
for row in data['summary']:
    line=f"| {names_z[row['zipf']]} | {data['labels'][row['policy']]} | {row['ttft_mean']['median']:.2f} | {row['ttft_p99']['median']:.2f} | {row['token_hit_fraction']['median']:.1%} |"
    assert line in article
    lines.append(f"Zipf={row['zipf']:<3} {row['policy']:<15} mean={row['ttft_mean']['median']:.3f}s P99={row['ttft_p99']['median']:.3f}s hit={row['token_hit_fraction']['median']:.1%}")
expected='\n'.join(['Finished Zipf=0.0','Finished Zipf=1.0','Finished Zipf=1.5']+lines)+'\n'
assert (code/'example-output.txt').read_text()==expected
chart=json.loads((preview/'30-前缀感知路由-geometry.json').read_text())
assert chart['series']==data['summary']
for p in code.glob('*.py'):ast.parse(p.read_text())
if errors:
    print(json.dumps(errors,ensure_ascii=False,indent=2));raise SystemExit(1)
print('PASS: 150 runs; common inputs, conservation, summary, article, figures, geometry, PNG/SVG and syntax')
