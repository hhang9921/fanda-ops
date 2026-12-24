from pathlib import Path
import os,re,shutil,json
os.chdir(Path(__file__).parent)
pages=[]
def I(name,size=17):
 f=Path('icons/'+name+'.svg')
 if not f.exists():shutil.copy(Path(os.getenv('LUCIDE','/tmp/base-ui-dev/node_modules/lucide-static/icons'))/f.name,f)
 return f.read_text().replace('"24"',f'"{size}"')
def A(n,s,c=''):return f'<a href="#{n}" class="{c}">{s}</a>'
def B(s,n=0,c=''):return A(n,s,'btn '+c) if n else f'<span class="btn {c}">{s}</span>'
def P(s,n=0):return B(s,n,'primary')
def D(c,s):return f'<div class="{c}">{s}</div>'
def R(*s):return D('r',''.join(s))
def T(s):return '<h2>'+s+'</h2>'
def H(s):return '<h3>'+s+'</h3>'
def M(s):return '<small>'+s+'</small>'
def tag(s):return '<span class="badge">'+s+'</span>'
def C(s,c='purple'):return f'<span class="{c}">{s}</span>'
def tab(s,active=0):return D('tabs',''.join(A(int(t.rsplit(':',1)[1]),t.rsplit(':',1)[0],'tab'+(' on' if i==active else '')) for i,t in enumerate(s.split('|'))))
def tools(s):
 return D('tools',''.join('<div class="v"></div>' if x=='/' else A(int(n),I(ic)+t) for x in s.split() for ic,t,n in [x.split(':') if x!='/' else ('','','')]))
def table(h,rows,sel=-1):
 return '<table><tr>'+''.join('<th>'+x+'</th>' for x in h.split())+'</tr>'+''.join('<tr class="'+('sel' if i==sel else '')+'">'+''.join('<td>'+str(x)+'</td>' for x in row)+'</tr>' for i,row in enumerate(rows))+'</table>'
def field(s):return D('field',s)
def form(s):return ''.join('<label>'+t+'</label>'+field(v) for t,v in [x.split('=',1) for x in s.split('|')])
def grid(a,b):return D('grid',D('',a)+D('',b))
def bar(n):return f'<div class="bar"><b style="width:{n}%"></b></div>'
def code(s):return D('code','\n'.join(f'<span class="ln">{i+1:02}</span>'+x for i,x in enumerate(s.split('\n'))))
g=D('grow','');gap=D('gap','');big=D('gap2','');hr='<hr>';v=D('v','')
def side(title,s):
 out=R(H(title),g,I('plus'),I('ellipsis'))+'<br>'+field(I('search')+M('搜索名称或地址'))+'<br>'
 for line in s.split('|'):
  n,ic,t=line.strip().split(':',2)
  out+=A(n.strip('*'),f'<li style="padding-left:{8+(len(line)-len(line.lstrip()))*17}px" class="{"on" if "*" in n else ""}">'+C(I(ic,16))+t+'</li>')
 return '<aside>'+out+'</aside>'
def page(title,body,mod=0,status='',note=''):
 name=['工作台','服务器管理','数据库管理','任务中心','设置'][mod]
 head='<header>'+A(1,'<img src="../Base-Console.svg">极链云枢','r brand')+v+'<b>'+name+'</b>'+g+(B(I('arrow-right-left')+'切换模块 ⌄',1)+v)+M(I('hard-drive')+'　本机工作区')+A(32,I('settings',19))+'</header>'
 rail=D('rail',''.join(A(n,I(ic,21),'on' if i==mod else '') for i,(ic,n) in enumerate(zip(['house','square-terminal','database','arrow-left-right','settings'],[1,2,10,30,32]))) )
 body=D('shell',rail+body)+'<footer>'+C('●　'+(status or '本机工作区'),'green')+g+'UTF-8'+v+'本地存储'+v+A(30,I('list-checks',15)+'　任务中心')+'</footer>'
 pages.append([title,head+body,note])
def dialog(title,base,content,ok,n,back,test='',danger=False):
 return base+D('shade',D('dialog',R(T(title),g,A(back,I('x',20)))+gap+content+hr+R(test,g,B('取消',back),B(ok,n,'danger' if danger else 'primary'))))
recent=[('server','主服务器','SSH','10.20.0.11','刚刚',5),('database','订单中心','MySQL','commerce','8 分钟前',13),('layers','会话缓存','Redis','db0','32 分钟前',17),('database','数据仓库','PostgreSQL','analytics / public','昨天 18:32',14)]
def home(empty=False):
 def link(n,ic,t):return A(n,C(I(ic,17))+t+g+M(I('chevron-right',14)),'r quick')
 left=H('快捷操作')+link(3,'square-terminal','新建 SSH 连接')+link(11,'database','新建数据库连接')+link(15,'square-pen','新建查询')+hr+H('数据工具')+link(21,'arrow-right-left','数据传输')+link(24,'refresh-cw','数据同步')+link(27,'git-compare','结构同步')
 left+=hr+R(H('当前会话'),g,M('0' if empty else '1'))+(D('pad',M('暂无活动会话')) if empty else A(5,C(I('server'))+'主服务器'+g+C('●　在线','green'),'r quick')+M('　　10.20.0.11　·　SSH'))
 if empty:
  content=D('tools',H('最近连接'))+D('blank',C(I('unplug',32))+gap+H('暂无最近连接')+'<p>从左侧「快捷操作」新建连接。</p>')
 else:
  content=D('tools',H('最近连接')+tag('全部')+M('服务器　　 数据库')+g+field(I('search')+M('搜索连接名称　　　　　')))+table('连接名称 类型 主机或数据库 最近使用 操作',[[A(n,C(I(ic))+t),typ,loc,time,A(n,C('打开　↗'))] for ic,t,typ,loc,time,n in recent])
 return '<aside class="shortcuts">'+left+'</aside>'+D('grow dashboard',content)
