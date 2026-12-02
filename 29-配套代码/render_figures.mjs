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
const tmp=path.resolve(process.argv[2]||path.join(root,'29-配套代码','preview'));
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

const a=new Figure('29-推理扩展',1590,'推理扩展：先选池，再选端点','上部为资源关联，下部为运行时调用。网关接收调用、调用EPP获取端点并转发模型请求。池内均为同类模型服务器，异步采集状态，响应阶段反馈实际服务端点。');
a.text(40,60,'推理扩展：先选池，再选端点',38,C.ink,600);
a.text(40,110,'资源描述关联；EPP 提供端点选择，网关执行转发。',30,C.muted);
a.rect(40,150,1320,240,C.pale);
a.text(70,197,'配置关系',32,C.ink,600);
a.node(70,220,350,135,'Gateway',['网关与监听器'],C.blue,C.blueBg);
a.node(525,220,350,135,'HTTPRoute',['挂接网关，引用池'],C.blue,C.blueBg);
a.node(980,220,350,135,'InferencePool',['选择 Pod，关联 EPP'],C.teal,C.tealBg);
a.line([[420,287],[525,287]],C.muted,{arrow:false});
a.line([[875,287],[980,287]],C.muted,{arrow:false});
a.text(70,460,'运行时调用',32,C.ink,600);
a.node(70,510,760,100,'调用方 / 上层 AI 网关',[],C.ink);
a.line([[375,610],[375,730]],C.blue);
a.line([[525,730],[525,610]],C.blue);
a.text(320,680,'请求',30,C.blue,400,'end');
a.text(580,680,'响应',30,C.blue);
a.node(70,730,760,320,'网关：执行路由与转发',['① 选定 InferencePool','④ 向选中端点转发','连接管理 / 超时 / 重试'],C.blue,C.blueBg);
a.node(1040,730,300,320,'EPP',['服务资格与准入','负载与缓存打分','返回选择结果'],C.purple,C.purpleBg);
a.line([[830,810],[1040,810]],C.purple);
a.text(935,782,'② 请求信息',30,C.purple,400,'middle');
a.line([[1040,910],[830,910]],C.purple);
a.text(935,882,'③ 端点列表',30,C.purple,400,'middle');
a.line([[830,1010],[1040,1010]],C.purple);
a.text(935,982,'⑤ 实际端点',30,C.purple,400,'middle');
a.line([[375,1050],[375,1210]],C.teal);
a.line([[525,1210],[525,1050]],C.teal);
a.text(320,1140,'④ 推理请求',30,C.teal,400,'end');
a.text(580,1140,'推理响应',30,C.teal);
a.line([[1190,1210],[1190,1050]],C.purple,{dash:true});
a.text(1230,1115,'状态',30,C.purple);
a.text(1230,1160,'采集',30,C.purple);
a.rect(70,1210,1270,270,C.tealBg,C.line,14,true);
a.text(705,1265,'同类推理端点：Qwen3-32B / vLLM',34,C.teal,600,'middle');
a.node(100,1305,360,130,'副本 A',['模型服务端点'],C.teal);
a.node(525,1305,360,130,'副本 B',['模型服务端点'],C.teal);
a.node(950,1305,360,130,'副本 C',['模型服务端点'],C.teal);
a.text(70,1540,'虚线为异步采集；完整推理响应由网关转发。',30,C.muted);
await a.save();

