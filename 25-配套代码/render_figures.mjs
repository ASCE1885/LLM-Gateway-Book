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
const tmp=path.resolve(process.argv[2]||path.join(root,'25-配套代码','preview'));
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

// Original figure retained in the deployment section; GitOps moves to figure 25-4.
const a=new Figure('25-多活与变更',1680,'多地域部署与故障切换边界','两个地域各自跨可用区运行，真实故障域还包含模型、身份、额度与存储。故障后先检查路径授权与容量，再逐步转移新流量。固定窗口的额度份额不能在旧份额未停止使用时重复分配。');
a.text(40,60,'多地域部署：先确认允许切换的边界',38,C.ink,600);
a.text(40,110,'副本数、实际依赖、可用容量和受控额度，需要一起检查。',30,C.muted);
a.node(280,160,840,180,'全局入口｜按策略接入',['按健康、地域和业务规则分流','已有流式连接不随入口切换迁移'],C.blue,C.blueBg);
a.line([[440,340],[440,410],[350,410],[350,480]],C.blue);
a.line([[960,340],[960,410],[1050,410],[1050,480]],C.blue);
const region=(x,label,az1,az2)=>{
 a.rect(x,480,620,530,C.tealBg,C.teal);
 a.text(x+40,540,label,34,C.teal,600);
 a.node(x+40,580,250,125,az1,['网关实例组'],C.teal);
 a.node(x+330,580,250,125,az2,['网关实例组'],C.teal);
 a.line([[x+165,705],[x+165,765]],C.teal);
 a.line([[x+455,705],[x+455,765]],C.teal);
 a.node(x+40,765,540,180,'模型路径与运行时依赖',['模型 / 身份 / 额度 / 存储','核对真实故障域'],C.teal);
 a.text(x+40,985,'地域内部也要预留故障承接余量',30,C.muted);
};
region(40,'地域 A','可用区 A1','可用区 A2');
region(740,'地域 B','可用区 B1','可用区 B2');
a.panel(1060,360,'01','故障后的新流量：先检查，再转移',C.purple,C.purpleBg);
a.node(80,1170,350,180,'路径获准',['能力 / 数据范围','身份与策略允许'],C.purple);
a.node(525,1170,350,180,'可以承接',['网关与上游余量','当前额度可用'],C.purple);
a.node(970,1170,350,180,'有界转移',['限速 / 重试预算','观察后逐步放量'],C.purple);
a.line([[430,1260],[525,1260]],C.purple);
a.line([[875,1260],[970,1260]],C.purple);
a.text(80,1395,'共同上游故障不会因网关多活而消失；跨地域路由仍须满足策略。',30,C.muted);
a.rect(40,1460,1320,170,C.pale);
a.text(80,1510,'份额不会随流量自动转移',34,C.ink,600);
a.text(80,1560,'同一固定窗口示例：A 60 万 + B 40 万 = 总上限 100 万 Token。',30,C.muted);
a.text(80,1610,'旧份额未确认停止使用前，不重复发放；令牌桶另管速率与突发。',30,C.muted);
await a.save();