page('工作台',home(),status='本机工作区　 /　 1 个活动会话',note='启动后直接显示最近连接，首次使用时从左侧新建连接。')
hosts=side('服务器分组','*2:folder-open:全部服务器      6|2:folder-open:生产环境| 5:server:主服务器| 5:server:网关节点| 5:server:数据节点|2:folder-open:开发测试| 5:server:测试节点| 5:server:构建节点| 5:server:开发机')
servers=hosts+D('grow room',R(T('全部服务器'),tag('6'),g,B(I('folder-plus')+'新建分组'),P(I('plus')+'新建连接',3))+gap+table('名称 主机地址 端口 用户 认证方式 状态 操作',[[A(5,C(I('server'))+t),f'10.20.{i//3}.{11+i}',22,'deploy','SSH 密钥' if i!=4 else '密码',C('● 已连接','green') if i==0 else M('○ 未连接'),A(3,'编辑')+'　'+A(5,C('终端 ↗'))] for i,t in enumerate('主服务器 网关节点 数据节点 测试节点 构建节点 开发机'.split())],0)+gap+M('双击服务器打开终端　 ·　 右键管理连接、复制配置或创建数据库隧道'))
def S(t,b,n='',st=''):page(t,b,1,st,n)
S('服务器列表',servers,'按环境分组。双击新开终端，右键可将该主机用于数据库连接。')
auth_select="""<label for="auth">认证方式</label>
<select class="field" id="auth" onchange="this.closest('.dialog').dataset.mode=this.value; document.getElementById('ssh-pass').value=''; document.getElementById('remember').checked=false">
<option value="password">用户名和密码</option><option value="key">SSH 密钥</option><option value="agent">SSH Agent</option></select>"""
ssh_user='<label for="ssh-user">用户名</label><input id="ssh-user" class="field" autocomplete="off" spellcheck="false" value="deploy">'
ssh_pass="""<div class="password-mode"><label for="ssh-pass">密码</label>
<input class="field" id="ssh-pass" type="password" autocomplete="new-password" placeholder="演示用，请勿输入真实密码">
<label class="r"><input id="remember" type="checkbox">记住密码（本机凭据库）</label></div>"""
auth_extra=ssh_pass+D('key-mode',form('私钥文件=~/.ssh/id_ed25519'+g+I('folder-open')))+D('agent-mode',gap+M('使用本机 SSH Agent 中已加载的密钥。'))
ssh_form=tab('常规:3|代理:3|高级:3')+grid(form('连接名称=主服务器|主机地址=10.20.0.11')+ssh_user,form('分组=生产环境　⌄|端口=22')+auth_select)+auth_extra+'<label class="r"><input type="checkbox" checked>连接后开启系统监控</label>'
S('新建 SSH 连接',dialog('新建 SSH 连接',servers,ssh_form,'保存并连接',4,2,B('测试连接',4)),'默认使用用户名和密码，可切换 SSH 密钥或 SSH Agent。预览仅演示表单，不验证或保存密码。')
S('主机指纹确认',dialog('首次连接此服务器',servers,'<p>请通过可信渠道核对以下主机指纹，确认后再继续。</p>'+form('主机=10.20.0.11 : 22|算法=ED25519|指纹=SHA256:a9JhG2t6LceVw5prYMLzePe4hj8o7bcEvTArwG1FJHY'),'信任并连接',5,3),'首次核验后保存主机密钥。已知指纹变化时停止连接，禁止自动替换。')
def chart():
 import random
 r=random.Random(35)
 return '<svg width="226" height="85" viewBox="0 0 226 85">'+''.join(f'<path d="M0 {y}H226" stroke="#40384d"/>' for y in [12,35,58,81])+''.join(f'<path stroke="{c}" fill="{c}" fill-opacity=".12" d="M0 85 '+' '.join(f'L{i} {r.randrange(a,b)}' for i in range(0,227,4))+' L226 85 Z"/>' for c,a,b in [('#ac73ff',8,54),('#54d6bf',43,78)])+'</svg>'
