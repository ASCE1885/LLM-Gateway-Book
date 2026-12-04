import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
const require=createRequire(import.meta.url);
const modules=process.env.DIAGRAM_NODE_MODULES;
const getModule=name=>require(modules?path.join(modules,name):name);
const sharp=getModule('sharp');
const {createCanvas}=getModule('@napi-rs/canvas');
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const tmp=path.resolve(process.argv[2]||path.join(root,'31-配套代码','preview'));
fs.mkdirSync(tmp,{recursive:true});
fs.mkdirSync(path.join(root,'配图/源文件'),{recursive:true});
const C={ink:'#203348',muted:'#526477',blue:'#2E638C',teal:'#287F78',purple:'#705C97',amber:'#996B2E',red:'#9A5656',line:'#D6DFE8',pale:'#F7F9FB',blueBg:'#EAF2F8',tealBg:'#E9F4F0',purpleBg:'#F0ECF6',redBg:'#F8EFEF'};
const font=process.env.DIAGRAM_FONT||'Hiragino Sans GB';
const ctx=createCanvas(10,10).getContext('2d');
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
class Figure {
 constructor(name,h,title,desc){this.name=name;this.h=h;this.parts=[];this.texts=[];this.nodes=[];this.paths=[];this.title=title;this.desc=desc;}
 rect(x,y,w,h,fill=C.pale,stroke=C.line,r=14,node=false){this.parts.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}" stroke="${stroke}" stroke-width="2"/>`);if(node)this.nodes.push({x,y,w,h});}
 text(x,y,s,size=30,color=C.ink,weight=400,anchor='start') {ctx.font=`${weight} ${size}px "${font}"`;const m=ctx.measureText(s);let left=x-(anchor==='middle'?m.width/2:anchor==='end'?m.width:0);this.texts.push({s,x:left,y:y-m.actualBoundingBoxAscent,w:m.width,h:m.actualBoundingBoxAscent+m.actualBoundingBoxDescent,size});this.parts.push(`<text x="${x}" y="${y}" font-size="${size}" font-weight="${weight}" fill="${color}" text-anchor="${anchor}">${esc(s)}</text>`);}
 line(pts,color=C.blue,{dash=false,both=false,arrow=true}={}){this.paths.push({pts});this.parts.push(`<path d="${pts.map((p,i)=>(i?'L':'M')+' '+p.join(' ')).join(' ')}" fill="none" stroke="${color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"${dash?' stroke-dasharray="10 8"':''}/>`);const head=(a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy),ux=dx/len,uy=dy/len;const q1=[b[0]-ux*11-uy*6,b[1]-uy*11+ux*6],q2=[b[0]-ux*11+uy*6,b[1]-uy*11-ux*6];this.parts.push(`<path d="M ${q1.join(' ')} L ${b.join(' ')} L ${q2.join(' ')}" fill="none" stroke="${color}" stroke-width="3" stroke-linejoin="round"/>`);};if(arrow){head(pts.at(-2),pts.at(-1));if(both)head(pts[1],pts[0]);}}
 node(x,y,w,h,title,sub=[],color=C.blue,fill='#FFF'){this.rect(x,y,w,h,fill,C.line,12,true);this.text(x+w/2,y+48,title,34,color,600,'middle');sub.forEach((s,i)=>this.text(x+w/2,y+96+i*42,s,30,C.muted,400,'middle'));}
 panel(y,h,n,title,color,bg){this.rect(40,y,1320,h,bg);this.rect(70,y+28,50,45,'#FFF',color,8);this.text(95,y+61,n,30,color,600,'middle');this.text(144,y+62,title,34,color,600);}
 async save(){const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="150mm" height="${150*this.h/1400}mm" viewBox="0 0 1400 ${this.h}" role="img" aria-labelledby="title desc"><title id="title">${esc(this.title)}</title><desc id="desc">${esc(this.desc)}</desc><metadata>Editable book figure. Reference width 150 mm; minimum text 30 units, approximately 9.1 pt. PNG 300 dpi. Grayscale-readable labels. No external assets.</metadata><rect width="1400" height="${this.h}" fill="#FFF"/><g font-family="'${font}','PingFang SC','Microsoft YaHei',sans-serif">${this.parts.join('\n')}</g></svg>`;fs.writeFileSync(path.join(root,'配图/源文件',this.name+'.svg'),svg);const px=Math.round(150/25.4*300);const raster=await sharp(Buffer.from(svg),{density:300}).resize({width:px}).png().withMetadata({density:300}).toBuffer();fs.writeFileSync(path.join(root,'配图',this.name+'.png'),raster);await sharp(raster).resize({width:1050}).toFile(path.join(tmp,this.name+'-color.png'));await sharp(raster).greyscale().resize({width:1050}).toFile(path.join(tmp,this.name+'-gray.png'));fs.writeFileSync(path.join(tmp,this.name+'-geometry.json'),JSON.stringify({w:1400,h:this.h,texts:this.texts,nodes:this.nodes,paths:this.paths},null,2));console.log(JSON.stringify({figure:this.name,pixels:[px,Math.round(px*this.h/1400)],textCount:this.texts.length,minPt:30*150/1400*72/25.4}));}
}

const a=new Figure('31-选择性PD决策',1580,'选择性 PD：先确认可执行，再比较代价','先检查模型版本、适配器、隔离、KV格式和连接器兼容，再比较D本地与P到D路径的等待、计算、传输和首Token代价。一起考虑TTFT、ITL、容量和剩余预算；路径均不可行时，仅在预算允许且具备机制时等待，否则拒绝。');
a.text(40,60,'选择性 PD：先确认可执行，再比较代价',38,C.ink,600);
a.text(40,110,'Prompt 长度与缓存命中，都是判断信号。',30,C.muted);
a.panel(155,310,'01','检查资格：这条路径能否执行',C.purple,C.purpleBg);
a.node(70,260,920,155,'候选路径必须兼容且获准',['模型 / 版本 / LoRA / 隔离域 / KV 格式 / 连接器'],C.purple);
a.node(1120,260,210,155,'不满足',['排除路径'],C.red,C.redBg);
a.line([[990,337],[1120,337]],C.red);
a.panel(500,440,'02','分别估计：本地执行与远端交接',C.teal,C.tealBg);
a.node(70,605,600,245,'D 本地路径',['D 等待 + 未命中部分预填充','首 Token 生成','D 必须支持本地预填充'],C.teal);
a.node(730,605,600,245,'P → D 远端路径',['P 等待与计算 + KV 交接','D 接续等待 + 首 Token 生成','P 与传输资源必须可用'],C.teal);
a.text(70,905,'顺序路径可相加估计；可重叠阶段需按关键路径计算。',30,C.muted);
a.panel(975,440,'03','判断目标：首 Token、输出间隔与容量',C.blue,C.blueBg);
a.node(70,1080,600,235,'比较合格路径',['结合 TTFT / ITL / 容量影响','检查状态新鲜度与预测误差','使用请求的剩余预算'],C.blue);
a.node(850,1080,480,235,'有界等待或拒绝',['等待须有机制且预算允许','不扩大授权或兼容范围'],C.red,C.redBg);
a.line([[670,1200],[850,1200]],C.red);
a.text(760,1170,'均不可行',30,C.red,400,'middle');
a.rect(40,1450,1320,90,C.pale);
a.text(80,1505,'长输入不直接等于分离；高缓存命中也不保证立即执行。',30,C.muted);
await a.save();

const b=new Figure('31-llm-d请求执行路径',1700,'llm-d：调度、阶段协调与 KV 传输','以disagg-profile-handler和vLLM顺序式PD为例。L7代理调用EPP选出D及可选P，将请求发送至D前的边车。边车调用P，取得KV元数据后交给D引擎；D发起拉取，KV数据直接从P传至D。输出由D经边车和代理返回。');
b.text(40,60,'llm-d：调度、阶段协调与 KV 传输',38,C.ink,600);
b.text(40,110,'以 vLLM 顺序式 PD 为例；其他引擎可能采用不同协调方式。',30,C.muted);
b.node(70,190,700,190,'L7 代理',['执行选择并转发模型请求','向调用方返回输出流'],C.blue,C.blueBg);
b.node(1000,190,330,190,'EPP',['先选 D，再判断 P','返回端点选择'],C.purple,C.purpleBg);
b.line([[770,250],[1000,250]],C.purple);
b.text(885,220,'① 决策请求',30,C.purple,400,'middle');
b.line([[1000,330],[770,330]],C.purple);
b.text(885,300,'端点选择',30,C.purple,400,'middle');
b.rect(40,550,760,930,C.pale);
b.text(325,605,'D 服务端',32,C.ink,600);
b.line([[280,380],[280,650]],C.blue);
b.text(325,470,'② 阶段请求',30,C.blue);
b.line([[560,650],[560,380]],C.blue);
b.text(605,520,'输出流',30,C.blue);
b.node(70,650,700,230,'路由边车',['协调阶段调用与传输元数据','不搬运 KV 张量'],C.blue,C.blueBg);
b.node(1000,650,330,230,'P 推理引擎',['生成并保留 KV','返回传输元数据'],C.teal,C.tealBg);
b.line([[770,715],[1000,715]],C.blue);
b.text(885,685,'③ 调用 P',30,C.blue,400,'middle');
b.line([[1000,815],[770,815]],C.blue);
b.text(885,785,'④ 元数据',30,C.blue,400,'middle');
b.node(70,1150,700,220,'D 推理引擎',['按传输元数据发起 KV 拉取','接续解码并生成输出'],C.teal,C.tealBg);
b.line([[280,880],[280,1150]],C.blue);
b.text(325,970,'⑤ 本地请求',30,C.blue);
b.line([[560,1150],[560,880]],C.blue);
b.text(605,1080,'⑦ 输出流',30,C.blue);
b.line([[1165,880],[1165,1260],[770,1260]],C.teal,{dash:true});
b.text(885,1230,'⑥ KV 数据',30,C.teal,400,'middle');
b.text(1205,1040,'引擎间',30,C.teal);
b.text(1205,1090,'传输',30,C.teal);
b.text(80,1430,'同一 D 服务端内：边车负责协调，引擎负责计算。',30,C.muted);
b.rect(40,1520,1320,140,C.pale);
b.text(80,1575,'虚线为 KV 数据路径：由 D 发起拉取，数据从 P 流向 D。',30,C.muted);
b.text(80,1620,'无远端 P 决策时走本地路径；须满足能力、容量与预算。',30,C.muted);
await b.save();
