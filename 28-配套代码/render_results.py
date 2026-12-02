"""Render the chapter's 130% load comparison from results.json using Matplotlib."""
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
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'28-配套代码/preview'
OUT.mkdir(parents=True,exist_ok=True)
font=os.environ.get('DIAGRAM_FONT_FILE','/System/Library/Fonts/Hiragino Sans GB.ttc')
font_manager.fontManager.addfont(font)
family=font_manager.FontProperties(fname=font).get_name()
plt.rcParams.update({'font.family':family,'font.size':9.5,'svg.fonttype':'none','axes.unicode_minus':False,
    'text.color':'#203348','axes.labelcolor':'#526477','xtick.color':'#526477','ytick.color':'#203348','axes.edgecolor':'#CBD5DF'})
data=json.loads((ROOT/'28-配套代码/results.json').read_text())
rows={s['policy']:s for s in data['summary'] if s['load']==1.3}
colors=['#9A5656','#2E638C','#287F78']
fig=plt.figure(figsize=(1772/300,2700/300),dpi=300,facecolor='white')
fig.text(.05,.966,'容量压力下：三种策略的收益与代价',fontsize=13,weight='bold')
fig.text(.05,.933,'同为 130% 负载｜3600 秒到达窗口｜10 个种子',color='#526477')
fig.text(.05,.888,'01  交互 TTFT P99（秒，对数轴）',fontsize=11.5,weight='bold')
fig.text(.05,.859,'点为逐次指标中位数，线为最小—最大值。',color='#526477')


def style(ax,labels):
    ax.set_yticks(range(len(labels)),labels)
    ax.set_ylim(len(labels)-.45,-.55)
    ax.tick_params(axis='y',length=0,pad=8)
    ax.tick_params(axis='x',length=3)
    ax.xaxis.grid(True,color='#E4E9EE',lw=.6,zorder=0)
    for side in ('top','right','left'): ax.spines[side].set_visible(False)


def point(ax,i,stat,color,fmt):
    m=stat['median']; lo=stat['min']; hi=stat['max']
    ax.errorbar(m,i,xerr=[[m-lo],[hi-m]],fmt='o',color=color,capsize=3,ms=5,lw=1.4,zorder=3)
    ax.text(1.04,i,fmt.format(m),transform=ax.get_yaxis_transform(),va='center',fontsize=9.5)

ax=fig.add_axes([.16,.691,.65,.143])
style(ax,list('ABC'));ax.set_xscale('log');ax.set_xlim(.5,2000)
ax.set_xticks([1,10,100,1000],['1','10','100','1000'])
ax.minorticks_off()
for i,p in enumerate('ABC'): point(ax,i,rows[p]['interactive_p99'],colors[i],'{:.2f}')

fig.text(.05,.625,'02  云端溢出与延期占比（%）',fontsize=11.5,weight='bold')
fig.text(.05,.596,'分母为全部到达请求；延期任务尚未执行。',color='#526477')
ax=fig.add_axes([.19,.381,.62,.19]);style(ax,['A 云端','A 延期','B 云端','B 延期','C 云端','C 延期'])
ax.set_xlim(-.7,27);ax.set_xticks([0,5,10,15,20,25])
for i,p in enumerate('ABC'):
    for j,key in enumerate(['cloud_fraction','deferred_fraction']):
        stat={k:v*100 for k,v in rows[p][key].items()}
        point(ax,i*2+j,stat,colors[i],'{:.1f}')

fig.text(.05,.319,'03  已完成批处理的完成 P99（秒）',fontsize=11.5,weight='bold')
fig.text(.05,.290,'从到达计时；延期任务不进入本面板的分位数。',color='#526477')
ax=fig.add_axes([.16,.122,.65,.14]);style(ax,list('ABC'));ax.set_xlim(0,1200)
ax.set_xticks([0,300,600,900,1200])
for i,p in enumerate('ABC'):point(ax,i,rows[p]['batch_completion_p99'],colors[i],'{:.1f}')
rates='；'.join(f"{p} {rows[p]['batch_deadline_met_fraction']['median']:.1%}" for p in 'ABC')
fig.text(.05,.070,'确认 300 秒内完成 / 全部批处理：'+rates,color='#526477',fontsize=9.5)
fig.text(.05,.035,'A 全部接纳；B 准入与溢出；C 再加优先级。',color='#526477')
fig.canvas.draw(); renderer=fig.canvas.get_renderer();w,h=fig.canvas.get_width_height()
texts=[]
for t in fig.findobj(matplotlib.text.Text):
    if not t.get_visible() or not t.get_text():continue
    box=t.get_window_extent(renderer)
    texts.append(dict(s=t.get_text(),x=box.x0,y=h-box.y1,w=box.width,h=box.height,size=t.get_fontsize()))
name='28-容量压力下的三种策略'
svg=ROOT/'配图/源文件'/f'{name}.svg'
fig.savefig(svg,format='svg',metadata={'Title':'容量压力下的三种策略','Description':'130% offered load. Median and range across 10 seeds. Logarithmic TTFT axis. Deferred jobs are unresolved, excluded from completion latency quantiles. Not GPU benchmarks.'})
tree=ET.parse(svg);tree.getroot().set('width','150mm');tree.getroot().set('height',f'{150*h/w}mm');tree.write(svg,encoding='utf-8',xml_declaration=True)
fig.savefig(ROOT/'配图'/f'{name}.png',dpi=300)
with Image.open(ROOT/'配图'/f'{name}.png') as im:
    im.resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-color.png')
    im.convert('L').resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-gray.png')
(OUT/f'{name}-geometry.json').write_text(json.dumps(dict(w=w,h=h,font_unit='pt',texts=texts,nodes=[],paths=[],series=rows),ensure_ascii=False,indent=2))
plt.close(fig)
print(name,w,h,'minimum font 9.5 pt')