mon='<aside>'+R(H('主服务器'),g,C('● 在线','green'))+'<p>10.20.0.11　 ·　 Ubuntu 24.04</p>'+hr+R(M('运行时间'),g,'65 天 03 小时')+'<br>'+R(M('平均负载'),g,'0.46　0.58　0.72')+gap+''.join(R(t,g,M(val))+bar(n) for t,val,n in [('CPU','35%　/　8 核',35),('内存','11.7 / 31.1 GB',38),('磁盘　/','90.2 / 199 GB',45)])+hr+R(H('网络流量'),g,M('eth0　⌄'))+'<br>'+chart()+R(C('↑  787 KB/s'),g,C('↓  284 KB/s','green'))+hr+H('活跃进程')+'<br>'+table('进程 CPU 内存',[['postgres','16.8%','1.2 GB'],['node','10.5%','842 MB'],['nginx','4.2%','96 MB'],['redis','1.8%','54 MB']])+'</aside>'
term=D('code',C('deploy@edge-01','green')+C('  ~/services  ›  ')+'systemctl status api.service\n'+C('●','green')+' api.service  —  Commerce API\n    Loaded: loaded (/etc/systemd/system/api.service; enabled)\n    Active: '+C('active (running)','green')+' since Mon 2026-12-21 08:10:30 UTC\n  Main PID: 2926858 (node)\n    Memory: 842.0M\n\n'+C('deploy@edge-01','green')+C('  ~/services  ›  ')+'tail -f logs/api.log\n'+''.join(M('10:42:0'+str(i))+'  '+C('INFO','blue')+'    GET   /api/v1/'+x+'      '+C('200 OK','green')+'    '+str(8+i)+' ms\n' for i,x in enumerate(['orders  ','products','payments','health  ']))+C('▊'))
st='已连接　 /　 主服务器　 /　 SSH　 ·　 24 ms'
def ssh(bottom):
 return mon+D('grow',tab('●　主服务器　 ×:5|测试节点　 ×:5|＋:2')+term+D('tools',I('chevron-right')+M('输入命令，按 Tab 补全路径')+g+A(7,'历史记录')+A(7,'快捷命令')+I('settings'))+tab('文件:5|快捷命令:7|传输列表:8',bottom)+[D('tools',I('arrow-up')+'/ etc / nginx / '+C('conf.d')+g+I('refresh-cw')+A(8,I('upload')+'上传')+A(8,I('download')+'下载')+I('folder-plus'))+D('r',D('pad','▾　etc<br><br>　▾　nginx<br><br>'+C('　　　conf.d')+'<br><br>　　　sites-enabled')+D('grow',table('文件名 大小 修改时间 权限 用户组',[[A(6,C(I('file-code'))+x),str(i+1)+'.2 KB','2026-12-21 09:1'+str(i),'-rw-r--r--','root / root'] for i,x in enumerate(['api.conf','app.conf','proxy.conf','ssl.conf','web.conf'])],0))),tools('plus:新增命令:7 pencil:编辑:7 history:历史记录:7')+table('名称 命令 分组 操作',[[x,y,'常用',C('插入终端')] for x,y in zip(['查看日志','磁盘空间','服务状态','内存占用'],['tail -f logs/api.log','df -h','systemctl status api','free -h'])]),tools('pause:全部暂停:8 list:全部任务:30')+table('文件名 方向 大小 进度 状态 操作',[['assets.tar.gz','上传','842 MB',bar(62),'62%',C('暂停')],['logs.zip','下载','32 MB',bar(100),'完成',C('打开目录')]])][bottom])
S('终端与远程文件',ssh(0),'上方终端、左侧监控、下方 SFTP。横纵分隔条可拖动，文件双击打开编辑器。',st)
S('远程文件编辑',D('grow',tab('主服务器:5|api.conf　 ●:6',1)+tools('save:保存:6 files:另存为:6 search:查找:6 history:备份记录:40')+D('pad',M('主服务器　 /　 etc　 /　 nginx　 /　 conf.d　 /　 api.conf'))+code('server {\n    '+C('listen','blue')+' 443 ssl;\n    '+C('server_name','blue')+' api.example.com;\n\n    location / {\n        proxy_pass '+C('http://127.0.0.1:3000','green')+';\n        proxy_set_header Host $host;\n        proxy_set_header X-Real-IP $remote_addr;\n    }\n}')),'保存前核对远端版本和权限。若文件已改变，展示差异，禁止静默覆盖。',st)
S('快捷命令',ssh(1),'选择命令先填入输入栏，按回车才发送。历史可关闭和清空。',st)
S('文件传输队列',ssh(2),'显示上传和下载方向、进度与冲突。支持取消、重试和定位本地目录。',st)
page('首次启动',home(True),status='本机工作区　 /　 暂无活动会话',note='无账号引导和登录步骤。没有已保存连接时显示此状态。')
def DB(t,b,n,st='订单中心　 /　 MySQL 8.0　 /　 commerce'):page(t,b,2,st,n)
dbtools=tools('plug:连接:11 square-pen:新建查询:15 / table:表:10 panels-top-left:视图:14 function-square:函数:14 / file-input:导入:19 file-output:导出:20 / arrow-right-left:数据传输:21 refresh-cw:数据同步:24 git-compare:结构同步:27 archive:备份:39')
def db(b,active=0,pg=False):
 tree=side('连接','10:folder-open:生产环境|'+(' 10:database:›  订单中心| 14:database:⌄  数据仓库|  14:cylinder:⌄  analytics|   14:boxes:⌄  public|    *14:folder-open:表|     14:table:daily_sales|     14:table:events|    14:layers:视图|    14:layers:物化视图|    14:braces:函数|    14:list-ordered:序列' if pg else ' 10:database:⌄  订单中心|  10:cylinder:⌄  commerce|   '+('*' if active==0 else '')+'10:folder-open:表|    13:table:customers|    '+('*' if active else '')+'13:table:orders|    13:table:order_items|    13:table:payments|    13:table:products|   10:layers:视图|   10:braces:函数| 14:database:›  数据仓库')+'| 17:layers:›  会话缓存|10:folder:开发测试')
 return tree+D('grow',dbtools+tab('对象:14|分析查询　×:15' if pg else '对象:10|orders　×:13|查询 1　×:15|表设计　×:16|＋:15',active)+b)
