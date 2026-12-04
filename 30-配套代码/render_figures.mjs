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
const tmp=path.resolve(process.argv[2]||path.join(root,'30-配套代码','preview'));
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

const a=new Figure('30-缓存事件与路由索引',1510,'缓存状态如何进入路由决策','事件索引来自缓存真实变化，但存在传递和恢复延迟；历史估计来自派发记录，不等于已经缓存。路由需要一致的前缀身份，在合格候选间比较等待和预填充代价，实际命中以执行时引擎状态为准。');
a.text(40,60,'缓存状态如何进入路由决策',38,C.ink,600);
a.text(40,110,'事件索引与历史估计，都有可见性和时效边界。',30,C.muted);
a.panel(155,440,'01','真实变化 → 事件索引',C.teal,C.tealBg);
a.node(70,260,360,190,'实际缓存',['计算完成后可复用','淘汰后不再可用'],C.teal);
a.node(575,260,300,190,'更新传播',['创建 / 淘汰事件','存在传递延迟'],C.teal);
a.node(1000,260,330,190,'路由索引',['记录缓存元数据','不保存 KV 张量'],C.teal);
a.line([[430,355],[575,355]],C.teal);
a.line([[875,355],[1000,355]],C.teal);
a.text(70,520,'实际状态与索引可能暂时不同；丢失与重启需要恢复。',30,C.muted);
a.panel(630,360,'02','派发记录 → 历史估计',C.purple,C.purpleBg);
a.node(70,735,400,150,'记录派发',['发送到哪里、何时发送'],C.purple);
a.node(650,735,680,150,'推测前缀仍然驻留',['可能还未计算完成，也可能已经淘汰'],C.purple);
a.line([[470,810],[650,810]],C.purple,{dash:true});
a.text(560,780,'有效期内',30,C.purple,400,'middle');
a.text(70,945,'不要求专门的缓存事件；仍须正确解析前缀与实际服务路径。',30,C.muted);
a.panel(1025,445,'03','一致身份 + 可见状态 → 代价判断',C.blue,C.blueBg);
a.node(70,1130,480,200,'一致的缓存身份',['模型 / LoRA / 隔离域','连续匹配的 Token 前缀'],C.blue);
a.node(730,1130,600,200,'合格候选之间打分',['等待估计 + 未命中部分预填充','实际命中以执行时状态为准'],C.blue);
a.line([[550,1230],[730,1230]],C.blue);
a.text(70,1400,'索引查询也有开销；持续核对路由预测与引擎实际命中。',30,C.muted);
await a.save();

const b=new Figure('30-LoRA服务资格与加载',1670,'LoRA：先确认能服务，再比较加载代价','控制面目录描述适配器授权、不可变版本、基础模型兼容与可信加载路径。CPU缓存、GPU驻留和运行等待请求是三种不同信息。调度器在合格候选内比较排队、加载与KV复用代价；暂不能接纳时，仅在预算允许且具备等待机制时有界等待，否则拒绝。');
b.text(40,60,'LoRA：先确认能服务，再比较加载代价',38,C.ink,600);
b.text(40,110,'已获准提供、已经驻留、正在使用，分别回答不同的问题。',30,C.muted);
b.panel(155,330,'01','平台目录：是否允许、是否能够服务',C.purple,C.purpleBg);
b.node(70,260,610,165,'固定目标版本',['基础模型版本 + 适配器制品版本'],C.purple);
b.node(720,260,610,165,'确认服务资格',['租户授权 / 结构兼容 / 可信加载路径'],C.purple);
b.panel(520,420,'02','运行状态：影响代价，不替代服务资格',C.teal,C.tealBg);
b.node(70,625,390,200,'CPU 缓存',['可能省去制品读取','仍可能需要换入 GPU'],C.teal);
b.node(505,625,390,200,'GPU 驻留',['可能省去换入','仍可能排队或饱和'],C.teal);
b.node(940,625,390,200,'运行 / 等待请求',['表示请求活动','不是完整驻留清单'],C.teal);
b.text(70,890,'批次 LoRA 上限 ≠ CPU 缓存容量 ≠ GPU 驻留清单。',30,C.muted);
b.panel(975,360,'03','端点选择：资格与容量满足后再比较',C.blue,C.blueBg);
b.node(70,1080,760,190,'合格候选的预计代价',['排队 + 必要加载 + 未命中部分预填充','检查状态时效、剩余预算与加载并发'],C.blue);
b.node(1040,1080,290,190,'暂不能接纳',['预算内等待','或拒绝'],C.red,C.redBg);
b.line([[830,1175],[1040,1175]],C.red);
b.text(935,1145,'暂无可用',30,C.red,400,'middle');
b.rect(40,1370,1320,250,C.pale);
b.text(80,1425,'热门适配器多副本准备，由平台管理布局与预热。',32,C.ink,600);
b.text(80,1485,'版本切换需处理旧请求、缓存身份与索引失效。',30,C.muted);
b.text(80,1540,'加载失败或超时，不能悄悄改用基础模型返回成功。',30,C.muted);
await b.save();
