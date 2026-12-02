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
const tmp=path.resolve(process.argv[2]||path.join(root,'24-配套代码','preview'));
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

// Figure 24-1 retains the original filename and its section in the chapter.
const a=new Figure('24-控制面与数据面',1680,'控制面、数据面与运行时依赖','控制面管理策略、身份与额度、配置发布和分析。业务请求在调用方、数据面和模型服务之间流动。数据面接收配置并依赖运行时协调与可靠计量，分离进程后仍需检查共享资源。');
a.text(40,60,'控制面与数据面：职责和依赖',38,C.ink,600);
a.text(40,110,'管理配置与在线执行分开；共享状态仍需独立设计。',30,C.muted);
a.rect(40,155,1320,270,C.purpleBg);
a.text(80,210,'控制面｜管理与分发',34,C.purple,600);
a.node(80,245,370,140,'策略与资源',['路由 / 模型 / 护栏'],C.purple);
a.node(515,245,370,140,'身份与额度',['权限 / Key / 预算'],C.purple);
a.node(950,245,370,140,'管理与分析',['配置发布 / 账单报表'],C.purple);
a.line([[700,425],[700,600]],C.purple,{dash:true});
a.text(735,490,'配置下发',32,C.purple,600);
a.text(735,535,'版本 / 有效期 / 适用范围',30,C.muted);
a.rect(395,600,610,390,C.tealBg,C.teal,16,true);
a.text(700,655,'数据面（多个实例）',34,C.teal,600,'middle');
a.text(700,715,'认证授权 · 限流与预算',30,C.ink,400,'middle');
a.text(700,765,'路由容错 · 协议与流式',30,C.ink,400,'middle');
a.text(700,815,'护栏 / 缓存 · 计量事件',30,C.ink,400,'middle');
a.rect(430,875,250,80,'#FFF',C.line,10);
a.text(555,926,'当前有效配置',30,C.teal,500,'middle');
a.rect(720,875,250,80,'#FFF',C.line,10);
a.text(845,926,'实例运行状态',30,C.teal,500,'middle');
a.node(40,720,250,180,'调用方',['发起请求','接收响应'],C.blue,C.blueBg);
a.node(1110,720,250,180,'模型服务',['外部 API','或自建推理'],C.blue,C.blueBg);
a.line([[290,810],[395,810]],C.blue,{both:true});
a.line([[1005,810],[1110,810]],C.blue,{both:true});
a.line([[535,990],[535,1170]],C.teal,{both:true});
a.text(565,1070,'准入 / 协调',30,C.teal,500);
a.line([[865,990],[865,1170]],C.amber);
a.text(900,1055,'可靠接收',30,C.amber,500);
a.text(900,1100,'按要求确认',30,C.muted);
a.node(70,1170,580,270,'运行时状态',['配额 / 预算 / 拒绝列表','共享协调或受控本地额度','具体依赖按部署选择'],C.teal,C.tealBg);
a.node(750,1170,580,270,'计量处理与受控存储',['持久化确认 · 重放去重','费用异步汇总，缺失待核对','内容记录按需启用','汇总结果供管理查询'],C.amber,'#FBF4E8');
a.rect(40,1490,1320,140,C.pale);
a.text(80,1545,'故障隔离要看完整依赖链',34,C.ink,600);
a.text(80,1600,'进程分开后，还要检查 CPU、连接池、共享存储和外部服务。',30,C.muted);
await a.save();

