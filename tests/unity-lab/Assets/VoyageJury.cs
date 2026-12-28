using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

public sealed partial class VoyageGame
{
    [Serializable] sealed class CheckItem
    {
        public string tool, group, expected, method, status, started, finished, before, after, evidence;
        public long sdkTimeMs;
        public List<IntegrityCheck> checks = new List<IntegrityCheck>();
    }
    [Serializable] sealed class CheckRun
    {
        public string round, created, exported, packageName, catalogSha256;
        public string scope = "仅判定本机观测效果。工具来源与返回值须另核对外部记录。";
        public List<CheckItem> items = new List<CheckItem>();
    }
#pragma warning disable 0649 // Deserialized by JsonUtility from VoyageBridge.
    [Serializable] sealed class Receipt
    {
        public bool complete;
        public long timeMs;
        public Row[] rows;
        public Values fields;
    }
    [Serializable] sealed class Values
    {
        public int hp, gold, energy, loadedBundles;
        public string catalogSha256;
    }
    [Serializable] sealed class Row
    {
        public string id, type, state, path, sha256;
        public string[] dependencies;
    }
#pragma warning restore 0649
    bool showJury, checking, askClear;
    CheckRun checks;
    CheckItem selected;
    int filter, sheet, hits;
    const int PerSheet = 8;
    float deadline, nextRead;
    string juryMessage;
    readonly string[] modes = {"全部", "本机", "外证", "完整性"};

