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
const tmp=path.resolve(process.argv[2]||path.join(root,'27-配套代码','preview'));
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

const a=new Figure('27-网关自身安全',1700,'网关自身安全：资产、入口与五道防线','保护实际获准的凭证、配置和流量。构建依赖、请求处理及管理扩展是不同入口；五类控制相互配合，不表示所有攻击依次通过五层。下游执行授权保持独立。');
a.text(40,60,'网关自身安全：资产、入口与五道防线',38,C.ink,600);
a.text(40,110,'按实际权限确定保护范围，再为不同入口设置控制。',30,C.muted);
a.panel(155,260,'01','保护哪些资产',C.blue,C.blueBg);
a.node(80,255,350,125,'调用凭证',['厂商 Key / 云身份'],C.blue);
a.node(525,255,350,125,'管理与配置',['租户 / 路由 / 护栏'],C.blue);
a.node(970,255,350,125,'流量与资源',['请求 / 响应 / 配额'],C.blue);
a.panel(455,260,'02','攻击从哪里进入',C.red,C.redBg);
a.node(80,555,350,125,'构建与依赖',['软件包 / 镜像 / CI'],C.red);
a.node(525,555,350,125,'请求处理',['解析 / 认证 / 转发'],C.red);
a.node(970,555,350,125,'管理与扩展',['配置 / 测试 / 插件'],C.red);
a.panel(755,640,'03','五类控制相互配合',C.teal,C.tealBg);
const controls=[
 ['供应链','审核制品与来源，限制发布权限'],
 ['凭证最小化','缩小读取范围，绑定用途与目标'],
 ['运行时加固','隔离执行，限制出口与资源消耗'],
 ['收敛攻击面','关闭闲置功能，逐项检查授权'],
 ['检测与响应','识别异常，阻断、调查与恢复']
];
controls.forEach(([title,body],i)=>{
 const y=855+i*100;
 a.rect(80,y,1240,80,'#FFF',C.line,10);
 a.text(110,y+50,String(i+1).padStart(2,'0'),30,C.teal,600);
 a.text(185,y+51,title,34,C.teal,600);
 a.text(485,y+50,body,30,C.ink);
});
a.rect(40,1435,1320,220,C.pale);
a.text(80,1490,'失陷后的影响，取决于实际权限与独立边界',34,C.ink,600);
a.text(80,1545,'单个实例只取得必要凭证；下游工具继续独立授权。',30,C.muted);
a.text(80,1595,'一项检查通过，不代表其他入口或后续动作已被阻断。',30,C.muted);
await a.save();

const b=new Figure('27-上游目标与凭证绑定',1760,'上游目标校验与凭证绑定','服务端登记获准模型、端点、账户和凭证。发送前分别判断调用权限、实际连接目标和认证材料；不满足条件就拒绝。重定向和Fallback需要重新判断，获准内网推理端点可以保留。');
b.text(40,60,'上游目标与凭证：发送前逐项约束',38,C.ink,600);
b.text(40,110,'适用于模型出站调用；动态目标同样遵守登记与授权。',30,C.muted);
b.node(80,160,1240,150,'服务端维护可信配置',['逻辑模型 → 获准端点 / 厂商账户 / 凭证用途'],C.purple,C.purpleBg);
b.line([[385,310],[385,390]],C.purple);
b.node(80,390,610,180,'01  判断请求是否获准',['按租户、模型和用途授权','调用方不能任意覆盖连接参数'],C.blue,C.blueBg);
b.node(880,410,440,140,'拒绝请求',['权限或目标不符'],C.red,C.redBg);
b.line([[690,480],[880,480]],C.red);
b.line([[385,570],[385,650]],C.blue);
b.node(80,650,610,180,'02  约束实际连接目标',['协议 / 端口 / 解析 / 连接','校验 TLS 对端身份'],C.blue,C.blueBg);
b.node(880,670,440,140,'拒绝连接',['实际目标越过边界'],C.red,C.redBg);
b.line([[690,740],[880,740]],C.red);
b.line([[385,830],[385,910]],C.blue);
b.node(80,910,610,180,'03  选择匹配的厂商凭证',['绑定目标账户、接口与用途','重新构造出站认证信息'],C.teal,C.tealBg);
b.node(880,930,440,140,'拒绝发送',['凭证与目标不匹配'],C.red,C.redBg);
b.line([[690,1000],[880,1000]],C.red);
b.line([[385,1090],[385,1170]],C.teal);
b.node(80,1170,610,140,'获准的模型服务',['发送请求及相匹配的认证'],C.teal);
b.rect(40,1350,1320,360,C.pale);
b.text(80,1405,'目标发生变化，重新判断 01—03',34,C.ink,600);
b.text(80,1460,'重定向默认不自动跟随；确需支持时逐跳重新检查。',30,C.muted);
b.text(80,1510,'Fallback 重新选目标与凭证，不沿用前一目标的认证头。',30,C.muted);
b.text(80,1560,'获准内网推理服务可以访问；公网地址也不自动可信。',30,C.muted);
b.text(80,1610,'入站 Key 不作为厂商凭证；凭证不发送到未授权目标。',30,C.muted);
b.text(80,1660,'出口策略与代理约束实际路径，并验证配置确实生效。',30,C.muted);
await b.save();

