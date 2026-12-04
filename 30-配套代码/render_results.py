"""Render chapter 30 results without manually transcribing chart data."""
import json
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from PIL import Image

ROOT=Path(__file__).resolve().parent.parent
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'30-配套代码/preview'
OUT.mkdir(parents=True,exist_ok=True)
font=os.environ.get('DIAGRAM_FONT_FILE','/System/Library/Fonts/Hiragino Sans GB.ttc')
font_manager.fontManager.addfont(font)
family=font_manager.FontProperties(fname=font).get_name()
plt.rcParams.update({'font.family':family,'font.size':9.5,'svg.fonttype':'none','axes.unicode_minus':False,
    'text.color':'#203348','axes.labelcolor':'#526477','xtick.color':'#526477','ytick.color':'#203348','axes.edgecolor':'#CBD5DF'})
data=json.loads((ROOT/'30-配套代码/results.json').read_text())
colors=['#8B5C5C','#2E638C','#705C97','#996B2E','#287F78']
markers=['o','s','D','^','o']
fig=plt.figure(figsize=(1772/300,2600/300),dpi=300,facecolor='white')
fig.text(.045,.965,'缓存命中率与尾延迟，需要一起看',fontsize=13,weight='bold')
fig.text(.045,.931,'8 个副本｜相同到达流｜每种分布 10 个种子',color='#526477')
fig.text(.045,.905,'延迟：到达至预填充完成；不包含解码与网络。',color='#526477')
for panel,(z,title) in enumerate([(0,'均匀分布'),(1,'Zipf 1.0：最热客户占 17.9%'),(1.5,'Zipf 1.5：最热客户占 40.8%')]):
    y=.86-panel*.26
    fig.text(.045,y,f'0{panel+1}  {title}',fontsize=11,weight='bold')
    fig.text(.70,y-.03,'P99 / 秒',ha='center',color='#526477')
    fig.text(.88,y-.03,'命中率',ha='center',color='#526477')
    ax=fig.add_axes([.19,y-.205,.42,.155])
    ax.set_yticks(range(5),[data['labels'][p] for p in data['policies']])
    ax.set_ylim(4.6,-.6);ax.set_xscale('log');ax.set_xlim(.5,300)
    ax.set_xticks([.5,1,10,100],['0.5','1','10','100']);ax.minorticks_off()
    ax.tick_params(axis='y',length=0,pad=8);ax.tick_params(axis='x',length=3)
    ax.xaxis.grid(True,color='#E4E9EE',lw=.6,zorder=0)
    for side in ('top','right','left'):ax.spines[side].set_visible(False)
    rows={r['policy']:r for r in data['summary'] if r['zipf']==z}
    for i,p in enumerate(data['policies']):
        stat=rows[p]['ttft_p99'];m=stat['median']
        ax.errorbar(m,i,xerr=[[m-stat['min']],[stat['max']-m]],fmt=markers[i],color=colors[i],capsize=3,ms=5,lw=1.4,zorder=3)
        # Axes y transform keeps numeric columns exactly aligned with the policy row.
        for x,text in [((.70-.19)/.42,f'{m:.2f}'),((.88-.19)/.42,f"{rows[p]['token_hit_fraction']['median']:.1%}")]:
            ax.text(x,i,text,transform=ax.get_yaxis_transform(),va='center',ha='center')
fig.text(.045,.084,'P99 为对数轴：点是中位数，线是最小—最大值。',color='#526477')
fig.text(.045,.056,'均为逐次指标统计；范围不是置信区间。',color='#526477')
fig.text(.045,.028,'命中率 = 复用前缀 Token / 全部输入 Token；上限 83.3%。',color='#526477')
fig.canvas.draw();renderer=fig.canvas.get_renderer();w,h=fig.canvas.get_width_height()
texts=[]
for t in fig.findobj(matplotlib.text.Text):
    if not t.get_visible() or not t.get_text():continue
    box=t.get_window_extent(renderer)
    texts.append(dict(s=t.get_text(),x=box.x0,y=h-box.y1,w=box.width,h=box.height,size=t.get_fontsize()))
name='30-前缀感知路由'
svg=ROOT/'配图/源文件'/f'{name}.svg'
fig.savefig(svg,format='svg',metadata={'Title':'缓存命中率与尾延迟','Description':'Offline serial prefill simulation. Common workloads, 10 seeds. P99 latency uses a logarithmic axis, median and min-max across runs. Token hit fraction denominator is all prompt tokens. No GPU benchmark.'})
tree=ET.parse(svg);tree.getroot().set('width','150mm');tree.getroot().set('height',f'{150*h/w}mm');tree.write(svg,encoding='utf-8',xml_declaration=True)
fig.savefig(ROOT/'配图'/f'{name}.png',dpi=300)
with Image.open(ROOT/'配图'/f'{name}.png') as im:
    im.resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-color.png')
    im.convert('L').resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-gray.png')
(OUT/f'{name}-geometry.json').write_text(json.dumps(dict(w=w,h=h,font_unit='pt',texts=texts,nodes=[],paths=[],series=data['summary']),ensure_ascii=False,indent=2))
plt.close(fig)
print(name,w,h,'minimum font 9.5 pt')
