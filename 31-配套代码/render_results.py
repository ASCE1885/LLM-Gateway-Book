"""Draw chapter 31's mechanism sketch and statistical panels from results.json."""
import json
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager, patches
from PIL import Image

ROOT=Path(__file__).resolve().parent.parent
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'31-配套代码/preview'
OUT.mkdir(parents=True,exist_ok=True)
font=os.environ.get('DIAGRAM_FONT_FILE','/System/Library/Fonts/Hiragino Sans GB.ttc')
font_manager.fontManager.addfont(font)
family=font_manager.FontProperties(fname=font).get_name()
plt.rcParams.update({'font.family':family,'font.size':9.5,'svg.fonttype':'none','axes.unicode_minus':False,
 'text.color':'#203348','axes.labelcolor':'#526477','xtick.color':'#526477','ytick.color':'#203348','axes.edgecolor':'#CBD5DF'})
data=json.loads((ROOT/'31-配套代码/results.json').read_text())
rows={(r['case'],r['mode']):r for r in data['summary']}
labels=[data['labels'][m] for m in data['modes']]
fig=plt.figure(figsize=(1772/300,2540/300),dpi=300,facecolor='white')
fig.text(.045,.965,'PD 分离：减少干扰，也引入交接代价',fontsize=13,weight='bold')
fig.text(.045,.932,'2 个模拟 worker｜30% 长输入｜每请求输出 200 Token',color='#526477')
fig.text(.045,.884,'01  解码端的迭代示意',fontsize=11.5,weight='bold')
fig.text(.045,.858,'仅解释机制；方块宽度不代表实测时间。',color='#526477')
ax=fig.add_axes([.24,.691,.71,.14]);ax.set_xlim(0,12);ax.set_ylim(2.55,-.55);ax.axis('off')
patterns=[[(.5,False),(.5,False),(2.4,True),(.5,False),(.5,False),(2.4,True),(.5,False)],
          [(.5,False)]*15,
          [(.5,False),(.5,False),(1.1,True),(.5,False),(.5,False),(1.1,True),(.5,False),(.5,False),(.5,False)]]
for i,pattern in enumerate(patterns):
    ax.text(-.045,i,labels[i],transform=ax.get_yaxis_transform(),ha='right',va='center')
    x=0
    for width,pf in pattern:
        ax.add_patch(patches.Rectangle((x,i-.22),width,.44,facecolor='#EADCC8' if pf else '#287F78',
                     edgecolor='#996B2E' if pf else '#287F78',hatch='///' if pf else None,lw=.6))
        x+=width+.13
fig.patches.extend([patches.Rectangle((.24,.662),.025,.012,transform=fig.transFigure,facecolor='#287F78'),
                    patches.Rectangle((.51,.662),.025,.012,transform=fig.transFigure,facecolor='#EADCC8',edgecolor='#996B2E',hatch='///',lw=.6)])
fig.text(.278,.661,'纯解码迭代',color='#526477')
fig.text(.548,.661,'含预填充的迭代',color='#526477')
fig.text(.045,.618,'02  基准传输下的 P99',fontsize=11.5,weight='bold')
fig.text(.32,.584,'ITL / 毫秒',ha='center',color='#526477')
fig.text(.78,.584,'TTFT / 秒',ha='center',color='#526477')

def style(ax,show_labels=True):
    ax.set_yticks(range(3),labels if show_labels else ['']*3)
    ax.set_ylim(2.6,-.6);ax.tick_params(axis='y',length=0,pad=8);ax.tick_params(axis='x',length=3)
    ax.xaxis.grid(True,color='#E4E9EE',lw=.6,zorder=0)
    for side in ('top','right','left'):ax.spines[side].set_visible(False)