const c=new Figure('27-漏洞发现与应急处置',1690,'漏洞发现与应急处置','核实受影响制品、入口、暴露窗口和利用迹象。没有发现入侵证据不等于安全。左侧漏洞暴露路径进行阻断、紧急修复和调查；右侧疑似失陷路径进行隔离、证据保留、撤销凭证、可信重建和恢复验证。发现迹象或高风险时进入事件处置。');
c.text(40,60,'漏洞发现之后：区分暴露与疑似失陷',38,C.ink,600);
c.text(40,110,'调查与阻断可并行；恢复需要证据，不只看补丁安装结果。',30,C.muted);
c.node(80,160,1240,150,'先核实影响范围',['制品与版本 / 入口可达性 / 暴露窗口 / 利用迹象'],C.purple,C.purpleBg);
c.line([[620,310],[620,420]],C.blue);
c.line([[780,310],[780,420]],C.red);
c.text(375,380,'尚未发现失陷证据',30,C.blue,600,'middle');
c.text(1025,380,'出现迹象 / 按高风险处置',30,C.red,600,'middle');
c.node(80,420,590,180,'漏洞暴露',['先阻断危险入口','加急修复，并追查历史'],C.blue,C.blueBg);
c.node(730,420,590,180,'疑似失陷',['隔离实例，控制继续损失','并行保留必要调查证据'],C.red,C.redBg);
c.line([[375,600],[375,680]],C.blue);
c.line([[1025,600],[1025,680]],C.red);
c.node(80,680,590,180,'复核暴露与利用情况',['核对修复和缓解效果','证据不足不等于没有入侵'],C.blue,C.blueBg);
c.node(730,680,590,180,'撤销凭证，追查影响',['在可信环境更新与分发','检查账号、配置及发布链路'],C.red,C.redBg);
c.line([[375,860],[375,940]],C.blue);
c.line([[1025,860],[1025,940]],C.red);
c.node(80,940,590,180,'验证后恢复与观察',['关注异常访问和配置变更','发现迹象即转失陷处置'],C.blue,C.blueBg);
c.node(730,940,590,180,'可信重建与恢复验证',['核对旧凭证失效与访问撤销','验证策略、业务和监测'],C.red,C.redBg);
c.rect(40,1170,1320,470,C.pale);
c.text(80,1225,'处置路径可以升级，止损不等待调查全部完成',34,C.ink,600);
c.text(80,1280,'左侧任何阶段出现失陷迹象，转入右侧事件处置。',30,C.muted);
c.text(80,1330,'暴露严重或难以排除高风险时，也可按疑似失陷处理。',30,C.muted);
c.text(80,1380,'新凭证不能交回仍被控制的实例；泄露凭证无默认宽限期。',30,C.muted);
c.text(80,1450,'恢复前核对',34,C.ink,600);
c.text(80,1505,'可信制品与配置 · 凭证和会话撤销 · 入口及出口限制',30,C.muted);
c.text(80,1555,'必要业务验证 · 在途连接处置 · 持续监测与审计',30,C.muted);
c.text(80,1605,'升级关闭已知漏洞；清除入侵还需要调查、撤销与恢复验证。',30,C.muted);
await c.save();