names='customers orders order_items payments products refunds shipments stores suppliers warehouses'.split()
def obj(pg=False):
 return db(tools('folder-open:打开表:13 pencil:设计表:16 plus:新建表:16 refresh-cw:刷新:10 search:搜索对象:10')+D('pad',H('数据仓库　 /　 analytics　 /　 public' if pg else '订单中心　 /　 commerce　 /　 表'))+table('名称 所有者 模式 估计行数 大小 主键' if pg else '名称 引擎 排序规则 估计行数 大小 主键',[[A(13,C(I('table'))+x),'analyst' if pg else 'InnoDB','public' if pg else 'utf8mb4_0900_ai_ci',f'{(i+1)*12605:,}',str(12+i*4)+' MB','id'] for i,x in enumerate('daily_sales events fact_orders product_stats regions snapshots'.split() if pg else names)],1),0,pg)
dbase=obj()
DB('数据库对象浏览',dbase,'左树按连接、库、对象分级。双击表看数据，右键选择设计表、导出或传输。')
DB('数据库连接',dialog('新建数据库连接',dbase,R(P('MySQL',11),B('PostgreSQL',37),B('Redis',38))+gap+tab('常规:11|SSH 隧道:12|TLS:11|高级:11')+grid(form('连接名称=订单中心|主机地址=127.0.0.1|用户名=reader'),form('分组=生产环境　⌄|端口=3306|密码=•••••••••'))+gap+C('☑　保存密码　　　 ☑　只读模式'),'保存连接',10,10,B('测试连接')),'仅提供这三种引擎，默认端口分别为 3306、5432、6379。可切换认证、TLS 和读写限制。')
DB('SSH 隧道',dialog('编辑连接 · 订单中心',dbase,tab('常规:11|SSH 隧道:12|TLS:11|高级:11',1)+gap+C('☑　通过 SSH 隧道连接')+form('已保存的 SSH 服务器=主服务器　·　deploy@10.20.0.11'+g+'⌄')+grid(form('数据库地址=127.0.0.1'),form('数据库端口=3306'))+gap+D('box',R(I('laptop'),'本机',C('→'),I('server'),'主服务器',C('→'),I('database'),'订单中心'))+'<p>数据库地址以 SSH 服务器的网络环境为准。</p>','保存',10,11,B('测试隧道')),'通过连接 ID 引用主机。主机认证与数据库认证各自处理。')
def orders(n):
 return table('＃ id customer_id total_amount status created_at',[[i+1,90246-i,3012-i,'¥ '+str(129+i*15)+'.00',C('paid','green') if i%4!=2 else C('pending','gold'),'2026-12-21　10:'+str(48-i)+':23'] for i in range(n)],1)
DB('表数据编辑',db(tools('plus:新增行:13 minus:删除行:13 save:提交:13 undo:撤销:13 / list-filter:筛选:13 arrow-down-up:排序:13 file-output:导出:20')+orders(14)+D('tools',M('第 1–100 行　 /　 约 25,210 行')+g+'‹　 1　 2　 3　 …　 253　 ›'+v+'100 行 / 页　⌄'),1),'双击单元格编辑，暂存变更后统一提交。只读连接禁用写入工具。无唯一标识的行禁止直接修改。','订单中心　 /　 commerce.orders　 ·　 读写')
DB('PostgreSQL 对象',obj(True),'保留 Schema 层级与物化视图、序列等专属对象。切库时重建对应会话。','数据仓库　 /　 PostgreSQL　 /　 analytics.public')
query=code(C('SELECT')+' id, customer_id, total_amount, status, created_at\n'+C('FROM')+' orders\n'+C('WHERE')+' total_amount > '+C('100','gold')+'\n'+C('ORDER BY')+' created_at '+C('DESC')+'\n'+C('LIMIT')+' 100;\n\n'+M('-- ⌘ + Enter　执行当前语句'))
DB('SQL 查询',db(D('tools',B('订单中心　⌄')+B('commerce　⌄')+P(I('play')+'运行')+'停止　　格式化　　执行计划　　历史'+g+I('save'))+query+tab('结果 1:15|消息:15|执行计划:15')+orders(7)+D('pad',R(C('✓　查询成功','green'),M('100 行　·　12 ms'),g,B('导出结果',20))),2),'优先执行选区，其次执行当前语句。支持停止、格式化、补全及保存。手动事务固定连接。')
DB('表结构设计',db(tools('save:保存:16 plus:添加字段:16 trash-2:删除字段:16 code:SQL预览:27')+tab('字段:16|索引:16|外键:16|选项:16')+table('字段名 类型 长度 非空 默认值 备注',[[C(I('key-round'),'gold')+'id','BIGINT','—','☑','AUTO_INCREMENT','订单编号'],['customer_id','BIGINT','—','☑','—','客户编号'],['total_amount','DECIMAL','12, 2','☑','0.00','订单金额'],['status','VARCHAR','32','☑','pending','状态'],['created_at','DATETIME','—','☑','CURRENT_TIMESTAMP','创建时间']],2)+D('pad',H('字段属性')+grid(form('字段名称=total_amount|精度=12'),form('数据类型=DECIMAL　⌄|小数位数=2'))),3),'按引擎生成 DDL，提交前预览变更。缩窄类型需再次确认。')
redis=side('会话缓存','17:layers:⌄  Redis　·　生产| 17:database:⌄  db0　(12,580)|  17:folder:cache|  17:folder:config|  17:folder:session|  17:folder-open:⌄  user|   *17:key-round:10001|   17:key-round:10002|   17:key-round:10003|   17:key-round:10004| 17:database:›  db1　(320)| 17:database:›  db2　(0)')
def rd(b,i):return redis+D('grow',tools('plus:新建Key:17 refresh-cw:刷新:17 terminal:控制台:18 arrow-right-left:数据传输:28 repeat:数据同步:28')+tab('user:10001　×:17|控制台　×:18',i)+b)
rs='会话缓存　 /　 Redis　 /　 db0'
DB('Redis 键值编辑',rd(D('room',R(T('user:10001'),tag('HASH'),g,B('TTL　3,600 秒　'+I('pencil')),B(I('trash-2')+'删除'))+gap+R(field(I('search')+M('搜索字段　　　　　　　')),g,B('＋ 添加字段'),P('保存修改'))+gap+table('字段 值 长度 操作',[[k,x,len(x),C('编辑　　 删除')] for k,x in zip(['id','name','role','region','status','updated_at'],['10001','林沐','editor','上海','active','2026-12-21T08:21:24Z'])],1)+gap+M('6 个字段　 ·　 UTF-8　 ·　 只显示已加载的键')),0),'SCAN 分批浏览，按分隔符组织树。根据类型切换文本、成员、分数、字段或消息视图，TTL 支持永久及到期时间。',rs)
DB('Redis 控制台',rd(D('room',R(T('实例状态'),g,M('刚刚更新'),I('refresh-cw'))+gap+grid(D('box',M('内存占用')+gap+T('1.28 GB / 4 GB')+bar(32)),D('box',M('连接客户端')+gap+T('28')+'<p>每秒操作　1,240 次</p>'))+gap+H('命令控制台')+gap+D('code',C('db0 › ')+'TYPE user:10001\n'+C('hash','green')+'\n\n'+C('db0 › ')+'HGET user:10001 name\n"林沐"\n\n'+C('db0 › ')+'TTL user:10001\n(integer) 3600\n\n'+C('db0 › ▊'))),1),'命令在所选逻辑库运行。只读模式限制写命令，清库类命令单独拦截。',rs)
def wiz(t,steps,k,b,prev,n,ok='下一步'):
 return D('grow room',R(T(t),g,A(10,I('x',21)))+D('steps','<i></i>'.join((C('●　'+x) if j==k else C('✓　'+x,'green') if j<k else '○　'+x) for j,x in enumerate(steps.split())))+b+hr+R(B('取消',10),g,B('上一步',prev),P(ok+'　→',n)))
