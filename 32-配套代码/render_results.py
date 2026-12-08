"""Plot deterministic chapter 32 calculations; no performance or quality benchmark."""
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
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'32-配套代码/preview'
OUT.mkdir(parents=True,exist_ok=True)
font=os.environ.get('DIAGRAM_FONT_FILE','/System/Library/Fonts/Hiragino Sans GB.ttc')
font_manager.fontManager.addfont(font)
family=font_manager.FontProperties(fname=font).get_name()
plt.rcParams.update({'font.family':family,'font.size':9.5,'svg.fonttype':'none','axes.unicode_minus':False,
 'text.color':'#203348','axes.labelcolor':'#526477','xtick.color':'#526477','ytick.color':'#526477','axes.edgecolor':'#CBD5DF'})
data=json.loads((ROOT/'32-配套代码/results.json').read_text())
rows=data['curve'];x=[r['steps'] for r in rows]
fig=plt.figure(figsize=(1772/300,2400/300),dpi=300,facecolor='white')
fig.text(.045,.965,'完整历史：累计输入与缓存费用',fontsize=13,weight='bold')
fig.text(.045,.932,'固定前缀 5000 Token；每步追加 1100 Token 历史。',color='#526477')
fig.text(.045,.885,'01  累计输入与单步上下文是两个量',fontsize=11.5,weight='bold')
fig.text(.30,.842,'累计输入 / 万 Token',ha='center',color='#526477')
fig.text(.78,.842,'本步输入 / 万 Token',ha='center',color='#526477')

def style(ax):
    ax.set_xlim(0,63);ax.set_xticks([0,30,60]);ax.set_xlabel('模型调用步数',labelpad=7)
    ax.grid(axis='y',color='#E4E9EE',lw=.6)
    ax.tick_params(length=3,pad=4)
    for side in ('top','right'):ax.spines[side].set_visible(False)

left=fig.add_axes([.13,.602,.32,.21]);style(left)
left.set_ylim(0,250);left.set_yticks([0,100,200])
left.plot(x,[r['input_tokens']/10000 for r in rows],color='#2E638C',lw=1.7)
right=fig.add_axes([.61,.602,.32,.21]);style(right)
right.set_ylim(0,8);right.set_yticks([0,4,8])
right.plot(x,[r['last_prompt_tokens']/10000 for r in rows],color='#705C97',lw=1.7,ls='--')
for ax,key,color,marker in [(left,'input_tokens','#2E638C','o'),(right,'last_prompt_tokens','#705C97','s')]:
    for n in (10,30,60):
        r=rows[n-1];ax.plot(n,r[key]/10000,marker=marker,color=color,mfc='white' if marker=='s' else color,ms=4)
fig.text(.29,.518,'60 步累计：224.7 万',ha='center',color='#2E638C')
fig.text(.77,.518,'第 60 步：6.99 万',ha='center',color='#705C97')
fig.text(.045,.457,'02  同样的逻辑输入，不同的计费假设',fontsize=11.5,weight='bold')
fig.text(.13,.419,'● 无缓存',color='#2E638C')
fig.text(.40,.419,'□ 理想前缀缓存',color='#287F78')
fig.text(.13,.383,'累计模型费用 / 美元',color='#526477')
ax=fig.add_axes([.13,.194,.68,.17]);style(ax)
ax.set_ylim(0,2.6);ax.set_yticks([0,1,2])
for key,color,marker,linestyle in [('no_cache_usd','#2E638C','o','-'),('ideal_cache_usd','#287F78','s','--')]:
    ax.plot(x,[float(r[key]) for r in rows],color=color,ls=linestyle,lw=1.7)
    for n in (10,30,60):
        ax.plot(n,float(rows[n-1][key]),marker=marker,color=color,mfc='white' if marker=='s' else color,ms=4)
    ax.text(1.08,float(rows[-1][key]),f"{float(rows[-1][key]):.4f}",transform=ax.get_yaxis_transform(),va='center',color=color)
fig.text(.045,.112,'每百万 Token：输入 $1，缓存输入 $0.1，输出 $4。',color='#526477')
fig.text(.045,.079,'理想命中；无写入溢价、过期或淘汰，未计工具费用。',color='#526477')
fig.text(.045,.046,'教学算例；缓存不缩短上下文，也不减少输出 Token。',color='#526477')
fig.canvas.draw();renderer=fig.canvas.get_renderer();w,h=fig.canvas.get_width_height()
texts=[]
for t in fig.findobj(matplotlib.text.Text):
    if not t.get_visible() or not t.get_text():continue
    box=t.get_window_extent(renderer)
    texts.append(dict(s=t.get_text(),x=box.x0,y=h-box.y1,w=box.width,h=box.height,size=t.get_fontsize()))
name='32-Token增长与缓存成本';svg=ROOT/'配图/源文件'/f'{name}.svg'
fig.savefig(svg,format='svg',metadata={'Title':'完整历史的累计输入与理想缓存费用','Description':'Deterministic teaching calculation, not benchmark data. Different y-axis scales for cumulative and current prompt tokens. Same logical input for both cost curves. Full history, fixed output and tool-result size; ideal caching of previous input prefix, no write premium, expiry, eviction or separate tool fees.'})
tree=ET.parse(svg);tree.getroot().set('width','150mm');tree.getroot().set('height',f'{150*h/w}mm');tree.write(svg,encoding='utf-8',xml_declaration=True)
fig.savefig(ROOT/'配图'/f'{name}.png',dpi=300)
with Image.open(ROOT/'配图'/f'{name}.png') as im:
    im.resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-color.png')
    im.convert('L').resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-gray.png')
(OUT/f'{name}-geometry.json').write_text(json.dumps(dict(w=w,h=h,font_unit='pt',texts=texts,nodes=[],paths=[],series=rows),ensure_ascii=False,indent=2))
plt.close(fig)
print(name,w,h,'minimum font 9.5 pt')
