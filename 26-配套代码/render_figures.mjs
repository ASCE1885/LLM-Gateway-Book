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
const tmp=path.resolve(process.argv[2]||path.join(root,'26-配套代码','preview'));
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

const a=new Figure('26-压测链路与计时边界',1730,'压测链路与计时边界','历史实验中客户端和模拟上游共用一个逻辑CPU，网关使用另一个。区分直连与代理路径，分别记录计划到达、实际发起、首文本和终态。发起窗口与排空窗口单独报告。');
a.text(40,60,'压测链路：区分实验路径与计时边界',38,C.ink,600);
a.text(40,110,'历史布置示意；逻辑 CPU 亲和性不等于独占物理资源。',30,C.muted);
a.panel(155,470,'01','两条实验路径：分别测量，再比较分布',C.teal,C.tealBg);
a.node(80,260,350,125,'压测客户端',['逻辑 CPU 0'],C.teal);
a.node(970,260,350,125,'模拟上游',['逻辑 CPU 0'],C.teal);
a.line([[430,325],[970,325]],C.teal);
a.text(700,300,'直连',30,C.teal,600,'middle');
a.node(80,440,350,125,'压测客户端',['逻辑 CPU 0'],C.blue);
a.node(525,440,350,125,'被测网关',['逻辑 CPU 1'],C.blue);
a.node(970,440,350,125,'模拟上游',['逻辑 CPU 0'],C.blue);
a.line([[430,505],[525,505]],C.blue);
a.line([[875,505],[970,505]],C.blue);
a.text(80,605,'客户端与模拟上游共享资源，可能限制可施加的负载。',30,C.muted);
a.panel(665,440,'02','客户端记录四个时间点',C.blue,C.blueBg);
a.node(60,780,280,130,'计划到达',['t_plan'],C.blue);
a.node(390,780,280,130,'实际发起',['t_start'],C.blue);
a.node(720,780,280,130,'首个文本',['t_first'],C.blue);
a.node(1050,780,280,130,'请求终态',['t_end'],C.blue);
a.line([[340,845],[390,845]],C.blue);
a.line([[670,845],[720,845]],C.blue);
a.line([[1000,845],[1050,845]],C.blue);
a.text(80,970,'发起迟到＝实际发起 − 计划到达',30,C.ink);
a.text(80,1020,'首内容等待：分别从计划时刻、实际发起计量。',30,C.ink);
a.text(80,1070,'请求结束还须结合结果：完整交付、截断或失败。',30,C.muted);
a.panel(1145,310,'03','统计窗口与样本范围单独说明',C.purple,C.purpleBg);
a.text(80,1260,'固定发起窗口内：计划、实际发起、完成与达标数量。',30,C.ink);
a.text(80,1310,'停止新增后继续排空：单独报告排空与全程时长。',30,C.ink);
a.text(80,1360,'首文本缺失留空；先有内容后失败仍保留观测。',30,C.ink);
a.rect(40,1495,1320,180,C.pale);
a.text(80,1550,'网关内部耗时：用请求级阶段埋点',34,C.ink,600);
a.text(80,1605,'两轮 P50 相减只能描述分布变化，不能还原内部处理时间。',30,C.muted);
a.text(80,1650,'客户端、网络、模拟上游与调度都可能影响端到端结果。',30,C.muted);
await a.save();

const b=new Figure('26-开环闭环与容量判断',1670,'开环闭环与容量判断','开环按独立到达计划发起，超过生成器在途上限或发起容忍量记录未发起；闭环完成后再发起，慢响应降低到达率。容量需要需求确实到达、交付满足契约和资源持续承接的共同证据。不是实测曲线。');
b.text(40,60,'开环与闭环：负载如何到达，容量如何判断',38,C.ink,600);
b.text(40,110,'示意，不按时长比例绘制；本图不表示实测性能曲线。',30,C.muted);
b.panel(155,370,'01','开环：到达计划独立于请求完成',C.blue,C.blueBg);
b.node(80,265,350,125,'到达计划',['按约定时刻产生'],C.blue);
b.node(525,265,350,125,'实际发起',['记录发起迟到'],C.blue);
b.node(970,265,350,125,'请求执行',['完成 / 拒绝 / 失败'],C.blue);
b.line([[430,325],[525,325]],C.blue);
b.line([[875,325],[970,325]],C.blue);
b.text(80,445,'生成端满载或迟到超限：记录未发起，不等待空位。',30,C.ink);
b.text(80,495,'观察实际发起与迟到，固定设定值不等于完整施压。',30,C.muted);
b.panel(565,400,'02','闭环：固定调用者，完成后再发起',C.teal,C.tealBg);
b.node(80,675,350,140,'固定调用者',['持有并发槽位'],C.teal);
b.node(525,675,350,140,'请求执行',['等待本次结果'],C.teal);
b.node(970,675,350,140,'请求结束',['启动下一轮'],C.teal);
b.line([[430,745],[525,745]],C.teal);
b.line([[875,745],[970,745]],C.teal);
b.line([[1145,815],[1145,875],[255,875],[255,815]],C.teal,{dash:true});
b.text(700,935,'完成后发起下一次；慢响应会降低到达率。',30,C.teal,500,'middle');
b.panel(1005,360,'03','容量判断需要三类证据',C.purple,C.purpleBg);
b.node(80,1115,350,180,'需求确实到达',['无漏发 / 迟到受控','检查生成端余量'],C.purple);
b.node(525,1115,350,180,'交付满足契约',['协议 / 内容 / 时延','失败与缺失有记录'],C.purple);
b.node(970,1115,350,180,'资源持续承接',['在途 / CPU / 内存','依赖 / 配额 / 余量'],C.purple);
b.text(477,1215,'＋',38,C.purple,600,'middle');
b.text(922,1215,'＋',38,C.purple,600,'middle');
b.text(80,1340,'重复运行并覆盖业务周期；少量短时档位不能给出精确容量。',30,C.muted);
b.rect(40,1405,1320,220,C.pale);
b.text(80,1460,'停止扩大负载的信号，需要预先约定',34,C.ink,600);
b.text(80,1515,'时延或交付不达标、拒绝增加、积压持续增长、资源受限。',30,C.muted);
b.text(80,1565,'CPU 未满也可能受限；不能统一按“拐点的 50%～70%”定余量。',30,C.muted);
await b.save();
