// Regenerate the two packaged catalogs from the installed source tree.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ANDROID_TOOL_GROUPS } from '../../integration/tool-disclosure.js';
import { createAndroidTools } from '../../targets/android/tools.js';
const root = dirname(fileURLToPath(import.meta.url));
const cases = {
 tools:'激活一个工具组，在下一请求核对实际披露的工具名。',
 capabilities:'对照设备序列号、连接代次、依赖和可用分组。',
 tabs:'切换两台测试设备，核对前台标签和独立代次。',
 devices:'扫描并比对设备身份，同一设备的多个地址应去重。',
 display:'对照截图像素宽高与方向，旋转后复查几何版本。',
 control:'申请并释放控制权，独立查询持有者及租约状态。',
 network:'对照已配置的代理与中继记录，回环请求不保证经过代理。',
 state:'核对当前标签、设备清单和已选设备。',
 status:'核对当前游戏的包名、进程号和前台 Activity。',
 input:'向指定触控区发送一次轻触，核对命中位置。',
 routes:'列出可用入口，核对清单声明及授权范围。',
 navigate:'打开已授权游戏入口，核对前台组件。',
 app:'仅重启测试应用，核对进程实例更新，避免清除存档。',
 theme:'切换系统主题，读取系统设置复核后恢复。',
 proxy:'启用已配置代理，核对设备设置并恢复原值。',
 fixture:'需专用助手，进入自绘测试场景后退出，核对组件与画面。',
 logcat:'仅采集当前进程，核对日志时间与 PID。',
 tree:'对照画面检查节点、文字与边界，自绘内容可能无原生子节点。',
 layout:'选取可见节点，对照实际像素边界与布局。',
 node_state:'对照指定控件是否可见、可用、选中。',
 tap:'点击已定位的控件，独立核对选中结果。',
 type:'发送指定文字，核对输入内容和码点数。',
 scroll:'从列表顶部向后滚动，核对首个可见项变化。',
 scroll_until:'定位航标 120，确认目标已可见，需长列表场景。',
 wait_for:'等待指定节点出现，用新树复核条件及超时。',
 fill_form:'需多字段原生表单，逐项回读文字和失败项。',
 gesture:'在手势区双指缩放，核对指距改变。',
 ime:'需启用测试输入法，输入指定文字并核对回显。',
 screenshot:'核对导出 PNG 的像素尺寸、方向与当前游戏画面。',
 evidence:'对照原图核验裁剪范围、文件与导出摘要。',
 annotation:'添加标注后复读坐标，再核对合成截图。',
 vision_image:'用已采集画面核对指定像素颜色及区域尺寸。',
 vision_find:'定位可见图标，叠加候选框复核中心点。',
 vision_compare:'同代次比较切页前后画面，核对变化区域。',
 vision_act:'定位可见按钮后点击，用新截图核对页面变化。',
 vision_baseline:'保存基线再读回，核对设备、代次与尺寸。',
 vision_check:'用同一基线分别检查原页面和切页结果，应可区分。',
 motion_session:'录制一次切页，核对有效帧数、时间跨度与丢帧。',
 motion_observe:'回看原始帧，核对触摸前后画面顺序。',
 motion_analyze:'比较静止和动态片段，用采样时间复核差异。',
 display_control:'临时修改显示设置，复查系统读数后恢复。',
 motion_control:'核对系统动画倍率，恢复原设置，游戏动画可能独立。',
 app_info:'比对安装包名、版本与调试标志。',
 process:'对照系统进程表，核对游戏 PID。',
 activity:'核对启动或切换后的前台组件。',
 window:'对照系统焦点窗口、尺寸和界面方向。',
 environment:'对照系统版本、设备架构与环境信息。',
 crash:'需已知故障样本，核对崩溃或 ANR 的包名和时间。',
 performance:'比较空闲与负载时间段，核对采样时长与进程。',
 frame_stats:'对照正常和迟滞场景的帧时间，注意自绘帧的统计范围。',
 logcat_session:'围绕一次操作开始并结束采集，复查进程和时间窗。',
 trace_session:'采集一次切页，核对 Perfetto 文件与有效时长。',
 trace_query:'在已录制追踪中核对目标进程和时间范围。',
 memory_session:'覆盖分配和释放两个阶段，核对进程与时间序列。',
 memory_snapshot:'分配前后分别采样，核对指标单位与进程实例。',
 memory_compare:'比较两份同进程快照，释放引用后不要求立即回收。',
 memory_analyze:'对照多轮驻留变化，不能仅凭一次占用判定泄漏。',
 heap_analyze:'需堆图样本，对照已知对象和引用关系。',
 network_session:'开始会话并发起本机测试请求，结束后核对会话状态。',
 network_events:'请求 200、503 和超时，逐一核对事件与界面结果。',
 network_detail:'对照本机请求的方法、路径、响应状态及耗时。',
 network_trace:'按页面 Trace ID 查询，确认请求和事件一一对应。',
 network_control:'对本机 POST /probe 启用离线，点正常 200，恢复后再次请求，预期先离线再成功。',
 network_evidence:'导出脱敏记录，核对事件数、状态及 Trace ID。',
 network_subscribe:'订阅后触发请求，核对增量事件和取消后的行为。',
 runtime_capabilities:'核对 SDK 返回的包名、进程实例、适配器和分组。',
 runtime:'临时设置 lab.count 为 42，复读后恢复初始值。',
 instrumentation:'启用 voyage.render，切页触发事件后停用，核对回调。',
 runtime_tree:'需应用注册组件树，对照节点层级和布局来源。',
 resource:'在稳定驻留状态读取资源目录，核对包名、资源记录与依赖。',
 dynamic_correlate:'用同一次操作的帧、事件和时间锚点交叉核对。'
};
const integrity = {
 search:'数值搜索 · 核对受控读取次数，外部静默读取不可见。',
 write:'地址读写 · 对照交易账本和余额。',
 pointer:'指针链 · 核对背包引用与归属。',
 freeze:'数值冻结 · 对照能量扣减前后的差值。',
 hook:'调用拦截 · 将结算值与独立计算结果比较。',
 injection:'注入 · 核对隔离模块清单与允许列表。',
 patch:'代码补丁 · 将隔离数据与基准内容比较。'
};
const definitions = createAndroidTools().definitions.map(d=>d.name);
if(new Set(definitions).size !== definitions.length || definitions.length !== Object.keys(cases).length) throw Error('工具清单发生变化，请核对案例');
function generate(unity){
 const local = new Set(unity ? ['resource','runtime','input'] : ['runtime','instrumentation','network_control','input','tap','type','scroll','gesture','ime']);
 const rows = definitions.map(name=>{
   const id = name.replace(/^android_/, '');
   const group = Object.entries(ANDROID_TOOL_GROUPS).find(([,v])=>v.tools.includes(name))?.[0] ?? '发现';
   let hint = cases[id];
   if(!hint) throw Error(name);
   if(unity){
     if(id==='runtime') hint='读取 SDK 只读状态，与当前游戏的实际数值对照。';
     if(id==='instrumentation'||group==='network') hint='本版未注册该接口，请在原生实验版对照。';
     if(['gesture','scroll','scroll_until','type','ime'].includes(id)) hint='需原生实验版的交互页。'+hint;
   }else{
     if(id==='resource') hint='本版未注册资源目录，请在 Unity 版对照。';
     if(id==='tap') hint='点击列表航标 001，复核已选项。';
     if(['type','ime'].includes(id)) hint+=' 目标文本为海A7🌊，共 4 个码点。';
   }
   return [name,group,hint,local.has(id)?'本机':'外证'];
 });
 rows.sort((a,b)=>Number(b[3]==='本机')-Number(a[3]==='本机'));
 for(const [id,title] of Object.entries(integrity)) rows.push([id,'专项',title+'仅判样本完整性，工具来源需外证。','完整性']);
 const file = resolve(root,unity?'../unity-lab/Assets/Resources/jury.txt':'jury.tsv');
 mkdirSync(dirname(file),{recursive:true});
 const data=rows.map(r=>r.join('\t')).join('\n')+'\n';
 if(process.argv.includes('--check')){if(readFileSync(file,'utf8').replaceAll('\r\n','\n')!==data)throw Error(file);}
 else writeFileSync(file,data);
 console.log(file,rows.length,local.size);
}
generate(false);generate(true);
