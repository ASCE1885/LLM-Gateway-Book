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
const tmp=path.resolve(process.argv[2]||path.join(root,'32-配套代码','preview'));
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

const a=new Figure('32-Agent流量',1660,'Agent任务：关联多类调用，观察整体进展','原图在六个维度小节保留。示意一个任务可以按需包含模型、工具执行与子任务委托，不规定每步都使用工具或完整历史。六个维度为请求与任务、时长与状态、流量与覆盖、身份与授权、风险与副作用、整体进展。');
a.text(40,60,'Agent 任务：关联多类调用，观察整体进展',38,C.ink,600);
a.text(40,110,'任务级约束建立在每次请求的鉴权、准入与计量之上。',30,C.muted);
a.node(440,170,520,135,'一个可信关联的任务',['目标 · 授权 · 预算'],C.purple,C.purpleBg);
a.node(70,420,360,175,'模型调用',['选择合格模型','记录实际用量'],C.blue,C.blueBg);
a.node(520,420,360,175,'工具执行',['先审查调用提议','再执行并取结果'],C.teal,C.tealBg);
a.node(970,420,360,175,'子任务委托',['共享或分配额度','关联父子任务'],C.purple,C.purpleBg);
a.line([[500,305],[500,355],[250,355],[250,420]],C.blue);
a.line([[700,305],[700,420]],C.teal);
a.line([[900,305],[900,355],[1150,355],[1150,420]],C.purple);
a.rect(40,640,1320,105,C.pale);
a.text(80,702,'按需分支、等待和重试；协议与上下文组织由实际实现决定。',30,C.muted);
const cards=[
 ['01  请求与任务',['逐次检查，同时关联任务','会话、步骤与尝试各有用途'],C.blue,C.blueBg],
 ['02  时长与状态',['任务生命周期不等于连接时长','明确检查点、状态归属与恢复'],C.teal,C.tealBg],
 ['03  流量与覆盖',['模型、工具与 Agent 委托','确认每类操作的实际执行点'],C.purple,C.purpleBg],
 ['04  身份与授权',['既要知道代表谁，也要知道谁执行','检查委托资格与资源权限'],C.blue,C.blueBg],
 ['05  风险与副作用',['内容风险与真实操作相互影响','授权、执行隔离与适当确认'],C.teal,C.tealBg],
 ['06  整体进展',['局部正常，也可能整体停滞','组合预算、步数、时间与进度'],C.purple,C.purpleBg]
];
cards.forEach(([title,sub,color,bg],i)=>{const x=i%2?720:40,y=795+Math.floor(i/2)*235;a.node(x,y,640,195,title,sub,color,bg);});
a.rect(40,1530,1320,90,C.pale);
a.text(80,1587,'模型提出工具调用 ≠ 工具已经执行；执行结果需要另行关联。',30,C.muted);
await a.save();

const b=new Figure('32-任务级治理闭环',1710,'任务级治理：调用前约束，调用后结算','可信任务关系连接主体、授权与根任务预算。每次实际调用经过资格与额度检查、预留、执行与结算。运行时判断进展并提出下一步，工具提议与工具执行分别检查。拒绝新派发不取消在途操作，不撤销已发生的副作用。');
b.text(40,60,'任务级治理：调用前约束，调用后结算',38,C.ink,600);
b.text(40,110,'模型、工具与委托调用分别检查，共享可信的任务约束。',30,C.muted);
b.rect(40,155,1320,140,C.purpleBg);
b.text(80,210,'可信任务关联：主体、授权范围与根任务预算',34,C.purple,600);
b.text(80,257,'运行时提出下一步；子任务和重试不能另起不受约束的额度。',30,C.muted);
b.node(170,365,770,195,'① 调用前：资格与额度',['核对权限、时间、步数和适用的重复策略','在共同余额中预留本次额度'],C.blue,C.blueBg);
b.node(1070,365,260,195,'拒绝新派发',['资格不满足','或额度不足'],C.red,C.redBg);
b.line([[940,462],[1070,462]],C.red);
b.node(170,680,770,155,'② 执行一次实际调用',['模型 / 工具 / Agent 服务执行本次操作'],C.teal,C.tealBg);
b.line([[555,560],[555,680]],C.blue);
b.node(1070,680,260,235,'处理在途工作',['传播取消意图','查询最终状态','核实副作用'],C.red,C.redBg);
b.line([[1200,560],[1200,680]],C.red);
b.node(170,955,770,195,'③ 调用后：结算与结果',['实际用量结算；未知用量保留待核实','工具提议已生成，执行工具仍需再检查'],C.teal,C.tealBg);
b.line([[555,835],[555,955]],C.blue);
b.node(170,1270,770,195,'④ 运行时判断业务进展',['更新可信进度，决定继续、等待或结束','保存检查点，检查业务完成条件'],C.purple,C.purpleBg);
b.line([[555,1150],[555,1270]],C.blue);
b.line([[170,1367],[70,1367],[70,462],[170,462]],C.blue);
b.text(95,1195,'继续',30,C.blue);
b.text(95,1245,'下一步',30,C.blue);
b.rect(40,1535,1320,130,C.pale);
b.text(80,1585,'停止新派发不等于撤销副作用；在途费用仍需核实。',30,C.muted);
b.text(80,1630,'网关与预算服务协作；业务授权、幂等与补偿由执行方落实。',30,C.muted);
await b.save();