const b=new Figure('25-长连接的优雅下线',1700,'长连接实例的优雅下线','120秒总预算为教学规划示意：10秒准备，90秒排空，20秒取消与清理。阶段并非Kubernetes固定时序，也不按时长比例绘制。摘流传播、应用拒绝新增、在途工作和终止期限需要配合。');
b.text(40,60,'长连接下线：停止新增，给在途工作留出窗口',38,C.ink,600);
b.text(40,110,'示例预算为教学规划；阶段可能重叠，下图不按时长比例绘制。',30,C.muted);
b.panel(155,300,'01','终止总预算：120 秒（教学示意）',C.blue,C.blueBg);
b.node(80,250,350,130,'准备 10 秒',['0–10 秒'],C.blue);
b.node(525,250,350,130,'排空 90 秒',['10–100 秒'],C.blue);
b.node(970,250,350,130,'清理 20 秒',['100–120 秒'],C.blue);
b.line([[430,315],[525,315]],C.blue);
b.line([[875,315],[970,315]],C.blue);
b.text(80,430,'preStop 与清理都消耗终止预算；不能等到强制终止后才保存记录。',30,C.muted);
const step=(y,n,title,lines,color,bg)=>{
 b.panel(y,200,n,title,color,bg);
 lines.forEach((s,i)=>b.text(80,y+120+i*48,s,30,C.ink));
};
step(495,'02','进入排空并通知入口摘流',['应用停止新增工作，处理已有连接上继续到达的新请求。','入口更新存在传播延迟，就绪变化不等于摘流已经完成。'],C.teal,C.tealBg);
step(735,'03','保留在途工作的完成窗口',['为已接受调用设置截止点，遵守剩余请求预算。','已有流式连接不会自动迁移到新实例或新地域。'],C.teal,C.tealBg);
step(975,'04','取消剩余工作，交付必要记录',['传播取消、释放本地资源；未知用量继续待核对。','强制终止可能跳过清理，远端生成与费用也可能尚未结束。'],C.amber,'#FBF4E8');
step(1215,'05','正常退出；到期仍未退出则可能被强制终止',['正常退出可以提前完成，结束时间受实际终止流程约束。','滚动更新时，排空中的旧实例仍然占用资源。'],C.red,C.redBg);
b.rect(40,1470,1320,180,C.pale);
b.text(80,1525,'流中断后的重试，仍要看交付与副作用',34,C.ink,600);
b.text(80,1580,'已收到的部分内容可能保留；重新生成不等于断点续传。',30,C.muted);
b.text(80,1625,'工具操作、重复费用、幂等与剩余预算，需要分别判断。',30,C.muted);
await b.save();

const c=new Figure('25-配置热更新与请求快照',1770,'配置热更新与请求快照','请求A持有v1直到完成，v2生效后请求B使用v2，无效v3被拒绝。持久化分替换前和替换后失败；有意回退以v4恢复v1路由，但安全、额度和上游健康按当前规则执行。');
c.text(40,60,'热更新：固定路由快照，分别执行实时约束',38,C.ink,600);
c.text(40,110,'单实例、指定配置范围的示意；跨实例传播与业务可用性另行验证。',30,C.muted);
c.panel(155,500,'01','路由版本与新旧请求共存',C.teal,C.tealBg);
c.node(80,250,330,130,'发布 v1',['初始路由'],C.teal);
c.node(535,250,330,130,'发布 v2',['替换当前快照'],C.teal);
c.node(990,250,330,130,'候选 v3 无效',['拒绝，当前仍为 v2'],C.red);
c.line([[410,315],[535,315]],C.teal);
c.line([[865,315],[990,315]],C.teal);
c.text(80,450,'长请求 A：取得 v1，至完成仍用 v1',32,C.teal,600);
c.line([[150,485],[1250,485]],C.teal);
c.text(80,585,'新请求 B',32,C.blue,600);
c.text(610,560,'v2 开始 → 完成',30,C.blue,500);
c.line([[610,595],[1250,595]],C.blue);
c.panel(705,300,'02','保存与发布：磁盘与内存不是一个事务',C.blue,C.blueBg);
c.node(80,805,350,130,'候选校验',['类型 / 引用 / 版本'],C.blue);
c.node(525,805,350,130,'提交配置文件',['同步 / 替换 / 确认'],C.blue);
c.node(970,805,350,130,'发布内存快照',['新请求取得新引用'],C.blue);
c.line([[430,870],[525,870]],C.blue);
c.line([[875,870],[970,870]],C.blue);
c.text(80,980,'已有请求可继续持有旧快照；恢复时需验证已提交文件。',30,C.muted);
c.panel(1045,350,'03','写入失败：明确能继续承诺什么',C.purple,C.purpleBg);
c.node(80,1145,580,180,'替换前失败',['保留旧文件与旧快照','不发布候选版本'],C.purple);
c.node(740,1145,580,180,'替换后确认失败',['停止新准入与继续发布','恢复核对，不宣称已回退'],C.red);
c.text(80,1370,'启动先验证已提交文件；损坏时拒绝，不静默覆盖。',30,C.muted);
c.panel(1435,285,'04','路由回退与实时约束分别管理',C.amber,'#FBF4E8');
c.text(80,1550,'有意回退：v4 恢复 v1 路由内容，发布版本仍递增。',30,C.ink);
c.text(80,1600,'吊销、预算、上游健康按当前规则检查，不随旧快照冻结。',30,C.ink);
c.text(80,1650,'示例仅实现路由快照；实时约束由实际执行组件承担。',30,C.muted);
await c.save();

