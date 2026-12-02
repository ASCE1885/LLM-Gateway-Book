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
const tmp=path.resolve(process.argv[2]||path.join(root,'28-配套代码','preview'));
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

const a=new Figure('28-自建推理前的网关',1530,'自建推理：治理、路由与执行的分工','保留原图位置。上层负责调用治理和资源池选择；下层选择合格端点，EPP可返回选择结果而不承担完整响应转发。云端仅在获准且有余量时承接请求；引擎与平台保留独立职责。');
a.text(40,60,'自建推理：治理、路由与执行的分工',38,C.ink,600);
a.text(40,110,'容量有边界；两层是逻辑职责，可以合并或拆分部署。',30,C.muted);
a.node(80,160,800,120,'调用方：交互请求与批处理',[],C.ink);
a.line([[480,280],[480,350]]);
a.node(80,350,800,200,'AI 网关：治理与资源池选择',['身份 / 租户 / 预算 / 能力 / 审计','按数据、质量与容量约束决定去向'],C.blue,C.blueBg);
a.node(1000,365,320,170,'合格云端目标',['获准且有余量','也有配额与故障'],C.blue,C.blueBg);
a.line([[880,450],[1000,450]],C.blue);
a.text(940,420,'溢出',30,C.blue,400,'middle');
a.line([[480,550],[480,650]],C.teal);
a.text(520,610,'选择本地资源池',30,C.teal);
a.node(80,650,800,200,'推理路由：选择合格端点',['模型 / 适配器 / 就绪 / 排队 / 缓存','依据可见状态选择，交由网关转发'],C.teal,C.tealBg);
a.node(1000,650,320,200,'可插拔 EPP',['接收请求信息','返回端点选择'],C.teal);
a.line([[880,700],[1000,700]],C.teal);
a.line([[1000,800],[880,800]],C.teal);
a.line([[480,850],[480,940]],C.teal);
a.text(520,905,'转发请求',30,C.teal);
a.rect(80,940,800,245,C.tealBg,C.line,14,true);
a.text(480,990,'推理副本池',34,C.teal,600,'middle');
a.node(110,1020,350,125,'合格副本 A',['可能跨多块 GPU'],C.teal);
a.node(500,1020,350,125,'合格副本 B',['执行批处理与生成'],C.teal);
a.node(1000,940,320,245,'平台与引擎',['就绪与伸缩','隔离与更新','执行与取消'],C.purple,C.purpleBg);
a.rect(40,1240,1320,240,C.pale);
a.text(80,1295,'状态反馈与执行责任',34,C.ink,600);
a.text(80,1350,'排队、运行与缓存信息需标明时间和作用域，不等于实时全知。',30,C.muted);
a.text(80,1400,'EPP 是端点选择扩展；请求和完整响应不必经它再次转发。',30,C.muted);
a.text(80,1450,'入口治理不能替代引擎与平台的安全隔离、资源保护和生命周期管理。',30,C.muted);
await a.save();

const b=new Figure('28-请求准入与溢出决策',1800,'请求准入与溢出决策','尚未派发的请求根据实际预算判断本地接纳、备用目标、异步延期或有界等待及拒绝。已派发请求另行检查重放、响应提交与取消，不形成无界重试链。');
b.text(40,60,'请求准入：让每一种去向都有边界',38,C.ink,600);
b.text(40,110,'决策对象是尚未派发的请求；等待估计不是延迟保证。',30,C.muted);
b.node(80,160,700,150,'读取请求的约束与剩余预算',['身份 / 模型能力 / 数据去向 / 时间 / 费用'],C.purple,C.purpleBg);
b.node(960,160,360,150,'已经派发？',['另查重放与取消'],C.purple,C.purpleBg);
b.line([[430,310],[430,390]],C.blue);
b.node(80,390,700,180,'本地能在预算内接纳？',['结合在途、队列、请求规模与指标时效','设置有界队列与并发预留'],C.blue,C.blueBg);
b.node(960,390,360,180,'接纳到本地',['选择合格端点','继续跟踪预算'],C.teal,C.tealBg);
b.line([[780,480],[960,480]],C.teal);b.text(870,450,'是',30,C.teal,600,'middle');
b.line([[430,570],[430,690]],C.blue);b.text(475,640,'否',30,C.blue,600);
b.node(80,690,700,180,'存在合格且有余量的备用目标？',['核对地域、能力、质量与授权','额度、费用及剩余时间也要允许'],C.blue,C.blueBg);
b.node(960,690,360,180,'派发到备用目标',['其他自建集群','或获准云 API'],C.teal,C.tealBg);
b.line([[780,780],[960,780]],C.teal);b.text(870,750,'是',30,C.teal,600,'middle');
b.line([[430,870],[430,990]],C.blue);b.text(475,940,'否',30,C.blue,600);
b.node(80,990,700,180,'业务允许异步延期？',['需要可持久保存的任务与截止期限','明确恢复执行和去重机制'],C.blue,C.blueBg);
b.node(960,990,360,180,'登记延期任务',['不记作已完成','追踪积压与期限'],C.purple,C.purpleBg);
b.line([[780,1080],[960,1080]],C.purple);b.text(870,1050,'是',30,C.purple,600,'middle');
b.line([[430,1170],[430,1290]],C.blue);b.text(475,1240,'否',30,C.blue,600);
b.node(80,1290,700,150,'受限等待、获准降级或拒绝',['按业务规则选择；不在资源池之间循环重试'],C.red,C.redBg);
b.rect(40,1490,1320,260,C.pale);
b.text(80,1545,'等待和切换都要消耗预算',34,C.ink,600);
b.text(80,1600,'队列有长度和时限；重试有总次数、时间与费用上限。',30,C.muted);
b.text(80,1650,'优先级不创造容量；监测延期积压，并防止批处理长期饥饿。',30,C.muted);
b.text(80,1700,'超时与断开需要传播取消；网关关闭连接不证明 GPU 已停止计算。',30,C.muted);
await b.save();