const b=new Figure('29-EPP服务资格与调度',1590,'EPP：先判断能否服务，再比较服务代价','先限定模型、适配器和候选范围，再检查指标与容量，最后对合格端点打分，生成同一池的候选列表。驻留状态只影响性能偏好，备选与首选遵守同样的硬约束。');
b.text(40,60,'EPP：先判断能否服务，再比较服务代价',38,C.ink,600);
b.text(40,110,'打分只发生在合格且可接纳的候选之间。',30,C.muted);
b.node(70,180,760,180,'① 服务资格',['模型 / LoRA 能力 / 就绪状态','限定子集 / 上层授权与隔离'],C.purple,C.purpleBg);
b.node(1040,180,300,180,'无合格候选',['返回 503','不扩大范围'],C.red,C.redBg);
b.line([[830,270],[1040,270]],C.red);
b.text(935,242,'未通过',30,C.red,400,'middle');
b.line([[450,360],[450,470]],C.blue);
b.text(495,425,'通过',30,C.blue);
b.node(70,470,760,180,'② 容量准入',['检查指标时效与剩余容量','缺失不按零负载处理'],C.blue,C.blueBg);
b.node(1040,470,300,180,'无法接纳',['拒绝或有界等待','按可信策略处理'],C.red,C.redBg);
b.line([[830,560],[1040,560]],C.red);
b.text(935,532,'未通过',30,C.red,400,'middle');
b.line([[450,650],[450,760]],C.blue);
b.text(495,715,'通过',30,C.blue);
b.node(70,760,760,180,'③ 性能打分',['排队 / KV / 前缀命中估计','LoRA 已驻留可获得亲和加分'],C.teal,C.tealBg);
b.node(1040,760,300,180,'性能偏好',['权重是策略选择','分数不是时延'],C.teal);
b.line([[450,940],[450,1050]],C.teal);
b.text(495,1005,'排序',30,C.teal);
b.node(70,1050,760,180,'④ 选择与返回',['同一池内的有序候选列表','每个备选都满足前述条件'],C.teal,C.tealBg);
b.node(1040,1050,300,180,'网关执行',['预算内尝试','跨池重新选端点'],C.blue,C.blueBg);
b.line([[830,1140],[1040,1140]],C.blue);
b.text(935,1112,'返回',30,C.blue,400,'middle');
b.rect(40,1310,1320,230,C.pale);
b.text(80,1365,'“能够服务”与“已经驻留”是两件事',34,C.ink,600);
b.text(80,1420,'获准按需加载的 LoRA 可以进入候选；已经加载可减少加载开销。',30,C.muted);
b.text(80,1470,'高缓存分、高优先级或备选身份，都不能抵消服务资格与容量约束。',30,C.muted);
await b.save();

const c=new Figure('29-EPP故障处理边界',1580,'三类失败，三条处理路径','区分有效的EPP拒绝、EPP连接或超时故障、已选推理端点的失败。FailClose为API默认，FailOpen需要独立保证资格和容量；重试受重放与响应交付和总预算限制。');
c.text(40,60,'三类失败，三条处理路径',38,C.ink,600);
c.text(40,110,'先识别失败来源，再决定退出、降级或重试。',30,C.muted);
c.panel(160,350,'01','主动拒绝：EPP 正常完成决策',C.red,C.redBg);
c.node(70,260,420,190,'EPP 返回拒绝',['429：按策略丢弃','503：无合格候选'],C.red);
c.node(720,260,590,190,'尊重拒绝结果',['FailOpen 不自动放行','如需跨池，另查资格与预算'],C.red);
c.line([[490,355],[720,355]],C.red);
c.text(605,327,'有效决策',30,C.red,400,'middle');
c.panel(550,370,'02','调用故障：EPP 无法正常响应',C.purple,C.purpleBg);
c.node(70,650,420,180,'EPP 不可用',['连接失败 / 调用超时','不是有效的拒绝结果'],C.purple);
c.node(720,650,590,180,'按 failureMode 处理',['FailClose：拒绝（API 默认）','FailOpen：需满足降级条件'],C.purple);
c.line([[490,740],[720,740]],C.purple);
c.text(605,712,'故障模式',30,C.purple,400,'middle');
c.text(80,880,'降级候选仍满足服务资格、隔离与独立容量保护。',30,C.muted);
c.panel(960,420,'03','推理失败：模型端点调用未成功',C.blue,C.blueBg);
c.node(70,1060,420,180,'推理端点失败',['已获得端点选择','失败发生在上游调用'],C.blue);
c.node(720,1060,590,180,'检查是否允许重试',['同池：合格备选；跨池：重选','检查重放、输出状态与总预算'],C.blue);
c.line([[490,1150],[720,1150]],C.blue);
c.text(605,1122,'重试规则',30,C.blue,400,'middle');
c.text(80,1300,'流式输出已开始，不能拼接另一轮生成；退出时传播取消。',30,C.muted);
c.rect(40,1430,1320,100,C.pale);
c.text(80,1490,'状态码只是线索；处理方式还取决于来源、请求状态与业务策略。',30,C.ink);
await c.save();
