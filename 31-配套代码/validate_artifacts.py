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

names=['31-PD分离','31-选择性PD决策','31-llm-d请求执行路径']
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
from pd_sim import Config, MODES, CASES, workload, workload_hash, summarize, format_summary
code=root/'31-配套代码'
data=json.loads((code/'results.json').read_text())
assert data['cases']==CASES and data['modes']==list(MODES)
assert data['seeds']==list(range(1,11)) and len(data['runs'])==60
assert data['source_sha256']==hashlib.sha256((code/'pd_sim.py').read_bytes()).hexdigest()
assert data['summary']==summarize(data['runs'])
assert (code/'example-output.txt').read_text()==format_summary(data)
cfg=Config(**data['config']);cfg.validate()
assert cfg.duration==300 and cfg.output_tokens==200
unique_requests=0
for seed in data['seeds']:
    requests=workload(cfg,seed)
    unique_requests+=len(requests)
    selected=[r for r in data['runs'] if r['seed']==seed]
    assert {(r['case'],r['mode']) for r in selected}=={(c,m) for c in CASES for m in MODES}
    assert {r['workload_sha256'] for r in selected}=={workload_hash(requests)}
    assert {r['arrivals'] for r in selected}=={len(requests)}
    assert all(0<=r.arrival<cfg.duration for r in requests)
    for r in selected:
        n=len(requests)
        assert r['completed']==n==sum(r['cutoff'].values())
        assert r['output_tokens']==n*cfg.output_tokens
        assert r['itl_count']==n*(cfg.output_tokens-1)
        assert r['prefill_tokens']==sum(q.input_tokens for q in requests)
        assert r['long']['requests']==sum(q.input_tokens>cfg.pd_threshold for q in requests)
        assert r['short']['requests']+r['long']['requests']==n
        remote=[q for q in requests if r['mode']=='pd' or (r['mode']=='selective' and q.input_tokens>cfg.pd_threshold)]
        assert r['transfer_count']==len(remote)
        assert r['remote_fraction']==len(remote)/n
        assert math.isclose(r['transfer_busy_seconds'],sum(q.input_tokens for q in remote)*CASES[r['case']],rel_tol=1e-9)
        assert r['transfer_wait_seconds']>=0
        for metric in ('ttft_p50','ttft_p99','itl_p50','itl_p99','completion_p99'):
            assert math.isfinite(r[metric]) and r[metric]>0
        assert r['ttft_p99']>=r['ttft_p50'] and r['itl_p99']>=r['itl_p50']
        assert r['final_completion']>requests[-1].arrival
        if r['mode']!='colocated':
            assert r['per_worker'][0]['mixed_iterations']==0
        if r['mode']=='pd':
            assert r['per_worker'][1]['mixed_iterations']==0
    mixed=[{k:v for k,v in r.items() if k!='case'} for r in selected if r['mode']=='colocated']
    assert mixed[0]==mixed[1]
assert unique_requests==10463
assert sum(r['arrivals'] for r in data['runs'])==62778
assert sum(r['output_tokens'] for r in data['runs'])==12555600
assert sum(r['itl_count'] for r in data['runs'])==12492822

article=(root/'31-分布-llm-d与PD分离.md').read_text()
refs=re.findall(r'!\[[^\]]*\]\(([^)]+)\)',article)
assert refs==['配图/'+name+'.png' for name in names]
assert all((root/r).is_file() for r in refs)
assert article.index('### 一次模拟')<article.index('配图/31-PD分离.png')<article.index('## 什么时候值得分离')
assert re.findall(r'\*图 31-(\d)：',article)==['1','2','3']
assert not re.search(r'https?://',article)
rows={(r['case'],r['mode']):r for r in data['summary']}
for mode in MODES:
    b=rows['baseline',mode];s=rows['slow_link',mode]
    line=f"| {data['labels'][mode]} | {1000*b['itl_p50']['median']:.2f} | {1000*b['itl_p99']['median']:.2f} | {b['ttft_p50']['median']:.3f} | {b['ttft_p99']['median']:.3f} |"
    assert line in article
    assert f"| {data['labels'][mode]} | {b['ttft_p99']['median']:.3f} | {s['ttft_p99']['median']:.3f} |" in article
assert f'{2*32*10000*8*128*2/1e9:.2f} GB' in article
for p in [root/'31-分布-llm-d与PD分离.md',code/'README.md']:
    lines=p.read_text().splitlines();width=None
    for line in lines:
        if line.startswith('|'):
            n=len(line.split('|'))
            if width is not None:assert n==width,(p.name,line)
            width=n
        else:width=None
    assert sum(line.startswith('```') for line in lines)%2==0
chart=json.loads((preview/'31-PD分离-geometry.json').read_text())
assert chart['series']==data['summary']
for p in code.glob('*.py'):ast.parse(p.read_text())
if errors:
    print(json.dumps(errors,ensure_ascii=False,indent=2));raise SystemExit(1)
print('PASS: 60 runs; common inputs, conservation, summary, article, figures, geometry, PNG/SVG and syntax')
