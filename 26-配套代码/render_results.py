"""从可追溯的历史汇总生成出版用统计图；SVG 保留文字，PNG 为 300 dpi。"""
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

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT/'26-配套代码/preview'
OUT.mkdir(parents=True, exist_ok=True)
font = os.environ.get('DIAGRAM_FONT_FILE', '/System/Library/Fonts/Hiragino Sans GB.ttc')
font_manager.fontManager.addfont(font)
family = font_manager.FontProperties(fname=font).get_name()
plt.rcParams.update({'font.family': family, 'font.size': 9.5, 'svg.fonttype': 'none',
    'axes.unicode_minus': False, 'axes.labelcolor': '#526477', 'text.color': '#203348',
    'xtick.color': '#526477', 'ytick.color': '#203348', 'axes.edgecolor': '#CBD5DF'})
source = json.loads((ROOT/'26-配套代码/historical-summary.json').read_text())
rows = source['recheck_2026_10']['low_load_and_resources']
labels = ['Go 最小实现', 'Rust 最小实现', 'Python 最小实现', 'LiteLLM 1.103.0']
fig = plt.figure(figsize=(1772/300, 2209/300), dpi=300, facecolor='white')
fig.text(.05,.965,'历史实验：延迟变化与 CPU 成本',fontsize=14,weight='bold')
fig.text(.05,.928,'2026 年 10 月批次｜2 vCPU 沙箱',color='#526477')
fig.text(.05,.870,'01  低负载：首文本 P50 的分布差值',fontsize=11.5,weight='bold')
fig.text(.05,.833,'直连基线 1.32 ms；20 RPS，201 个完成样本',color='#526477')
fig.text(.05,.500,'02  短流：每千次完成的 CPU 消耗（约）',fontsize=11.5,weight='bold')
fig.text(.05,.463,'50 并发、20 个内容分片；由历史汇总近似重建',color='#526477')

def bars(position,key,upper,xlabel,positive=False):
    ax=fig.add_axes(position)
    values=[r[key] for r in rows]
    colors=['#2E638C']*3+['#996B2E']
    rects=ax.barh(range(4),values,height=.48,color=colors,zorder=3)
    rects[-1].set_hatch('//');rects[-1].set_edgecolor('#715027')
    ax.set_yticks(range(4),labels,fontsize=9.5)
    ax.invert_yaxis();ax.set_xlim(0,upper)
    ax.set_xticks(list(range(0,upper+1,5)))
    ax.set_xlabel(xlabel,fontsize=9.5,labelpad=7)
    ax.tick_params(axis='y',length=0,pad=9)
    ax.tick_params(axis='x',length=3,labelsize=9.5)
    ax.xaxis.grid(True,color='#E4E9EE',linewidth=.6,zorder=0)
    for side in ('top','right','left'):ax.spines[side].set_visible(False)
    ax.spines['bottom'].set_linewidth(.6)
    for i,value in enumerate(values):
        ax.text(value+.35,i,('+' if positive else '')+f'{value:.2f}',va='center',fontsize=9.5)
    return values

values1=bars([.32,.60,.61,.20],'p50_distribution_difference_ms',22,'相对直连的 P50 差值（ms）',True)
values2=bars([.32,.23,.61,.20],'short_cpu_ms_per_completed_estimate',25,'CPU 秒 / 千次完成（近似）')
fig.text(.05,.135,'P50 差值不是逐请求开销；CPU 成本不是独占服务时间。',color='#526477')
fig.text(.05,.096,'LiteLLM 还承担额外功能，不构成等功能产品排名。',color='#526477')
fig.text(.05,.057,'大请求体、RSS 和长流结果继续保留在正文表格。',color='#526477')
fig.canvas.draw()
renderer=fig.canvas.get_renderer();w,h=fig.canvas.get_width_height()
texts=[]
for t in fig.findobj(matplotlib.text.Text):
    if not t.get_visible() or not t.get_text():continue
    box=t.get_window_extent(renderer)
    texts.append({'s':t.get_text(),'x':box.x0,'y':h-box.y1,'w':box.width,'h':box.height,'size':t.get_fontsize()})
name='26-性能实测'
(ROOT/'配图/源文件').mkdir(parents=True,exist_ok=True)
svg=ROOT/'配图/源文件'/f'{name}.svg'
fig.savefig(svg,format='svg',metadata={'Title':'历史实验：延迟变化与 CPU 成本','Description':'2026-10 historical aggregates. P50 distribution differences, approximate CPU seconds per 1000 completions. Not a language ranking. Editable text; reference width 150 mm.'})
tree=ET.parse(svg);tree.getroot().set('width','150mm');tree.getroot().set('height',f'{150*2209/1772}mm');tree.write(svg,encoding='utf-8',xml_declaration=True)
fig.savefig(ROOT/'配图'/f'{name}.png',dpi=300)
with Image.open(ROOT/'配图'/f'{name}.png') as im:
    im.resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-color.png')
    im.convert('L').resize((1050,round(im.height*1050/im.width))).save(OUT/f'{name}-gray.png')
(OUT/f'{name}-geometry.json').write_text(json.dumps({'w':w,'h':h,'font_unit':'pt','texts':texts,'nodes':[],'paths':[],'series':[values1,values2]},ensure_ascii=False,indent=2))
plt.close(fig)
print(name,w,h,'minimum font 9.5 pt; source batch 2026-10')
