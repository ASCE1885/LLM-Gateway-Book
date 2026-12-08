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

names=['32-Token增长与缓存成本','32-Agent流量','32-任务级治理闭环']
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
from decimal import Decimal as D
from agent_tokens import format_output, loop_demo
code=root/'32-配套代码'
data=json.loads((code/'results.json').read_text())
assert data['source_sha256']==hashlib.sha256((code/'agent_tokens.py').read_bytes()).hexdigest()
assert len(data['curve'])==60
assert data['examples']==[data['curve'][n-1] for n in (10,30,60)]
assert data['guard_demos']==[loop_demo(True),loop_demo(False)]
assert (code/'example-output.txt').read_text()==format_output(data)
for n,r in enumerate(data['curve'],1):
    assert r['steps']==n
    total=5000*n+1100*n*(n-1)//2
    cached=5000*(n-1)+1100*(n-1)*(n-2)//2
    assert r['input_tokens']==total
    assert r['last_prompt_tokens']==5000+1100*(n-1)
    assert r['output_tokens']==300*n and r['cached_tokens']==cached
    assert r['cache_fraction']==cached/total
    base=(D(total)+D(300*n)*4)/1000000
    ideal=(D(total-cached)+D(cached)*D('.1')+D(300*n)*4)/1000000
    assert D(r['no_cache_usd'])==base and D(r['ideal_cache_usd'])==ideal
    assert r['saving_fraction']==float(1-ideal/base)
for r in data['guard_demos']:
    history,spent,models,executed=0,D(0),0,0
    for n,event in enumerate(r['events'],1):
        assert event['step']==n and event['input_tokens']==5000+history
        charge=D(event['model_usd'])
        if charge:
            assert charge==(D(event['input_tokens'])+1200)/1000000
            models+=1;history+=300;spent+=charge
        if event['tool_executed']:
            executed+=1;history+=800
    assert (models,executed,history)==(r['model_calls'],r['tool_calls'],r['history_tokens'])
    assert spent==D(r['ledger']['spent_usd'])<=D('.5')
    assert D(r['ledger']['reserved_usd'])==0 and r['ledger']['pending_calls']==0
    assert r['ledger']['stopped']==r['reason']
assert [r['stop_step'] for r in data['guard_demos']]==[12,26]
assert [r['stop_stage'] for r in data['guard_demos']]==['before_tool','before_model']
article=(root/'32-转变-从管模型到管智能体.md').read_text()
refs=re.findall(r'!\[[^\]]*\]\(([^)]+)\)',article)
assert refs==['配图/'+name+'.png' for name in names]
assert all((root/r).is_file() for r in refs)
assert article.index('## 六个维度的变化')<article.index('配图/32-Agent流量.png')<article.index('### 一、治理的单位')
assert re.findall(r'\*图 32-(\d)：',article)==['1','2','3']
assert not re.search(r'https?://',article)
for r in data['examples']:
    assert f"| {r['steps']} | {r['input_tokens']} | {r['last_prompt_tokens']} | {r['output_tokens']} | {D(r['no_cache_usd']):.4f} | {D(r['ideal_cache_usd']):.4f} |" in article
for r in data['guard_demos']:
    assert f"| {r['model_calls']} | {r['tool_calls']} | {D(r['ledger']['spent_usd']):.4f} |" in article
    stage='工具执行前' if r['stop_stage']=='before_tool' else '模型调用前'
    assert f"第 {r['stop_step']} 步，{stage}" in article
assert ' / '.join(f"{r['cache_fraction']:.1%}" for r in data['examples']) in article
assert ' / '.join(f"{r['saving_fraction']:.1%}" for r in data['examples']) in article
for p in [root/'32-转变-从管模型到管智能体.md',code/'README.md']:
    lines=p.read_text().splitlines();width=None
    for line in lines:
        if line.startswith('|'):
            n=len(line.split('|'))
            if width is not None:assert n==width,(p.name,line)
            width=n
        else:width=None
    assert sum(line.startswith('```') for line in lines)%2==0
chart=json.loads((preview/'32-Token增长与缓存成本-geometry.json').read_text())
assert chart['series']==data['curve']
for name in names:
    el=ET.parse(root/'配图/源文件'/f'{name}.svg')
    assert len(el.findall('.//{http://www.w3.org/2000/svg}text'))>0
for p in code.glob('*.py'):ast.parse(p.read_text())
if errors:
    print(json.dumps(errors,ensure_ascii=False,indent=2));raise SystemExit(1)
print('PASS: 60 curve points; two policy traces; token/cost conservation; article/output/figure agreement; publication geometry and files')