for imp in [True,False]:
 t='导入' if imp else '导出'
 DB('数据'+t,wiz('数据'+t,'选择文件 字段映射 确认导入' if imp else '选择数据 文件设置 确认导出',1,R(H('commerce.orders'),g,tag('CSV'),B('JSON'),B('Excel'))+form('本机文件=~/Documents/orders.csv'+g+I('folder-open'))+grid(form('字符编码=UTF-8　⌄'),form('分隔符=逗号　,　⌄'))+gap+table(('文件列 目标字段' if imp else '源字段 文件列')+' 类型 首行样本',[['☑　'+k,k,y,x] for k,y,x in zip(['id','customer_id','total_amount','status'],['BIGINT','BIGINT','DECIMAL','VARCHAR'],['90246','3012','129.00','paid'])])+gap+M('首行包含列名　 ·　 空值与空字符串分开处理'),10,30,'预览'+t),'本机文件向导支持字段映射与样本预览。导入先校验类型并报告错误行，导出可限定当前查询结果。')
def pair(redis=False):
 return R(C(I('database',21)),H('会话缓存 / db0' if redis else '订单中心 / commerce'),tag('生产 · 源'),C('　────────→　'),H('测试缓存 / db2' if redis else '测试实例 / commerce_test'),tag('测试 · 目标'))+gap
def job(t,steps,k,b,prev,n,ok,note):DB(t,wiz(t.split(' · ')[0],steps,k,b,prev,n,ok),note,'本机任务　 ·　 生产 → 测试')
tra='连接与方向 选择对象 传输设置 执行结果'
def end(src):
 return D('box',R(C(I('database',23)),H('源数据库' if src else '目标数据库'),g,tag('只读源' if src else '可写目标'))+form('连接='+('订单中心' if src else '测试实例')+g+'⌄|数据库='+('commerce' if src else 'commerce_test')+g+'⌄')+gap+M('MySQL 8.0　 /　 生产环境' if src else 'MySQL 8.0　 /　 开发测试'))
