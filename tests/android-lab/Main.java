package lab.offline.integrity;

import android.app.*;
import android.content.*;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.*;
import org.json.JSONObject;

public final class Main extends Activity {
    private final Handler ui=new Handler(Looper.getMainLooper());
    private SharedPreferences db;
    private Voyage v;
    private LinearLayout body;
    private ScrollView scroll;
    private TextView stats, notice;
    private int page;
    private boolean busy, blocked, active;
    private String message="", pending="";
    private static final int EXPORT_EVENTS=721;
    private static final long SEGMENT_LIMIT=512*1024;
    private String run;
    private boolean allowRestore;
    private boolean eventError;
    private String runFor(Voyage voyage, boolean fresh){
        if(!voyage.linked()){
            String saved=fresh?"":db.getString("run","");
            if(saved.matches("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")) return saved;
            return UUID.randomUUID().toString();
        }
        try {
            byte[] id=java.security.MessageDigest.getInstance("SHA-256").digest(voyage.token.getBytes(StandardCharsets.UTF_8));
            return String.format(Locale.ROOT,"%064x",new java.math.BigInteger(1,id));
        } catch(java.security.NoSuchAlgorithmException impossible){throw new AssertionError(impossible);}
    }
    private File segment(boolean previous){return new File(getFilesDir(),previous?"previous.jsonl":"current.jsonl");}
    private void event(String kind,String detail){event(v.seq,kind,detail);}
    private void event(int seq,String kind,String detail){
        try {
            JSONObject row=new JSONObject().put("run",run).put("seq",seq).put("kind",kind)
                .put("atMs",System.currentTimeMillis()).put("detail",detail);
            byte[] data=(row.toString()+"\n").getBytes(StandardCharsets.UTF_8);
            File file=segment(false);
            if(file.length()+data.length>SEGMENT_LIMIT){
                Files.move(file.toPath(),segment(true).toPath(),StandardCopyOption.REPLACE_EXISTING);
            }
            try(FileOutputStream output=new FileOutputStream(file,true)){output.write(data);}
        } catch(Exception error){
            if(!eventError) Toast.makeText(this,"无法记录事件，证据可能不完整",Toast.LENGTH_LONG).show();
            eventError=true;
        }
    }
    private void exportEvents(){
        Intent intent=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE,"client.jsonl");
        try {startActivityForResult(intent,EXPORT_EVENTS);}
        catch(ActivityNotFoundException missing){Toast.makeText(this,"系统没有文件选择器",Toast.LENGTH_LONG).show();}
    }
    @Override protected void onActivityResult(int code,int result,Intent data){
        super.onActivityResult(code,result,data);
        if(code!=EXPORT_EVENTS || result!=RESULT_OK || data==null || data.getData()==null) return;
        // Snapshot both bounded segments on the event writer's thread before opening a possibly remote provider.
        final byte[] snapshot;
        try(ByteArrayOutputStream bytes=new ByteArrayOutputStream()){
            if(segment(true).isFile()) Files.copy(segment(true).toPath(),bytes);
            Files.copy(segment(false).toPath(),bytes);
            snapshot=bytes.toByteArray();
        } catch(IOException error){Toast.makeText(this,"读取日志失败",Toast.LENGTH_LONG).show();return;}
        new Thread(()->{
            try(OutputStream stream=getContentResolver().openOutputStream(data.getData(),"wt")){
                if(stream==null) throw new IOException();
                stream.write(snapshot);
            } catch(Exception error){
                ui.post(()->Toast.makeText(getApplicationContext(),"导出失败，请重新选择位置",Toast.LENGTH_LONG).show());return;
            }
            ui.post(()->Toast.makeText(getApplicationContext(),"近期事件已导出",Toast.LENGTH_SHORT).show());
        }).start();
    }
    private String packageCheck;
    private String checkFiles(){
        try(java.util.zip.ZipFile apk=new java.util.zip.ZipFile(getPackageCodePath());
            BufferedReader lines=new BufferedReader(new InputStreamReader(getAssets().open("checks.txt"),StandardCharsets.US_ASCII))){
            java.security.MessageDigest digest=java.security.MessageDigest.getInstance("SHA-256");
            byte[] buf=new byte[8192]; Set<String> seen=new HashSet<>(); String line;
            while((line=lines.readLine())!=null){
                String[] fields=line.split(" "); seen.add(fields[1]);
                try(InputStream data=apk.getInputStream(apk.getEntry(fields[1]))){
                    int n; while((n=data.read(buf))!=-1) digest.update(buf,0,n);
                }
                if(!String.format(Locale.ROOT,"%064X",new java.math.BigInteger(1,digest.digest())).equals(fields[0])) return "包内文件摘要不一致";
            }
            if(seen.size()==5 && seen.contains("classes.dex")) return "包内 DEX 与四份原生库摘要一致";
        } catch(Exception ignored) { }
        return "无法核对安装包摘要";
    }
    private static final int WHITE=0xfff2efe3, TEAL=0xff8ce0ce, AMBER=0xffffce80, MUTED=0xffabc2c5;
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private LinearLayout column(){LinearLayout l=new LinearLayout(this); l.setOrientation(LinearLayout.VERTICAL); return l;}
    private TextView text(LinearLayout parent,String s,int size,int color){
        TextView t=new TextView(this); t.setText(s); t.setTextSize(size); t.setTextColor(color);
        t.setLineSpacing(dp(3),1); t.setPadding(0,dp(5),0,dp(5)); parent.addView(t); return t;
    }
    private void button(LinearLayout parent,String s,boolean enabled,Runnable fn){
        Button b=new Button(this); b.setText(s); b.setAllCaps(false); b.setTextSize(15); b.setTextColor(enabled?WHITE:MUTED);
        b.setEnabled(enabled); b.setAlpha(enabled?1f:0.52f); b.setOnClickListener(view->fn.run());
        GradientDrawable bg=new GradientDrawable(); bg.setCornerRadius(dp(10)); bg.setColor(enabled?0xff205358:0xff20343c); b.setBackground(bg);
        b.setMinHeight(dp(48)); b.setMinimumWidth(0); b.setPadding(dp(5),dp(6),dp(5),dp(6));
        boolean row=parent.getOrientation()==LinearLayout.HORIZONTAL;
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(row?0:-1,-2,row?1:0); lp.setMargins(dp(2),dp(4),dp(2),dp(2)); parent.addView(b,lp);
    }
    private void action(String a,String label){button(body,label,!busy&&!blocked&&pending.isEmpty()&&v.can(a),()->move(a));}
    private void log(String s){
        String old=db.getString("audit","");
        String row=String.format(Locale.CHINA,"%1$tF %1$tT",new Date())+"  #"+v.seq+"  "+s+"\n";
        db.edit().putString("audit",row+old.substring(0,Math.min(old.length(),12000))).apply();
    }
    private void reset(Voyage next){
        v=next; pending=""; blocked=false; allowRestore=false; message="新航程已启航"; page=0;
        run=runFor(v,true);
        event("start",v.linked()?"online":"offline");
        save(); event("state",v.state()); log(message+(v.linked()?" · 联机":" · 离线")); render();
    }
    private void save(){
        if(!db.edit().putString("run",run).putString("save",v.save()).putString("mirror",v.save()).putString("pending",pending).putString("message",message).commit()) {
            blocked=true; message="存档写入失败，已暂停。";
            event("info",message);
        }
    }
    private boolean intact(){
        if(blocked) return false;
        if(!v.save().equals(db.getString("mirror","")) || !v.save().equals(db.getString("save",""))){
            blocked=true; allowRestore=true; message="状态与本地存档不一致，已暂停。";
            event("state",v.state()); event("alert","存档副本与当前状态不一致"); event("blocked",message);
            log(message); render(); return false;
        }
        return true;
    }
    private void restoreSnapshot(){
        if(!allowRestore || busy || !pending.isEmpty()) return;
        try {
            String saved=db.getString("save","");
            Voyage previous=Voyage.parse(saved);
            if(!saved.equals(db.getString("mirror","")) || !saved.equals(previous.save()) || !run.equals(runFor(previous,false))
                || !db.getString("pending","").isEmpty()) throw new IllegalStateException();
            v=previous; blocked=false; allowRestore=false;
            message="已恢复至本地一致存档，未核验服务端。";
            event("restored",message);event("state",v.state());
        } catch(RuntimeException error){
            message="无法恢复，存档不一致或有待确认行动。";event("info",message);
        }
        log(message);render();
    }
    private void snapshot(){
        packageCheck=checkFiles();
        event(packageCheck.equals("包内文件摘要不一致")?"alert":"info",packageCheck);
        if(!blocked && intact()) event("state",v.state());
        log("手动复核 · "+packageCheck);render();
    }
    private static String post(String route,String value) throws IOException {
        HttpURLConnection c=(HttpURLConnection)new URL("http://127.0.0.1:8765/"+route).openConnection(Proxy.NO_PROXY);
        try {
            c.setInstanceFollowRedirects(false); c.setConnectTimeout(2500); c.setReadTimeout(3500); c.setDoOutput(true);
            c.setRequestProperty("Content-Type","text/plain; charset=utf-8");
            try(OutputStream out=c.getOutputStream()){out.write(value.getBytes(StandardCharsets.UTF_8));}
            if(c.getResponseCode()!=200) throw new IOException("HTTP "+c.getResponseCode());
            try(InputStream in=c.getInputStream()){
                StringBuilder s=new StringBuilder(); int ch;
                while((ch=in.read())!=-1){ if(s.length()>256) throw new IOException(); s.append((char)ch); }
                return s.toString();
            }
        } finally {c.disconnect();}
    }
    private void request(String route,String payload,Voyage next,String story){
        busy=true; render();
        new Thread(()->{
            try {
                String reply=post(route,payload);
                if(route.equals("start")){
                    if(!reply.matches("[0-9a-f]{32}")) throw new IOException("会话无效");
                    next.token=reply;
                } else if(!reply.equals(payload+"|"+next.state())) throw new IOException("服务端状态不一致");
                ui.post(()->{ if(isDestroyed()) return; busy=false; if(route.equals("start")) reset(next); else finishMove(next,story); });
            } catch(IOException error){
                ui.post(()->{
                    if(isDestroyed()) return;
                    busy=false;
                    boolean mismatch="服务端状态不一致".equals(error.getMessage());
                    boolean rejected="HTTP 409".equals(error.getMessage());
                    message="未确认结算 · "+(mismatch||rejected?error.getMessage():"检查服务连接和会话");
                    if(route.equals("play") && (mismatch || rejected)){
                        if(mismatch) event(next.seq,"alert",message);
                        event(next.seq,"blocked",message);
                    } else event("info",message);
                    log(message); render();
                });
            }
        }).start();
    }
    private void move(String action){
        if(busy || !intact()) return;
        int roll=new Random().nextInt(6);
        try {
            if(!pending.isEmpty()){
                String[] fields=pending.split("\\|"); action=fields[2]; roll=Integer.parseInt(fields[3]);
                if(!pending.equals(v.token+"|"+(v.seq+1)+"|"+action+"|"+roll)) throw new IllegalArgumentException();
            }
            Voyage next=Voyage.parse(v.save()); String story=next.play(action,roll);
            event(next.seq,"info","action="+action+" roll="+roll);
            if(!v.linked()) {finishMove(next,story);return;}
            pending=v.token+"|"+next.seq+"|"+action+"|"+roll; save();
            if(!blocked) request("play",pending,next,story); else render();
        } catch(RuntimeException e){
            blocked=true; message="结算校验失败，已暂停。";
            event(v.seq+1,"alert",e instanceof IllegalStateException?"伤害复算不一致":"行动或待结算数据无效");
            event(v.seq+1,"blocked",message); log(message); render();
        }
    }
    private void finishMove(Voyage next,String story){
        if(!intact()) return;
        boolean tick=next.energy==v.energy+1 && next.hp==v.hp && next.enemy==v.enemy && next.gold==v.gold && next.stage==v.stage && story.startsWith("潮息恢复");
        v=next; pending=""; if(!tick) message=story; save(); event("state",v.state()); log(story+"  ["+v.state()+"]"); render();
    }
    private void confirm(boolean linked){
        new AlertDialog.Builder(this).setTitle(linked?"启用本机服务端？":"重新出海？")
            .setMessage("成功后将替换当前航程，保留近期日志。"+(linked?"请先启动电脑端服务并连接 8765 端口。":""))
            .setNegativeButton("取消",null).setPositiveButton("开始",(d,i)->{if(!busy){if(linked) request("start","",new Voyage(),""); else reset(new Voyage());}}).show();
    }
    private LabApp lab(){return (LabApp)getApplication();}
    private void probe(int sample){
        lab().probe(sample,()->ui.post(()->{
            if(isDestroyed() || isFinishing()) return;
            log(lab().summary());
            event("info",lab().summary());
            if(page==4||page==5) render();
        }));
        render();
    }
    private void redrawJury(){
        body.removeAllViews();
        Jury jury=lab().jury;
        synchronized(jury){
            int passed=0,failed=0,local=0,external=0;
            for(Jury.Item i:jury.items){
                if(i.local())local++;
                if(i.status.equals(Jury.PASS))passed++;
                if(i.status.equals(Jury.FAIL))failed++;
                if(i.status.equals(Jury.EXTERNAL)&&!i.integrity())external++;
            }
            String summary="共 "+jury.items.size()+" 项    效果通过 "+passed+"    未通过 "+failed+"    待验证 "+(local-passed-failed)+"    需外证 "+external+"    完整性 "+(jury.items.size()-local-external);
            text(body,summary,16,TEAL).setTypeface(Typeface.DEFAULT_BOLD);
            Jury.Item a=jury.active;
            if(a!=null&&a.integrity()){
                text(body,Trial.names[a.rule]+"    /    "+a.name,17,AMBER);
                text(body,"初始    "+a.before+"    预期    "+Trial.rules[a.rule],16,WHITE);
                LinearLayout controls=new LinearLayout(this);body.addView(controls);
                button(controls,"正常对照",true,()->{jury.compare(false);redrawJury();});
                button(controls,"异常对照",true,()->{jury.compare(true);redrawJury();});
                button(controls,"恢复并返回",true,()->{jury.finish(false);redrawJury();});
                text(body,a.readings().isEmpty()?"等待选择样本":a.readings(),16,TEAL);
                text(body,"每次从初始值独立执行，保留每种样本最近一次结果。只核验隔离数据，不证明外部操作。",14,MUTED);
            }else if(a!=null){
                text(body,"验证中    "+a.name+"   /   "+a.source(),16,AMBER);
                text(body,a.task,16,WHITE);
                LinearLayout row=new LinearLayout(this);body.addView(row);
                button(row,"刷新观测",true,this::redrawJury);
                button(row,a.local()?"结束并判定":"结束记录",true,()->{jury.finish(false);redrawJury();});
                button(row,"取消本项",true,()->{jury.finish(true);redrawJury();});
                if(a.name.equals("android_network_control"))button(body,"正常 200 · 实验请求",!lab().testing(),()->probe(200));
                else if(!a.sdk())button(body,"打开交互与性能",true,()->LabControls.show(this));
                text(body,"开始前    "+a.before+"\n本项观测    "+a.after,15,WHITE);
                text(body,"可切换到实验页。返回裁判页后刷新观测，再结束本项。未结束的检验不计通过。",14,MUTED);
            }else if(!jury.items.isEmpty()){
                LinearLayout tools=new LinearLayout(this);body.addView(tools);
                button(tools,jury.round==0?"开始本轮":"重置本轮",true,()->{
                    if(jury.round==0){jury.reset();redrawJury();return;}
                    new AlertDialog.Builder(this).setTitle("开始新一轮？").setMessage("将清除本轮判定记录。已导出文件及航程不变。")
                        .setNegativeButton("取消",null).setPositiveButton("重置",(d,n)->{jury.reset();redrawJury();}).show();
                });
                button(tools,"筛选 · "+jury.filters.get(jury.filter),true,()->new AlertDialog.Builder(this).setTitle("按判定方式或工具组筛选")
                    .setItems(jury.filters.toArray(new String[0]),(d,n)->{jury.filter=n;redrawJury();}).show());
                button(tools,"导出 JSON",jury.round!=0,()->{jury.export();redrawJury();});
                LinearLayout special=new LinearLayout(this);body.addView(special);
                button(special,"七项完整性",true,()->{jury.filter=jury.filters.indexOf("完整性");redrawJury();});
                button(special,"批量双对照",true,()->{jury.pairs();redrawJury();});
                text(body,"点清单开始单项。批量双对照刷新七项的正常、异常样本。工具来源需外证，进程结束前请导出。",14,MUTED);
                if(!jury.message.isEmpty())text(body,jury.message,14,AMBER).setTextIsSelectable(true);
                String f=jury.filters.get(jury.filter);
                for(Jury.Item i:jury.items){
                    if(jury.filter!=0&&!f.equals(i.mode)&&!f.equals(i.group))continue;
                    String label=i.integrity()?Trial.names[i.rule]+"    /    "+i.name+"    ·    "+i.outcomes():i.name+"    /    "+i.group+"    ·    "+i.status;
                    button(body,label,true,()->juryDetail(jury,i));
                }
            }else text(body,jury.message,16,AMBER);
        }
        scroll.scrollTo(0,0);
    }
    private void juryDetail(Jury jury,Jury.Item i){
        AlertDialog.Builder box=new AlertDialog.Builder(this).setTitle(i.name+"  ·  "+i.status)
            .setMessage(i.task+"\n\n"+i.source()+"\n开始前    "+i.before+"\n本项观测    "+i.after+"\n"+i.reason)
            .setNegativeButton("返回",null);
        if(i.integrity())box.setTitle(Trial.names[i.rule]+" · 工具来源需外证").setMessage(i.task+"\n预期    "+Trial.rules[i.rule]+"\n"+i.readings()+"\n仅核验隔离样本，不影响航程。");
        box.setPositiveButton(i.start==0?"开始本项":"重新验证",(d,n)->{jury.begin(i);redrawJury();});
        box.show();
    }
    private void render(){
        lab().publish(v,page,blocked);
        stats.setText("生命 "+v.hp+"/60   潮息 "+v.energy+"/10   金币 "+v.gold+"\n潮刃 Lv."+v.level+"   药剂 "+v.potions+"   碎片 "+v.shards+"   ·   "+(v.linked()?"联机":"离线"));
        notice.setText(busy?"等待服务端确认…":message); body.removeAllViews();
        if(!pending.isEmpty()&&!busy&&!blocked) button(body,"重试未确认的行动",true,()->move("retry"));
        if(page==0 && blocked){
            text(body,"航程已暂停。请先到日志页导出记录，或前往船舱重开航程。",16,AMBER);
        } else if(page==0){
            text(body,"第 "+(v.stage+1)+" 幕    /    "+Voyage.ports[v.stage],23,TEAL).setTypeface(Typeface.DEFAULT_BOLD);
            text(body,Voyage.tales[v.stage],16,WHITE);
            if(v.stage==3){ text(body,"航程完成   ·   结算 "+v.seq+" 次",18,AMBER); button(body,"重新出海",!busy,()->confirm(false)); }
            else if(v.enemy>0){
                text(body,Voyage.foes[v.stage]+"   生命 "+v.enemy+" / "+(16+12*v.stage),19,AMBER);
                action("attack","挥刀   −1 潮息  ·  伤害 "+(5+v.level*2)+"–"+(10+v.level*2)); action("heal","饮药   +25 生命"); action("escape","撤回营地");
            } else {
                text(body,"本幕目标    收集两枚碎片，点亮航标",14,MUTED);
                if(v.shards>=2) action("advance",v.stage==2?"点燃灯塔，回家":"点亮航标，前往下一幕");
                action("explore","探入雾中   −2 潮息"); action("rest","扎营   +15 生命  ·  +4 潮息");
            }
            text(body,"前台每 5 秒恢复 1 点潮息。倒下后由船医救回，最多损失 8 金币。",13,MUTED);
        } else if(page==1){
            text(body,"船舱   /   行囊",22,TEAL); text(body,"潮刃每升一级增加 2 点伤害，最高 5 级。战斗时商店关闭。",15,WHITE);
            action("heal","饮用暖潮药   +25 生命"); action("buy","购买暖潮药   −8 金币"); action("upgrade","强化潮刃   −20 金币");
            text(body,"航程自动存档   ·   #"+v.seq,14,MUTED); button(body,"新开离线航程",!busy,()->confirm(false)); button(body,"新开本机联机航程",!busy,()->confirm(true));
        } else if(page==2){
            text(body,"演练室   /   独立样本",22,TEAL); text(body,"以下模拟不会改变航程。外部防护效果未验证。",15,AMBER);
            text(body,db.getString("trial","选择一项演练，结果将显示在这里。"),15,WHITE);
            for(int i=-1;i<7;i++) {final int id=i;button(body,i<0?"正常对照":Trial.names[i],true,()->{
                Trial t=new Trial(); t.play(id); String r=(id<0?"正常对照":Trial.names[id])+"\n"+t.report(); db.edit().putString("trial",r).apply(); event("simulation",r); log("模拟 · "+r); render(); scroll.scrollTo(0,0);
            });}
        } else if(page==5){
            redrawJury();
        } else if(page==4){
            button(body,"交互与性能",true,()->LabControls.show(this));
            text(body,lab().summary(),15,WHITE).setTextIsSelectable(true);
            button(body,"刷新读数",true,this::render);
            text(body,"本机网络对照 · POST 127.0.0.1:18765/probe · 仅发送实验计数",14,MUTED);
            LinearLayout row=new LinearLayout(this);body.addView(row);
            button(row,"正常 200",!lab().testing(),()->probe(200));
            button(row,"异常 503",!lab().testing(),()->probe(503));
            button(row,"读取超时",!lab().testing(),()->probe(0));
        } else {
            text(body,"航海日志   /   近期记录",21,TEAL); text(body,(NativeCombat.loaded()?"JNI 原生结算":"Java 回退结算")+"   ·   "+(blocked?"已暂停":"本地存档检查中"),14,AMBER);
            text(body,packageCheck,14,MUTED);
            text(body,"航程 #"+v.seq+"  ·  "+run,13,MUTED).setTextIsSelectable(true);
            text(body,eventError?"日志写入异常，记录可能不完整":"包含近期多个航程，最多约 1 MiB。模拟事件另行标记。",13,AMBER);
            button(body,"复核安装包与存档并记录",!busy,this::snapshot);
            if(allowRestore) button(body,"尝试恢复一致存档",!busy && pending.isEmpty(),this::restoreSnapshot);
            button(body,"导出事件 JSONL",true,this::exportEvents);
            String audit=db.getString("audit","");button(body,"复制近期记录",true,()->((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("航海日志",audit)));
            text(body,audit,14,WHITE).setTextIsSelectable(true);
        }
    }
    private final Runnable pulse=new Runnable(){public void run(){
        if(!active) return;
        if(!busy && pending.isEmpty() && intact() && v.can("tick")) move("tick");
        ui.postDelayed(this,5000);
    }};
    @Override protected void onResume(){super.onResume();active=true;ui.postDelayed(pulse,5000);}
    @Override protected void onPause(){active=false;ui.removeCallbacks(pulse);super.onPause();}
    @Override public void onCreate(Bundle state){
        super.onCreate(state); db=getSharedPreferences("voyage",MODE_PRIVATE); packageCheck=checkFiles();
        LinearLayout frame=column();frame.setBackgroundColor(0xff0d2029); int p=dp(16);frame.setPadding(p,p,p,p);
        frame.setOnApplyWindowInsetsListener((view,insets)->{view.setPadding(p,p+insets.getSystemWindowInsetTop(),p,p+insets.getSystemWindowInsetBottom());return insets;});
        text(frame,"雾 海 归 航    /    航标纪事",19,TEAL).setTypeface(Typeface.DEFAULT_BOLD);
        stats=text(frame,"",16,WHITE);notice=text(frame,"",14,AMBER);notice.setAccessibilityLiveRegion(1);
        LinearLayout nav=new LinearLayout(this);frame.addView(nav); String[] names={"航行","船舱","演练","日志","实验","裁判"};
        for(int i=0;i<names.length;i++){final int n=i;button(nav,names[i],true,()->{page=n;render();scroll.scrollTo(0,0);});}
        scroll=new ScrollView(this);body=column();scroll.addView(body);frame.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));setContentView(frame);
        if(!db.contains("save")) reset(new Voyage()); else {
            try {
                v=Voyage.parse(db.getString("save","")); pending=db.getString("pending",""); message=db.getString("message","");
                run=runFor(v,false);
                if(!db.contains("run")) db.edit().putString("run",run).apply();
                if(intact()) event("state",v.state());
            } catch(RuntimeException e){
                v=new Voyage();run=runFor(v,true);blocked=true;message="存档损坏，已暂停。可在船舱重新出海。";
                event("alert","存档解析失败，原航程无法确认"); event("blocked",message);log(message);
            }
            render();
        }
        String startup=packageCheck+(NativeCombat.loaded()?" · JNI":" · Java 回退");
        event(packageCheck.equals("包内文件摘要不一致")?"alert":"info",startup); log(startup);
    }
}
