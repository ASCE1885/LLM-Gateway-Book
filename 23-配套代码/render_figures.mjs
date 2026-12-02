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
const tmp=path.resolve(process.argv[2]||path.join(root,'23-配套代码','preview'));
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

// Figure 23-1: retain the original filename and section; move classification to Figure 23-2.
const a=new Figure('23-度量体系',1580,'一次流式请求的延迟与停顿','上游尝试、网关交付、客户端展示分别计时。下半部是200个Token、每个内容事件一个Token的合成例子，199个间隔中198个为30毫秒、一个为3000毫秒；TPOT约45毫秒，间隔P99仍为30毫秒，最大间隔为3000毫秒。');
a.text(40,58,'延迟口径与停顿：平均值之外，还要看什么',38,C.ink,600);
a.text(40,108,'先说明测量位置和内容类型；上半部为口径示意，不按时间比例绘制。',30,C.muted);
const lane=(y,label,sub,left,right,color,fill)=>{
 a.text(80,y+45,label,34,color,600);a.text(80,y+94,sub,30,C.muted);
 a.node(400,y,350,130,left,[],color,fill);a.node(970,y,350,130,right,[],color,fill);
 a.line([[750,y+65],[970,y+65]],color);
 a.text(860,y+35,'本端计时',30,color,500,'middle');
};
lane(190,'网关看上游','一次实际尝试','派发尝试','接收首个内容',C.blue,C.blueBg);
lane(390,'网关看交付','一次逻辑请求','接收请求','首次内容写出',C.teal,C.tealBg);
lane(590,'客户端看体验','接收时间另记','发起请求','首个内容展示',C.purple,C.purpleBg);
a.text(80,790,'首内容需说明：回答 / 推理 / 工具；隐藏推理的内部时刻不能直接测得。',30,C.muted);
a.rect(40,850,1320,550,C.pale);
a.text(80,910,'200 个 Token，199 个间隔，一次 3 秒停顿',34,C.ink,600);
a.text(80,965,'合成示例：每个内容事件恰好一个 Token；下方时间线为压缩示意。',30,C.muted);
a.rect(80,1010,430,100,C.tealBg,C.teal,10);
a.rect(540,1010,320,100,C.redBg,C.red,10);
a.rect(890,1010,430,100,C.tealBg,C.teal,10);
a.text(295,1074,'连续输出',34,C.teal,600,'middle');
a.text(700,1074,'停顿 3000 ms',34,C.red,600,'middle');
a.text(1105,1074,'继续输出',34,C.teal,600,'middle');
a.line([[510,1060],[540,1060]],C.muted);
a.line([[860,1060],[890,1060]],C.muted);
a.node(80,1180,380,160,'TPOT ≈ 45 ms',['平均值仍然很小'],C.blue,'#FFF');
a.node(510,1180,380,160,'间隔 P99 = 30 ms',['少量停顿也会被漏过'],C.purple,'#FFF');
a.node(940,1180,380,160,'最大间隔 = 3000 ms',['暴露单次明显停顿'],C.red,'#FFF');
a.text(40,1470,'一般网关测到的是分片间隔，不能把一个分片当成一个 Token。',30,C.muted);
a.text(40,1530,'同时观察：分布、每请求最大间隔、发生超阈值停顿的请求比例。',30,C.muted);
await a.save();