job('数据传输 · 来源与目标',tra,0,grid(end(True),end(False))+big+H('传输内容')+gap+R(P('●　结构和数据'),B('○　仅结构'),B('○　仅数据')),10,22,'选择对象','默认同类型迁移，阻止同一对象覆盖自身。交换方向需重置映射和预览。')
job('数据传输 · 选择对象',tra,1,pair()+R(H('已选择 3 张表'),g,field(I('search')+'搜索对象　　　　　'))+gap+table('源表 目标表 估计行数 大小 过滤条件',[[('☑　' if i<3 else '☐　')+x,x,f'{12605*(i+1):,}',str(12+i*4)+' MB',C('设置过滤条件')] for i,x in enumerate(names[:7])]),21,23,'传输设置','选择表后可改目标表名和行过滤条件。先校验关联依赖与目标写入权限。')
job('数据传输 · 写入策略',tra,2,pair()+D('box',H('目标表已存在时')+gap+R(P('跳过重复行'),B('遇到冲突停止'),B('按主键更新'),B('清空后写入'))+grid(form('每批行数=1,000'),form('并行表数=2'))+gap+C('☑　创建缺失表　　　 ☑　复制索引　　　 ☐　复制外键'))+gap+table('源表 目标表 写入策略 预计行数',[[x,x,'跳过重复行',f'{12605*(i+1):,}'] for i,x in enumerate(names[:3])]),22,29,'确认传输','清空目标必须二次确认。仅跳过明确的唯一键冲突，转换失败不可当作重复行忽略。')
sync='选择范围 差异汇总 逐行对比 确认同步'
job('数据同步 · 选择范围',sync,0,pair()+grid(form('源连接=订单中心 / commerce　⌄'),form('目标连接=测试实例 / commerce_test　⌄'))+gap+table('比对表 匹配键 对比字段 状态',[[('☑　' if i<3 else '☐　')+x,'id　⌄','全部可写字段　⌄',C('可比对','green')] for i,x in enumerate(names[:5])])+gap+M('以源端为准，单向比对。比对过程不会写入目标库。'),10,25,'开始比对','优先主键，其次非空唯一键，支持复合键。无可靠匹配键时禁止自动更新和删除。')
summary=pair()+R(H('比对完成'),g,M('3 张表　 ·　 43 条新增　 ·　 8 条修改'))+gap+table('表名 新增 修改 目标独有 相同 操作',[[x,C(a,'green'),C(b,'gold'),c,d,A(26,C('查看明细 →'))] for x,a,b,c,d in [('customers','12','3',0,12590),('orders','31','5',2,25174),('order_items','0','0',0,37815)]],1)+gap+D('box',H('同步策略')+gap+C('☑　新增缺失记录　　 ☑　更新差异字段　　 ')+M('☐　删除目标独有记录')+'<p>将写入 51 条记录，保留目标端独有的 2 条记录。</p>')
job('数据同步 · 差异汇总',sync,1,summary,24,26,'查看明细','目标端独有记录默认保留。更改方向、匹配键或过滤范围后预览失效。')
job('数据同步 · 字段对比',sync,2,pair()+R(H('orders　 /　 id = 90246'),tag('已修改'),g,M('‹　1 / 5　›'))+gap+table('字段 来源值 目标当前值 操作',[[x,C(a,'green') if a!=b else a,C(b,'gold') if a!=b else b,C('☑　更新') if a!=b else '相同'] for x,a,b in [('id','90246','90246'),('customer_id','3012','3012'),('total_amount','129.00','89.00'),('status','paid','pending'),('created_at','2026-12-21 10:48','2026-12-21 10:48')]])+gap+code(C('UPDATE')+" orders "+C('SET')+" total_amount = 129.00, status = 'paid'\n"+C('WHERE')+" id = 90246 AND total_amount = 89.00 AND status = 'pending';"),25,34,'检查同步计划','可按行与字段取消选择，提交时复核旧值，发生并发修改时报告冲突。')
job('结构同步', '选择对象 比较结构 预览变更',2,pair()+table('对象 变更 来源 目标 风险',[['☑　orders.note','新增列','VARCHAR(255)','缺失','低'],['☑　orders.idx_status','新增索引','status','缺失',C('可能锁表','gold')],['☐　orders.legacy_code','删除列','缺失','VARCHAR(32)',C('数据丢失','red')]])+gap+R(H('DDL 预览'),g,B('复制'),B('导出 SQL'))+gap+code(C('ALTER TABLE')+' orders\n    ADD COLUMN note VARCHAR(255);\n\n'+C('CREATE INDEX')+' idx_status ON orders (status);')+gap+M('已排除 1 项危险变更。执行前请确认目标库备份。'),10,30,'确认变更','仅在同类关系库间同步结构。默认排除删列、删表和类型缩窄。DDL 失败后重新读取结构。')
job('Redis 传输与同步','选择实例 匹配规则 差异预览',1,pair(True)+R(P('按差异同步'),B('复制全部匹配键'))+grid(form('包含模式=user:* , config:*|目标前缀=保留原键名'),form('排除模式=session:* , token:* , lock:*|冲突策略=跳过已存在的 Key　⌄'))+gap+C('☑　保留过期时间　　　 ☑　保持原始类型')+gap+table('源键 类型 剩余时间 目标状态 计划',[['user:10001','Hash','3,600 秒','缺失',C('新增','green')],['config:locale','String','永久','存在','跳过'],['user:10002','Hash','1,820 秒','存在','跳过']]),17,30,'检查计划','按键比较，保留源过期时刻。扫描期间已过期的键跳过，永久键单独标记。')
def task(t,b,n):page(t,b,3,'本机任务',n)
task('数据传输进度',D('grow room',R(T('订单数据传输'),tag('运行中'),g,B('暂停'),B('取消传输'))+big+pair()+D('box',R(T('65%'),g,M('已写入 49,160 / 75,630 行'))+bar(65)+R('3,120 行 / 秒',g,M('预计剩余 9 秒')))+gap+table('对象 已处理 总行数 状态',[['customers','12,605','12,605',C('完成','green')],['orders','25,210','25,210',C('完成','green')],['order_items','11,345','37,815',C('写入中')]])+gap+H('运行日志')+gap+D('code',M('10:42:08　')+'customers　校验通过\n'+M('10:42:14　')+'orders　　 校验通过\n'+M('10:42:17　')+'order_items　已提交第 11 批')+gap+R(g,P('在后台运行',30))),'切换工作区后继续运行。暂停在批次边界生效，取消保留已提交批次。')
tasks=D('grow room',R(T('任务中心'),g,B('定时计划',31),P('＋ 新建任务',21))+gap+tab('全部任务:30|正在运行:29|定时任务:31|执行记录:35')+gap+table('任务名称 类型 目标 进度 状态 操作',[[A(n,t),x,y,z,C(s,c),A(n,C(op))] for t,x,y,z,s,c,op,n in [('订单数据传输','数据传输','commerce_test','65%','执行中','purple','查看进度',29),('每日订单同步','数据同步','commerce_test','每天 02:00','等待中','blue','编辑计划',31),('会话缓存迁移','Redis 传输','测试缓存 / db2','92%','部分失败','red','查看详情',35),('前端资源包','文件上传','主服务器','100%','已完成','green','查看文件',8),('订单导出','文件导出','orders.csv','100%','已完成','green','打开目录',20)]])+gap+M('本机执行　 ·　 退出软件后定时计划暂停'))
task('任务中心',tasks,'全局统一展示文件、数据库和计划任务。筛选执行结果，失败后只重试可恢复部分。')
task('定时同步计划',dialog('定时同步计划',tasks,form('计划名称=每日订单同步|同步方向=订单中心 / commerce　→　测试实例 / commerce_test')+grid(form('执行频率=每天　⌄'),form('本地时间=02 : 00'))+form('错过执行时=跳过本次，等待下次计划　⌄')+gap+C('☑　启用计划　　 不允许同步删除')+'<p>仅在本机运行软件期间触发。相同任务未完成时跳过本次。</p>','保存计划',30,30),'保存范围、时区和冲突策略，不保存明文凭据。无人值守任务禁用破坏性选项。')
def settings(i,b):
 return side('偏好设置',('' if i else '*')+'32:sliders-horizontal:通用设置|'+('*' if i==1 else '')+'33:shield-check:安全与备份|'+('*' if i==2 else '')+'36:keyboard:快捷键')+D('grow room',b)