// Figure 24-2 separates publication, acceptance and effective application.
const b=new Figure('24-配置从发布到生效',1650,'配置从发布到生效的边界','发布、接受和实际生效分别观察。业务配置版本v42和v43只是示意，xDS的不同资源类型独立维护版本。ACK不保证已经生效，NACK不保证全部资源均未被接受。关联变更先准备依赖，再切换路由，满足条件后清理旧资源。');
b.text(40,60,'配置从发布到生效：三个不同的状态',38,C.ink,600);
b.text(40,110,'目标版本已发布，不代表每个实例已经可以使用它处理请求。',30,C.muted);
b.panel(155,340,'01','从期望配置到实际执行',C.blue,C.blueBg);
b.node(80,250,350,180,'已发布',['生成目标配置','记录对象与依赖'],C.blue);
b.node(525,250,350,180,'被接受',['相应校验通过','仍需完成应用'],C.blue);
b.node(970,250,350,180,'实际生效',['进入请求处理','持续检查业务结果'],C.blue);
b.line([[430,340],[525,340]],C.blue);
b.line([[875,340],[970,340]],C.blue);
b.text(80,475,'分别记录期望、校验与应用状态，并验证实际请求。',30,C.muted);
b.panel(535,395,'02','同一次变更，各实例进度可能不同',C.teal,C.tealBg);
b.node(80,635,380,220,'实例 A',['期望 v43 · 使用 v43','已完成应用','请求验证通过（示例）'],C.teal);
b.node(510,635,380,220,'实例 B',['期望 v43 · 使用 v42','等待依赖','尚未切换'],C.amber);
b.node(940,635,380,220,'实例 C',['期望 v43 · 使用 v42','校验未通过','按有效策略保留旧配置'],C.red);
b.text(80,905,'v42 / v43 是业务配置示意；xDS 资源类型各自维护版本。',30,C.muted);
b.panel(970,300,'03','关联变更：先准备，再切换',C.purple,C.purpleBg);
b.node(80,1070,350,130,'准备 Y',['相关资源与依赖就绪'],C.purple);
b.node(525,1070,350,130,'切换路由',['观察实际应用状态'],C.purple);
b.node(970,1070,350,130,'清理 X',['旧请求与引用满足条件'],C.purple);
b.line([[430,1135],[525,1135]],C.purple);
b.line([[875,1135],[970,1135]],C.purple);
b.text(80,1245,'单实例局部原子替换，不等于全体实例同时切换。',30,C.muted);
b.rect(40,1310,1320,290,C.pale);
b.text(80,1370,'ACK / NACK 的边界',34,C.ink,600);
b.text(80,1430,'ACK：资源单独校验有效，有意应用；不保证已成功生效。',30,C.ink);
b.text(80,1490,'NACK：至少一个资源无效；不保证整批资源均未被接受。',30,C.ink);
b.text(80,1550,'运行时是否可用，还要检查依赖与业务请求。',30,C.muted);
await b.save();

// Figure 24-3 keeps emergency revocation on a separate, non-crossing path.
const c=new Figure('24-控制面失联后的服务边界',1760,'控制面失联后的服务边界','按有效配置、缺失配置、陈旧配置、重启、新实例和预算依赖故障分别处理。紧急吊销需受控写入入口、拒绝列表或分发机制、所有执行点以及传播反馈，排队和在途调用分别处理。');
c.text(40,60,'控制面失联后，哪些请求还能继续',38,C.ink,600);
c.text(40,110,'判断依据：配置、权限、额度、运行时依赖与可用容量。',30,C.muted);
c.rect(40,155,1320,110,C.blueBg);
c.text(80,200,'普通配置通道失联',34,C.blue,600);
c.text(80,245,'下面按能力分别判断，不以一个“放行”开关处理全部请求。',30,C.muted);
const card=(x,y,num,title,lines,color,bg)=>{
 c.rect(x,y,640,210,bg);
 c.text(x+30,y+48,num+'  '+title,32,color,600);
 lines.forEach((s,i)=>c.text(x+30,y+98+i*42,s,30,C.ink));
};
card(40,300,'01','已有配置与权限有效',['依赖和容量可用','在原授权、额度内继续服务','凭证仍需满足有效期'],C.teal,C.tealBg);
card(720,300,'02','配置或授权信息缺失',['首次使用、缓存过期或被淘汰','无法重新获取时，限制受影响请求','拒绝或等待至明确超时'],C.amber,'#FBF4E8');
card(40,550,'03','超过允许陈旧时间',['按对象、风险和有效期处理','限制受影响请求','不能把旧配置无限续用'],C.amber,'#FBF4E8');
card(720,550,'04','携有效配置重启',['验证配置、版本和启动依赖','满足条件后恢复服务','配置副本必须确实可获得'],C.teal,C.tealBg);
card(40,800,'05','无配置的新实例',['先获取并验证引导配置','缺少配置时不接流量','扩容计划不等于可用容量'],C.blue,C.blueBg);
card(720,800,'06','严格预算依赖故障',['无法确认余额或完成预留','限制新增调用','已有受控额度按预设规则处理'],C.red,C.redBg);
c.rect(40,1070,1320,450,C.purpleBg);
c.text(80,1130,'紧急吊销：独立通道也要覆盖完整链路',34,C.purple,600);
c.node(80,1180,350,170,'受控写入入口',['认证授权仍可用','操作可审计'],C.purple);
c.node(525,1180,350,170,'拒绝列表 / 分发',['记录吊销决定','提供传播机制'],C.purple);
c.node(970,1180,350,170,'各入口与执行点',['检查与执行','失联按规则处理'],C.purple);
c.line([[430,1265],[525,1265]],C.purple);
c.line([[875,1265],[970,1265]],C.purple);
c.line([[1145,1350],[1145,1420],[255,1420],[255,1350]],C.purple,{dash:true});
c.text(700,1475,'传播反馈：覆盖范围、实际延迟、失联处理',30,C.purple,500,'middle');
c.rect(40,1570,1320,140,C.pale);
c.text(80,1625,'对已吊销凭证：新请求停止准入，排队请求派发前复核。',32,C.ink,600);
c.text(80,1680,'在途按策略处理；取消与最终费用继续核对。',30,C.muted);
await c.save();