// Figure 23-2: distinguish known delivery failure, explicit exclusions, and unresolved outcomes.
const b=new Figure('23-请求结果与SLO分母',1800,'从请求结果到SLO统计','示例要求契约内完整回答。10000条结果中，305条有证据符合排除条件，9400条完整交付，295条未完整交付，其中120条截断，待确认为0。纳入9695条，完整交付率约96.96%。待确认记录不能自动视为成功或丢弃，原因未知不等于结果未知。');
b.text(40,58,'先确定统计范围，再计算分子与分母',38,C.ink,600);
b.text(40,108,'示例契约：交付完整回答；此图仅看交付结果，不包含时延条件。',30,C.muted);
b.node(80,170,1240,160,'每个逻辑请求一条去重结果 · 共 10000 条',['重试尝试单独记录，不重复计为面向调用方的新请求'],C.blue,C.blueBg);
b.line([[300,330],[300,470]],C.muted);
b.text(345,410,'证据满足排除条件',30,C.muted,500);
b.line([[935,330],[935,470]],C.teal);
b.text(980,410,'纳入或待确认',30,C.teal,500);
b.node(80,470,440,180,'排除 · 305',['退出分子与分母','公开理由和数量'],C.muted,C.pale);
b.node(570,470,750,180,'进入结果判定 · 9695',['完整交付 / 未完整交付 / 待确认'],C.teal,C.tealBg);
b.line([[650,650],[650,790]],C.blue);
b.line([[925,650],[925,790]],C.red);
b.line([[1200,650],[1200,790]],C.purple);
b.node(80,790,380,280,'本例排除项',['输入无效：90','入站认证失败：60','契约外配额：110','预期策略拒绝：45'],C.muted,C.pale);
b.node(530,790,240,210,'完整交付 G',['9400','通过交付条件'],C.blue,C.blueBg);
b.node(805,790,240,210,'未完整交付 B',['295','含截断 120'],C.red,C.redBg);
b.node(1080,790,240,210,'待确认 U',['0','不自动算成功'],C.purple,C.purpleBg);
b.line([[650,1000],[650,1150]],C.blue);
b.line([[925,1000],[925,1150]],C.red);
b.line([[1200,1000],[1200,1150]],C.purple);
b.node(80,1150,380,200,'结果不等于根因',['确认未交付就计失败','根因可以继续调查'],C.muted,C.pale);
b.node(530,1150,790,200,'本例：9400 / 9695 ≈ 96.96%',['分母 = 9400 + 295；待确认为 0','305 条排除项没有被当作成功'],C.teal,C.tealBg);
b.rect(40,1430,1320,260,C.purpleBg);
b.text(80,1490,'存在待确认记录时：展示区间与判定覆盖率',34,C.purple,600);
b.text(80,1555,'暂按 G + B + U 纳入；下界 G / (G + B + U)，上界 (G + U) / (G + B + U)。',30,C.ink);
b.text(80,1610,'这是情景上下界，不是置信区间；核实资格和终态后更新。',30,C.muted);
b.text(80,1660,'没有纳入请求时显示“无样本”；不能用扩大排除范围来改善指标。',30,C.muted);
b.text(40,1760,'策略拒绝与截断的处理由事先约定的服务承诺决定，不是统一免责规则。',30,C.muted);
await b.save();

// Figure 23-3: six stages with a return path routed entirely through the outer gutter.
const c=new Figure('23-质量信号与灰度闭环',1650,'从质量信号到灰度验证的闭环','从运行与反馈信号收集样本，校准评估，定位影响和责任组件，再调整网关、应用或数据链路，通过小流量对照判断是否继续放量。未满足预设要求则停止放量、回滚或重新定位；继续监测的返回路径绕过所有节点。');
c.text(80,58,'质量闭环：依据什么调整，怎样证明有效',38,C.ink,600);
c.text(80,108,'保持样本、版本、评估规则与变更之间的关联。',30,C.muted);
c.node(80,180,540,200,'01 · 收集信号与样本',['运行指标 + 业务反馈','记录覆盖率、分组和来源'],C.blue,C.blueBg);
c.node(780,180,540,200,'02 · 校准评估',['固定评估器与评分规则','人工样本复核，识别偏差'],C.teal,C.tealBg);
c.line([[620,280],[780,280]],C.blue);
c.line([[1050,380],[1050,530]],C.teal);
c.text(1090,470,'评估有效后',30,C.teal,500);
c.node(780,530,540,200,'03 · 定位影响与原因',['对照请求、模型和应用版本','根因与服务影响分别判断'],C.purple,C.purpleBg);
c.node(80,530,540,200,'04 · 由相应组件调整',['网关：路由 / 配额 / Fallback','应用与数据：Prompt / 检索 / 工具'],C.blue,C.blueBg);
c.line([[780,630],[620,630]],C.purple);
c.line([[350,730],[350,880]],C.blue);
c.text(390,820,'记录变更',30,C.blue,500);
c.node(80,880,540,200,'05 · 小流量对照验证',['保持任务的实验分组一致','检查关键业务组与回归样本'],C.teal,C.tealBg);
c.node(780,880,540,200,'06 · 按预设门槛决定',['通过：逐步放量并继续观察','未通过：停止 / 回滚 / 重新定位'],C.purple,C.purpleBg);
c.line([[620,980],[780,980]],C.teal);
c.line([[1050,1080],[1050,1180],[40,1180],[40,280],[80,280]],C.muted);
c.text(600,1235,'持续监测，验证效果是否保持',30,C.muted,500,'middle');
c.rect(80,1300,1240,200,C.pale);
c.text(120,1360,'验证维度：质量、时延、成本与安全要求',34,C.ink,600);
c.text(120,1420,'平均分提高，不代表关键分组没有退化；数据不足时不能宣布成功。',30,C.muted);
c.text(120,1470,'影子和回放也要控制接收范围、资源占用与工具副作用。',30,C.muted);
c.text(80,1570,'网关提供关联和路由能力；Prompt、检索、工具问题由相应组件处理。',30,C.muted);
c.text(80,1620,'模型标识不变，不能证明行为不变；不以降低拒答率为由绕过安全策略。',30,C.muted);
await c.save();