def opts(t,items):return D('box',H(t)+''.join(hr+R(x,g,y) for x,y in items))
page('通用设置',settings(0,T('通用设置')+gap+opts('工作区',[('启动页面',B('最近连接　⌄')),('外观',B('深紫色　⌄')),('保留最近连接',C('●　已开启'))])+gap+opts('编辑器与终端',[('等宽字体',B('Menlo　14 px　⌄')),('终端回滚行数',B('10,000　⌄')),('监控刷新间隔',B('2 秒　⌄'))])),4,note='偏好写入本机，工作区切换保留现有会话。')
page('安全与备份',settings(1,T('安全与备份')+gap+opts('凭据保护',[('系统凭据存储',C('●　可用','green')),('保存命令与 SQL 历史',M('已关闭')),('受信任的 SSH 主机',B('查看指纹',4))])+gap+opts('本机配置',[('导出连接、分组和偏好设置',B('导出配置')),('从本机文件恢复',B('导入配置'))])+'<p>配置文件不包含密码、私钥、查询结果和运行日志。</p>'),4,note='配置导入先检查版本与冲突。恢复后重新绑定凭据，所有计划默认停用。')
DB('执行前确认',dialog('确认数据同步',D('grow room',T('数据同步')+big+summary),pair()+table('操作 影响行数',[['新增','43'],['更新','8'],['删除','0']])+gap+C('实际写入前将重新检查目标记录，冲突行会跳过。','gold')+form('输入目标库名称确认=commerce_test'),'执行同步',30,26),'锁定已核对的方向和作用范围。目标库名不匹配时保持提交按钮禁用。')
task('失败与重试',dialog('会话缓存迁移',tasks,R(C(I('triangle-alert',21),'gold'),H('部分失败'),g,tag('92 / 100 已完成'))+gap+table('失败原因 数量 处理方式',[['目标版本不兼容',3,'检查目标版本'],['连接中断',5,'可重试']])+gap+'<p>已写入的 92 个键将保留。仅重试连接中断的 5 个键，执行前重新检查源键和目标冲突。</p>','重试 5 项',30,30,B('导出报告')),'错误按原因分组。重试前复核目标，非幂等任务不自动重放。')
page('快捷键',settings(2,T('快捷键')+gap+table('操作 macOS Windows 作用范围',[['执行当前 SQL','⌘ Enter','Ctrl Enter','查询编辑器'],['保存文件','⌘ S','Ctrl S','编辑器'],['查找','⌘ F','Ctrl F','编辑器'],['关闭标签','⌘ W','Ctrl W','当前工作区'],['切换模块','⌘ K','Ctrl K','全局'],['中断前台程序','Ctrl C','Ctrl C','SSH 终端']])),4,note='终端焦点优先处理控制序列，避免全局快捷键吞掉远端输入。')
for pg in [True,False]:
 name='PostgreSQL' if pg else 'Redis'
 DB(name+' 连接',dialog('新建数据库连接',dbase,R(B('MySQL',11),(P if pg else B)('PostgreSQL',37),(B if pg else P)('Redis',38))+gap+tab('常规:11|SSH 隧道:12|TLS:11|高级:11')+grid(form('连接名称='+('数据仓库' if pg else '会话缓存')+'|主机地址=127.0.0.1|用户名='+('analyst' if pg else 'default')),form('分组=生产环境　⌄|端口='+('5432' if pg else '6379')+'|密码=•••••••••'))+form('初始数据库=analytics' if pg else '逻辑数据库=db0　⌄')+gap+C('☑　保存密码　　　 ☑　只读模式'),'保存连接',14 if pg else 17,10,B('测试连接')),'校验初始数据库与 Schema 访问权限。' if pg else '使用 ACL 用户及逻辑库编号。首版支持单实例。')