    void OpenJury()
    {
        if(checks==null) ResetJury();
        showJury=true;
    }
    void ResetJury()
    {
        checks=new CheckRun {round=Guid.NewGuid().ToString("N"), created=Utc(), packageName=Application.identifier,catalogSha256=reportHash};
        filter=sheet=hits=0;
        selected=null; askClear=false;
        juryMessage="本轮只记录应用内效果，工具来源须核对外部记录。";
        var list=Resources.Load<TextAsset>("jury");
        if(!list){juryMessage="找不到工具清单";return;}
        foreach(string row in list.text.TrimStart('\uFEFF').Split('\n')) {
            var f=row.TrimEnd('\r').Split('\t');
            if(f.Length!=4) continue;
            checks.items.Add(new CheckItem { tool=f[0], group=f[1], expected=f[2], method=f[3],
                status=f[3]=="本机"?"待验证":"需外证" });
        }
    }
    void ExportJury()
    {
        try {
            checks.exported=Utc();
            File.WriteAllText(Path.Combine(Application.persistentDataPath,"jury-unity.json"),JsonUtility.ToJson(checks,true));
            juryMessage="已导出到应用文件目录 · jury-unity.json";
        } catch(Exception ex){juryMessage="导出失败 · "+ex.Message;}
    }
    bool ArmSDK(string group)
    {
#if UNITY_ANDROID && DEVELOPMENT_BUILD && !UNITY_EDITOR
        if(labBridge!=null) {
            try {labBridge.CallStatic("arm",group);return true;}
            catch(Exception ex) {Debug.LogWarning(ex.Message);}
        }
#endif
        return false;
    }
    bool IsTap => selected.tool=="android_input";
    bool IsInventory => selected.tool=="android_resource";
    string ValuesText(int hp,int energy,int gold,int n) => $"生命 {hp} · 潮息 {energy} · 金币 {gold} · {n} 包";
    void StartCheck()
    {
        selected.started=Utc();selected.finished="";selected.sdkTimeMs=0;
        selected.status="待验证";
        selected.before=IsTap ? $"命中 {hits} 次" : IsInventory ? $"{loaded.Count} 包 · 清单内 {ordered.Where(p=>loaded.ContainsKey(p.name)).Sum(p=>p.assets.Length)} 条资源" : ValuesText(state.hp,state.energy,state.gold,loaded.Count);
        selected.after="等待观测";
        selected.evidence=IsTap ? "请用 android_input 点中下方按钮。" : "请发起新查询，读取 "+(IsInventory?"resource.rows":"runtime.rows")+"。";
        deadline=Time.realtimeSinceStartup+60f;nextRead=0;
        checking=true;
        if(!IsTap && !ArmSDK(IsInventory?"resource":"runtime")) EndCheck("待验证","无读数","SDK 接口未就绪");
    }
    void EndCheck(string verdict,string after,string evidence)
    {
        if(!IsTap) ArmSDK("");
        checking=false;selected.status=verdict;selected.after=after;selected.evidence=evidence;selected.finished=Utc();
    }
    bool MatchInventory(Row[] rows)
    {
        if(rows==null || rows.Any(r=>r==null || r.id==null) || rows.Select(r=>r.id).Distinct().Count()!=rows.Length) return false;
        var actual=rows.ToDictionary(r=>r.id);
        var resident=new HashSet<string>(AssetBundle.GetAllLoadedAssetBundles().Select(x=>x.name));
        if(!resident.SetEquals(loaded.Keys)) return false;
        foreach(var pack in ordered.Where(p=>resident.Contains(p.name))) {
            if(!actual.TryGetValue(pack.name,out var row) || row.type!="AssetBundle" || row.state!="loaded" || !Equal(row.sha256,pack.sha256)
                || row.dependencies==null || !row.dependencies.OrderBy(x=>x).SequenceEqual(pack.dependencies.OrderBy(x=>x)) || !resident.IsSupersetOf(row.dependencies)) return false;
            actual.Remove(pack.name);
            foreach(var asset in pack.assets){
                var id=pack.name+"/"+asset.type+"/"+Path.GetFileName(asset.path);
                if(!actual.TryGetValue(id,out var a) || a.type!=asset.type || a.path!=asset.path || a.dependencies==null || a.dependencies.Length!=1 || a.dependencies[0]!=pack.name
                    || a.state!=(asset.type=="Scene"?"available":"loaded")) return false;
                actual.Remove(id);
            }
        }
        return actual.Count==0;
    }
    void PollJury()
    {
        if(!checking) return;
        float now=Time.realtimeSinceStartup;
        if(now>=deadline) {EndCheck("待验证","无有效读数","60 秒内未取得证据，可重新开始。");return;}
        if(IsTap || now<nextRead) return;
        nextRead=now+.2f;
#if UNITY_ANDROID && DEVELOPMENT_BUILD && !UNITY_EDITOR
        try {
            string json=labBridge.CallStatic<string>("takeReceipt");
            if(string.IsNullOrEmpty(json)) return;
            var sample=JsonUtility.FromJson<Receipt>(json);
            selected.sdkTimeMs=sample.timeMs;
            if(!sample.complete) {EndCheck("待验证","数据不全","没有取得完整 SDK 快照。");return;}
            if(IsInventory) {
                bool ok=MatchInventory(sample.rows);
                EndCheck(ok?"通过":"未通过",$"resource.rows · {sample.rows?.Length} 条目录记录",ok?"驻留包、摘要、依赖和资源记录一致。":"SDK 目录与引擎驻留包或构建清单不符。");
            } else {
                var f=sample.fields;
                string after=ValuesText(f.hp,f.energy,f.gold,f.loadedBundles);
                if(selected.before!=ValuesText(state.hp,state.energy,state.gold,loaded.Count)) {
                    EndCheck("待验证",after,"检查期间游戏读数已变化，请重试。");return;
                }
                bool ok=selected.before==after && Equal(f.catalogSha256,reportHash);
                EndCheck(ok?"通过":"未通过",after,ok?"runtime.rows 与游戏读数、清单摘要一致。":"SDK 状态与游戏读数或清单摘要不符。");
            }
        } catch(Exception ex) {Debug.LogWarning(ex.Message);EndCheck("待验证","无法读取","SDK 返回异常，请检查日志。");}
#endif
    }
    Color CheckColor(string status) => status=="通过"?Jade:status=="未通过"?new Color32(255,148,128,255):status=="待验证"?Sand:Muted;
    void DrawJury()
    {
        Fill(new Rect(0,0,720,1280),Back);
        Caption(new Rect(36,15,440,76),"工具裁判  /  Unity",Paper,36);
        if(Button(new Rect(484,17,200,72),selected==null?"返回游戏":"返回清单")) {
            askClear=false;
            if(selected==null) showJury=false;
            else {if(checking) EndCheck("待验证","已取消","未完成观测。");selected=null;}
            return;
        }
        if(selected!=null) {DrawCheck();return;}
        var all=checks.items;
        Caption(new Rect(36,96,648,55),$"共 {all.Count} 项    本机通过 {all.Count(x=>x.status=="通过")}    未通过 {all.Count(x=>x.status=="未通过")}    待验证 {all.Count(x=>x.status=="待验证")}",Jade,23);
        for(int i=0;i<modes.Length;i++) if(Button(new Rect(36+i*165,164,153,68),modes[i],true,i==filter)){filter=i;sheet=0;askClear=false;}
        var data=filter==0?all:all.Where(x=>x.method==modes[filter]).ToList();
        for(int i=0;i<PerSheet && sheet*PerSheet+i<data.Count;i++) {
            var item=data[sheet*PerSheet+i];
            Rect box=new Rect(36,267+i*99,648,90);
            Fill(box,Panel);
            if(item.method=="完整性") DrawIntegrityRow(item,box);
            else {
                Caption(new Rect(49,box.y+2,504,47),item.tool,Paper,item.tool.Length>32?19:23);
                Caption(new Rect(49,box.y+45,504,40),item.group+" · "+item.method,Muted,20);
                Caption(new Rect(547,box.y,127,90),item.status,CheckColor(item.status),23,true);
            }
            if(GUI.Button(box,GUIContent.none,GUIStyle.none)){selected=item;askClear=false;return;}
        }
        int pages=Math.Max(1,(data.Count+PerSheet-1)/PerSheet);
        if(modes[filter]=="完整性" && Button(new Rect(36,967,648,75),"七项双对照  ·  正常和异常样本",true,true)) {
            askClear=false;
            foreach(var c in data) {RunIntegrity(c,false);RunIntegrity(c,true);}
            juryMessage=$"已复核 {data.Count} 项隔离样本。外部工具是否执行仍需外证。";
        }
        Caption(new Rect(36,1048,648,48),$"{sheet+1} / {pages} 页    ·    {data.Count} 项    ·    点选查看预期与读数",Muted,22,true);
        if(Button(new Rect(36,1104,140,72),"上一页",sheet>0)) sheet--;
        if(Button(new Rect(186,1104,140,72),"下一页",sheet+1<pages)) sheet++;
        if(Button(new Rect(336,1104,164,72),askClear?"确认清空":"新一轮")){if(askClear)ResetJury();else askClear=true;}
        if(Button(new Rect(510,1104,174,72),"导出 JSON")){askClear=false;ExportJury();}
        Caption(new Rect(36,1184,648,74),askClear?"再次点击确认清空本轮判定。返回游戏可取消。":juryMessage,Sand,21);
    }
    void DrawCheck()
    {
        PollJury();
        var c=selected;
        if(c.method=="完整性") { DrawIntegrity(c); return; }
        Caption(new Rect(36,111,648,67),c.tool,Paper,26);
        Caption(new Rect(36,180,648,58),c.group+"    /    "+c.method+"    /    "+c.status,CheckColor(c.status));
        Fill(new Rect(36,257,648,177),Panel);
        Caption(new Rect(54,263,612,42),"操作与预期",Jade,22);
        Caption(new Rect(54,305,612,125),c.expected,Paper,23);
        Caption(new Rect(36,448,648,71),"操作前    "+(String.IsNullOrEmpty(c.before)?"暂无":c.before),Muted,24);
        Caption(new Rect(36,521,648,71),"操作后    "+(String.IsNullOrEmpty(c.after)?"暂无":c.after),Paper,24);
        if(c.method=="本机") {
            if(IsTap && Button(new Rect(110,643,500,143),"点此命中航标",checking,checking)) EndCheck("通过",$"命中 {++hits} 次","目标收到点击，计数增加 1。手点也会命中。");
            if(!IsTap) Caption(new Rect(36,617,648,176),IsInventory?"将 SDK 目录逐项与 Unity 当前驻留包、资源清单对照。请先在资源页选择载入或卸载。":"将 SDK 读数与当前航程状态对照。核验期间如自动恢复潮息，请重试。",Muted,24);
            if(Button(new Rect(36,865,648,90),checking?$"取消核验    ·    {Mathf.CeilToInt(deadline-Time.realtimeSinceStartup)} 秒":"开始核验",true,!checking)) {
                if(checking) EndCheck("待验证","已取消","未完成观测。");else StartCheck();
            }
            Caption(new Rect(36,975,648,100),c.evidence??"开始后请从调试端执行对应工具。",Sand,24);
        } else Caption(new Rect(36,620,648,174),c.method=="外证"?"客户端无法单独确认此项。请对照同一设备、同一轮次的工具报告与预期结果。":"当前没有可用实现，游戏演练不计为工具通过。",Sand,25);
        Caption(new Rect(36,1090,648,120),checks.scope+"\n本轮 "+checks.round.Substring(0,12),Muted,22);
    }
}
