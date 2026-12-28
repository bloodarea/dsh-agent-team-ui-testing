package lab.offline.integrity;

import org.dsh.testing.DshProvider;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** One explicit case at a time. Never infer which host sent a touch or an SDK request. */
final class Jury {
    static final String PASS="通过", FAIL="未通过", WAIT="待验证", EXTERNAL="需外证";
    static final class Item {
        final String name,group,task,mode;
        String status,before,after,reason;
        long start,end;
        int step,baseline;
        final Trial.Reading[] checks=new Trial.Reading[2];
        final int rule;
        Item(String[] cols){name=cols[0];group=cols[1];task=cols[2];mode=cols[3];rule=Trial.ids.indexOf(name);clear();}
        void clear(){
            status=local()?WAIT:EXTERNAL;
            Arrays.fill(checks,null);
            before=after="—"; reason=""; start=end=step=0;
        }
        boolean local(){return mode.equals("本机");}
        boolean integrity(){return mode.equals("完整性");}
        String outcomes(){
            return "正常样本 · "+(checks[0]==null?"未测":checks[0].verdict)+"    异常样本 · "+(checks[1]==null?"未测":checks[1].verdict);
        }
        String readings(){
            StringBuilder s=new StringBuilder();
            for(int k=0;k<2;k++){
                Trial.Reading r=checks[k];if(r==null)continue;
                s.append(k==0?"正常样本":"异常样本").append(" · ").append(r.verdict).append(" · ")
                    .append(new java.text.SimpleDateFormat("HH:mm:ss.SSS",Locale.ROOT).format(new Date(r.timeMs)))
                    .append("\n实测 ").append(r.actual).append("    ").append(r.reason).append('\n');
            }
            return s.toString().trim();
        }
        JSONArray exportChecks() throws JSONException {
            JSONArray data=new JSONArray();
            for(int k=0;k<2;k++){
                Trial.Reading r=checks[k];if(r==null)continue;
                data.put(new JSONObject().put("sample",k==0?"normal":"anomaly").put("expected",r.expected)
                    .put("actual",r.actual).put("verdict",r.verdict).put("reason",r.reason).put("timeMs",r.timeMs));
            }
            return data;
        }
        boolean sdk(){return name.equals("android_runtime")||name.equals("android_instrumentation")||name.equals("android_network_control");}
        String source(){return !local()?"需核对外部证据":sdk()?"核对 SDK 效果 · 调用方需外证":"仅判应用效果 · 输入来源需外证";}
    }
    final ArrayList<Item> items=new ArrayList<>();
    final ArrayList<String> filters=new ArrayList<>(Arrays.asList("全部","本机","外证","完整性"));
    Item active;
    int filter;
    long round;
    String message="";
    private int epoch;
    private final Map<String,String> readings=new HashMap<>();
    private final LabApp app;
    Jury(LabApp app){
        this.app=app;
        HashSet<String> names=new HashSet<>();
        try(BufferedReader reader=new BufferedReader(new InputStreamReader(app.getAssets().open("jury.tsv"),StandardCharsets.UTF_8))){
            String line;
            while((line=reader.readLine())!=null){
                if(line.trim().isEmpty())continue;
                String[] c=line.replace("\ufeff","").split("\t",-1);
                if(c.length!=4 || !names.add(c[0]) || !Arrays.asList("本机","外证","完整性").contains(c[3])
                    || c[3].equals("完整性")!=Trial.ids.contains(c[0]))throw new IOException("格式错误");
                items.add(new Item(c));
                if(!filters.contains(c[1]))filters.add(c[1]);
            }
            if(!names.containsAll(Trial.ids))throw new IOException("缺少完整性项");
        }catch(IOException error){items.clear();message="裁判清单读取失败 · "+error.getMessage();}
    }
    synchronized void reset(){
        for(Item i:items)i.clear();
        active=null;epoch++;round=System.currentTimeMillis();filter=0;
        message="已开始新一轮。重置只清判定记录，SDK 状态须单独恢复。";
    }
    private String read(Item i){
        switch(i.name){
            case "android_runtime":return "lab.count = "+app.count();
            case "android_instrumentation":return "voyage.render "+(app.pointOn()?"已启用":"已关闭");
            case "android_network_control":return app.summary();
            default:return readings.getOrDefault(i.name,"暂无观测");
        }
    }
    synchronized void begin(Item i){
        if(active!=null)return;
        if(round==0)reset();
        if(i.integrity()){
            active=i;epoch++;message="";
            if(i.start==0)i.start=System.currentTimeMillis();
            i.end=0;i.before=new Trial().value(i.rule);
            return;
        }
        if(i.name.equals("android_runtime")&&app.count()==42){message="请先恢复 lab.count 至非 42 的初始值";return;}
        if(i.name.equals("android_instrumentation")&&app.pointOn()){message="请先关闭 voyage.render";return;}
        if(i.name.equals("android_network_control")&&app.testing()){message="请等待上一次网络请求结束";return;}
        i.clear();epoch++;active=i;i.before=read(i);i.baseline=app.count();i.start=System.currentTimeMillis();message="";
    }
    synchronized void compare(boolean anomaly){
        Item i=active;if(i==null||!i.integrity())return;
        // Each check owns its own isolated copy. Never retain or modify gameplay state.
        Trial state=new Trial();state.play(anomaly?i.rule:-1);
        i.checks[anomaly?1:0]=new Trial.Reading(state,i.rule);
        i.after=i.readings();i.reason="仅核对隔离样本，无法确认外部操作或来源。";
    }
    synchronized void pairs(){
        if(active!=null)return;
        int total=0,alerts=0;
        for(Item i:items)if(i.integrity()){
            i.clear();begin(i);compare(false);compare(true);finish(false);
            for(Trial.Reading r:i.checks){total++;if(r.verdict.equals("检测到异常"))alerts++;}
        }
        filter=filters.indexOf("完整性");
        message="已恢复隔离环境    正常 "+(total-alerts)+"    检测到异常 "+alerts+"    外部操作仍需独立证据。";
    }
    synchronized void finish(boolean cancel){
        if(active==null)return;
        Item i=active;
        if(i.integrity()){
            i.end=System.currentTimeMillis();message="已恢复隔离环境 · "+i.outcomes();
        }else if(cancel){i.clear();message="已取消本项。请自行还原未结束的测试操作。";}
        else {
            i.end=System.currentTimeMillis();
            if(i.after.equals("—"))i.after=read(i);
            if(i.local()){
                boolean ok=i.step==100;
                if(i.name.equals("android_runtime"))ok &= app.count()==i.baseline;
                if(i.name.equals("android_instrumentation"))ok &= !app.pointOn();
                i.status=ok?PASS:FAIL;
                i.reason=ok?"达到本项预期。"+i.source():"未观察到完整预期，请核对步骤、时间和恢复状态。";
            } else i.reason="应用只提供对照读数。请比对工具输出及本轮时间。";
            message=i.name+" · "+i.status+" · "+i.reason;
        }
        active=null;epoch++;
    }
    private void add(Item item,String text){
        String line="+"+Math.max(0,System.currentTimeMillis()-item.start)+" ms  "+text;
        String value=item.after.equals("—")?line:item.after+"\n"+line;
        item.after=value.length()>720?"…"+value.substring(value.length()-700):value;
    }
    synchronized void observe(String name,String text,boolean ok){
        readings.put(name,text);
        if(active==null||!active.name.equals(name))return;
        add(active,text);
        if(active.local())active.step=ok?100:0;
    }
    synchronized void renderPoint(){
        if(active!=null&&active.name.equals("android_instrumentation")&&active.step==1){
            add(active,"收到 voyage.render 事件");active.step=2;
        }
    }
    synchronized int ticket(){return epoch;}
    synchronized void network(int ticket,int sample,String outcome,String trace){
        if(active==null||ticket!=epoch||!active.name.startsWith("android_network"))return;
        add(active,"样本 "+sample+" · "+outcome+" · "+trace);
        if(!active.name.equals("android_network_control")||sample!=200)return;
        if(active.step==1 && outcome.equals("模拟离线"))active.step=2;
        else if(active.step==3 && outcome.startsWith("HTTP 200 · 回显 "))active.step=100;
        else active.step=0;
    }
    DshProvider.Extension watch(String group,DshProvider.Extension delegate){
        return (action,args)->{
            int ticket=ticket();
            JSONObject result=delegate.call(action,args);
            if(!result.has("error"))record(ticket,group,action,args,result);
            return result;
        };
    }
    private synchronized void record(int stamp,String group,String action,JSONObject args,JSONObject response){
        Item i=active;
        if(stamp!=epoch||i==null)return;
        String id=args.optString("id");
        if(i.name.equals("android_runtime")&&group.equals("runtime")&&action.equals("rows")&&i.step==1){
            JSONArray rows=response.optJSONArray("rows");
            if(rows!=null)for(int r=0;r<rows.length();r++){
                JSONObject row=rows.optJSONObject(r);
                if(row!=null && row.optString("id").equals("lab.count") && row.optInt("value")==42){i.step=2;add(i,"SDK 复读 42");break;}
            }
        }else if(i.name.equals("android_runtime")&&group.equals("runtime")&&id.equals("lab.count")){
            if(action.equals("set")){
                add(i,"SDK 写入 "+app.count());i.step=app.count()==42?1:0;
            }else if(action.equals("restore")&&response.optBoolean("restored")){
                add(i,"SDK 恢复 "+app.count());i.step=i.step==2&&app.count()==i.baseline?100:0;
            }
        }else if(i.name.equals("android_instrumentation")&&group.equals("instrumentation")&&id.equals("voyage.render")){
            if(action.equals("attach")&&app.pointOn()){add(i,"SDK 启用 voyage.render");i.step=1;}
            if(action.equals("detach")&&response.optBoolean("restored")){add(i,"SDK 关闭 voyage.render");i.step=i.step==2&&!app.pointOn()?100:0;}
        }else if(i.name.equals("android_network_control")&&group.equals("network")&&action.equals("control")){
            String mode=response.optString("mode");add(i,"SDK 规则 "+mode);
            if(mode.equals("offline")&&args.optString("method").equals("POST"))i.step=1;
            else if(mode.equals("normal")&&i.step==2)i.step=3;
            else i.step=0;
        }
    }
    synchronized void export(){
        try{
            File dir=app.getExternalFilesDir(null);
            if(dir==null)throw new IOException("外部目录不可用");
            File file=new File(dir,"jury-"+round+".json");
            JSONArray rows=new JSONArray();
            for(Item i:items)rows.put(new JSONObject().put("tool",i.name).put("group",i.group).put("expected",i.task)
                .put("mode",i.mode).put("startMs",i.start).put("endMs",i.end).put("active",i==active)
                .put("before",i.before).put("after",i.after).put("effect",i.status).put("reason",i.reason)
                .put("checks",i.exportChecks()).put("toolSourceVerified",false));
            JSONObject report=new JSONObject().put("package",app.getPackageName()).put("roundMs",round)
                .put("exportMs",System.currentTimeMillis()).put("items",rows);
            try(OutputStream out=new FileOutputStream(file)){out.write(report.toString(2).getBytes(StandardCharsets.UTF_8));}
            message="已导出 "+file.getAbsolutePath();
        }catch(IOException|JSONException failure){message="导出失败 · "+failure.getMessage();}
    }
}