def draw(ax,y,stat,color,marker='o',scale=1,filled=True):
    m,lo,hi=[stat[k]*scale for k in ['median','min','max']]
    ax.errorbar(m,y,xerr=[[m-lo],[hi-m]],fmt=marker,color=color,mfc=color if filled else 'white',
                capsize=3,ms=5,lw=1.3,zorder=3)

colors=['#705C97','#287F78','#2E638C']
left=fig.add_axes([.19,.424,.27,.14]);style(left);left.set_xlim(0,105);left.set_xticks([0,50,100])
right=fig.add_axes([.66,.424,.24,.14]);style(right,False);right.set_xlim(0,3);right.set_xticks([0,1,2,3])
for i,m in enumerate(data['modes']):
    r=rows['baseline',m]
    draw(left,i,r['itl_p99'],colors[i],scale=1000)
    left.text((.515-.19)/.27,i,f"{r['itl_p99']['median']*1000:.2f}",transform=left.get_yaxis_transform(),ha='center',va='center')
    draw(right,i,r['ttft_p99'],colors[i])
    right.text((.95-.66)/.24,i,f"{r['ttft_p99']['median']:.2f}",transform=right.get_yaxis_transform(),ha='center',va='center')
fig.text(.045,.354,'03  传输变慢后的 TTFT P99（秒）',fontsize=11.5,weight='bold')
fig.text(.045,.321,'● 基准传输    □ 传输耗时系数 ×10',color='#526477')
fig.text(.85,.29,'基准',ha='center',color='#526477')
fig.text(.95,.29,'×10',ha='center',color='#526477')
ax=fig.add_axes([.19,.13,.55,.15]);style(ax);ax.set_xlim(0,3);ax.set_xticks([0,1,2,3])
for i,m in enumerate(data['modes']):
    for j,case in enumerate(['baseline','slow_link']):
        stat=rows[case,m]['ttft_p99']
        draw(ax,i+(-.16 if j==0 else .16),stat,'#2E638C' if j==0 else '#9A5656',marker='o' if j==0 else 's',filled=j==0)
        x=.85 if j==0 else .95
        ax.text((x-.19)/.55,i,f"{stat['median']:.2f}",transform=ax.get_yaxis_transform(),ha='center',va='center')
fig.text(.045,.069,'点为 10 次指标的中位数，线为最小—最大值。',color='#526477')
fig.text(.045,.040,'范围不是置信区间；结果属于教学模型，非 GPU 实测。',color='#526477')
fig.canvas.draw();renderer=fig.canvas.get_renderer();w,h=fig.canvas.get_width_height()
texts=[]
for t in fig.findobj(matplotlib.text.Text):
    if not t.get_visible() or not t.get_text():continue
    box=t.get_window_extent(renderer)
    texts.append(dict(s=t.get_text(),x=box.x0,y=h-box.y1,w=box.width,h=box.height,size=t.get_fontsize()))
name='31-PD分离';svg=ROOT/'配图/源文件'/f'{name}.svg'
fig.savefig(svg,format='svg',metadata={'Title':'PD分离的干扰与交接代价','Description':'Top: qualitative iteration sketch, not a measured timeline. Bottom: offline common-workload simulation, 10 seeds per configuration; median and min-max of run metrics. TTFT ends at first output; ITL only between adjacent outputs. Not GPU measurements.'})
tree=ET.parse(svg);tree.getroot().set('width','150mm');tree.getroot().set('height',f'{150*h/w}mm');tree.write(svg,encoding='utf-8',xml_declaration=True)
fig.savefig(ROOT/'配图'/f'{name}.png',dpi=300)
with Image.open(ROOT/'配图'/f'{name}.png') as im:
    im.resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-color.png')
    im.convert('L').resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-gray.png')
(OUT/f'{name}-geometry.json').write_text(json.dumps(dict(w=w,h=h,font_unit='pt',texts=texts,nodes=[],paths=[],series=data['summary']),ensure_ascii=False,indent=2))
plt.close(fig)
print(name,w,h,'minimum font 9.5 pt')