const d=new Figure('25-GitOps协调与渐进发布',1790,'GitOps协调与渐进发布','提交经过校验和评审成为期望版本。协调器持续比较期望与实际状态，发布机制按分组观测推进、暂停或回退。各资源字段明确管理归属，紧急吊销不被普通配置回退覆盖。');
d.text(40,60,'GitOps：从期望声明到持续协调与业务验证',38,C.ink,600);
d.text(40,110,'配置同步、流量推进与业务验证各有职责，不能合并为一次“成功”。',30,C.muted);
d.panel(155,280,'01','提交形成期望版本',C.blue,C.blueBg);
d.node(80,250,350,130,'提交声明',['目的 / 范围 / 回退'],C.blue);
d.node(525,250,350,130,'校验与评审',['测试与授权规则'],C.blue);
d.node(970,250,350,130,'Git 期望版本',['声明式、版本化'],C.blue);
d.line([[430,315],[525,315]],C.blue);
d.line([[875,315],[970,315]],C.blue);
d.panel(480,480,'02','持续协调：实际状态需要反馈',C.teal,C.tealBg);
d.node(80,590,350,180,'期望状态',['控制器自动拉取','管理范围与字段归属'],C.teal);
d.node(525,590,350,180,'协调器',['Argo CD / Flux','同步与差异处理'],C.teal);
d.node(970,590,350,180,'实际状态',['资源 / 程序 / 配置','报告应用与健康'],C.teal);
d.line([[430,680],[525,680]],C.teal);
d.line([[875,680],[970,680]],C.teal);
d.line([[1145,770],[1145,840],[700,840],[700,770]],C.teal,{dash:true});
d.text(925,885,'观察与反馈',30,C.teal,500,'middle');
d.text(80,935,'同步成功、运行健康与业务达标，分开观察。',30,C.muted);
d.panel(1000,350,'03','渐进发布：推进、暂停或回退',C.purple,C.purpleBg);
d.node(80,1100,350,180,'流量推进',['匹配的发布机制','受控分流'],C.purple);
d.node(525,1100,350,180,'分组观察',['对照组 + 绝对门槛','样本与覆盖'],C.purple);
d.node(970,1100,350,180,'发布决策',['推进 / 暂停 / 回退','无数据不能当通过'],C.purple);
d.line([[430,1190],[525,1190]],C.purple);
d.line([[875,1190],[970,1190]],C.purple);
d.text(80,1320,'Argo Rollouts / Flagger 等需匹配路由集成，不自动支持任意配置灰度。',30,C.muted);
d.panel(1390,350,'04','归属与回退：防止控制器相互覆盖',C.amber,'#FBF4E8');
d.text(80,1510,'平台基线、租户状态、灰度权重和紧急措施，明确各自管理者。',30,C.ink);
d.text(80,1560,'git revert 形成新的期望提交；仍需同步、应用与业务验证。',30,C.ink);
d.text(80,1610,'暂停灰度后修正期望状态，避免自动重发已知错误版本。',30,C.ink);
d.text(80,1660,'紧急吊销保持优先约束，普通回退不能恢复已撤销权限。',30,C.muted);
await d.save();