DB('数据库备份与恢复',dialog('备份与恢复',dbase,tab('备份:39|恢复:39')+form('当前对象=订单中心 / commerce|本机工具=/usr/local/bin/mysqldump'+g+I('folder')+'|输出位置=~/Documents/Backups/commerce.sql'+g+I('folder-open'))+gap+C('☑　包含结构　　 ☑　包含数据')+'<p>开始前将检查工具版本、磁盘空间和文件重名冲突。</p>','开始备份',30,10),'MySQL 与 PostgreSQL 使用用户指定的本机工具。恢复前显示目标、覆盖范围及版本风险。')
S('远程保存冲突',dialog('远程文件已更改',pages[5][1].split('<div class="shell">')[1].split('</div>',1)[1].split('</footer>')[0].split('<footer>')[0].rsplit('</div>',1)[0],M('主服务器　 /　 etc / nginx / conf.d / api.conf')+gap+grid(D('box',H('本地修改')+gap+C('proxy_read_timeout 60s;','green')),D('box',H('远程版本')+gap+C('proxy_read_timeout 90s;','gold')))+'<p>远程版本在编辑期间发生变化。保留本地草稿，重新加载后手动合并。</p>','重新加载',6,6,B('另存草稿')),'保留编辑缓存并核对远程版本。未解决冲突时不直接覆盖远程文件。',st)
out=Path('screens.html')
out.write_text('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="style.css"><style>body{width:1440px;height:900px;position:relative;overflow:hidden}</style><main></main><script>let pages='+json.dumps(pages,ensure_ascii=False)+''';onhashchange=()=>{let i=(+location.hash.slice(1)||1);document.querySelector('main').innerHTML=pages[i-1][1];parent.postMessage(i,'*')};onhashchange()</script>''')
Path('pages.json').write_text(json.dumps([[t,n] for t,b,n in pages],ensure_ascii=False,indent=2))
filenames=[f'{i:02}-{t}.png' for i,(t,b,n) in enumerate(pages,1)]
Path('页面索引.md').write_text('\n'.join(f'| [{i:02}　{t}](../页面图/{filenames[i-1].replace(" ","%20")}) | {n} |' for i,(t,b,n) in enumerate(pages,1)))
Path('../页面预览.html').write_text('''<!doctype html><meta charset="utf-8"><title>极链云枢 · 页面预览</title>
<style>*{box-sizing:border-box}body{margin:0;background:#0f0d15;color:#ede9f5;font:14px -apple-system,sans-serif;display:flex;height:100vh}aside{width:225px;background:#211d2a;padding:14px;overflow:auto}b{display:block;padding:12px 8px 20px;font-size:17px}a{display:block;color:#c5bbd6;text-decoration:none;cursor:pointer;padding:9px;border-radius:6px}a:hover,.on{background:#412b60;color:white}section{flex:1;min-width:0;padding:18px;display:flex;flex-direction:column;justify-content:center}iframe{border:none;transform-origin:0 0;width:1440px;height:900px}div{position:relative;margin:auto;overflow:hidden}footer{display:flex;align-items:center;gap:10px;color:#c5bbd6;font-size:13px;min-height:58px}span{flex:1}button{cursor:pointer;padding:6px 12px;background:#382848;color:white;border:0;border-radius:5px}</style>
<aside><b>极链云枢　/　设计</b></aside>
<section><div><iframe title="页面设计"></iframe></div><footer><span></span><a id="png" target="_blank">原图 ↗</a><button onclick="go(num-1)">上一页</button><button onclick="go(num+1)">下一页</button></footer></section>
<script>let files='''+json.dumps(filenames,ensure_ascii=False)+''',notes='''+json.dumps([n for t,b,n in pages],ensure_ascii=False)+''',num=1,f=document.querySelector("iframe"),box=f.parentNode,links=files.map((t,i)=>{let a=document.createElement('a');a.textContent=t.slice(0,-4).replace('-','　');a.onclick=()=>go(i+1);document.querySelector('aside').append(a);return a})
function go(i){if(files[i-1])f.src="设计源文件/screens.html#"+i}
onmessage=e=>{if(e.source!==f.contentWindow||!files[e.data-1])return;num=e.data;links.forEach((a,j)=>a.classList.toggle('on',j==num-1));links[num-1].scrollIntoView({block:'nearest'});document.querySelector('span').textContent=notes[num-1];document.querySelector('#png').href='页面图/'+files[num-1];history.replaceState(null,'','#'+num)}
onresize=()=>{let s=Math.min((innerWidth-262)/1440,(innerHeight-110)/900);box.style.width=1440*s+'px';box.style.height=900*s+'px';f.style.transform='scale('+s+')'};onresize();go(+location.hash.slice(1)||1);onkeydown=e=>{if(e.key=='ArrowRight')go(num+1);if(e.key=='ArrowLeft')go(num-1)}</script>''')
