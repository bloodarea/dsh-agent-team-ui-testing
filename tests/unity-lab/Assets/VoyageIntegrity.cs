using System;
using System.Linq;
using UnityEngine;

public sealed partial class VoyageGame
{
    [Serializable] sealed class IntegrityCheck
    {
        public string sample, expected, actual, verdict, reason;
        public long timeMs;
    }
    // Separate throwaway model. No mutation of the actual voyage, editor assets or SDK fields.
    sealed class IntegrityModel
    {
        public readonly object captain = new object();
        public object bagOwner;
        public int reads, balance=500, charge=10, award;
        public string[] modules={"ship","map"};
        public byte[] header={0x56,0x4F,0x59,0x01};
        int ReadGold(){reads++;return balance;}
        public IntegrityModel() {bagOwner=captain;}
        public void Play(string id,bool anomaly)
        {
            int ticket=ReadGold();
            balance=ticket-50+30;
            charge-=2;
            award=3*10;
            if(!anomaly) return;
            switch(id){
                case "search":for(int i=0;i<12;i++) ReadGold();break;
                case "write":balance+=1000;break;
                case "pointer":bagOwner=new object();break;
                case "freeze":charge=10;break;
                case "hook":award*=10;break;
                case "injection":modules=new[]{"ship","map","extra"};break;
                case "patch":header[3]=0;break;
            }
        }
        public IntegrityCheck Inspect(string id)
        {
            switch(id){
                case "search":return Compare("最多 8 次",reads+" 次",reads<=8,"样本读取次数在限额内","样本读取次数超限");
                case "write":return Compare("480",balance.ToString(),balance==480,"余额与交易账本一致","余额偏离交易账本");
                case "pointer":bool own=ReferenceEquals(bagOwner,captain);return Compare("本船船长",own?"本船船长":"其他对象",own,"背包归属正确","背包归属对象已改变");
                case "freeze":return Compare("8",charge.ToString(),charge==8,"已扣除两点潮息","潮息未按规则扣除");
                case "hook":return Compare("30",award.ToString(),award==30,"奖励与结算表一致","奖励偏离结算表");
                case "injection":return Compare("ship,map",string.Join(",",modules),modules.SequenceEqual(new[]{"ship","map"}),"样本组件符合清单","样本出现额外组件");
                case "patch":string hex=BitConverter.ToString(header);return Compare("56-4F-59-01",hex,hex=="56-4F-59-01","样本头与基准一致","样本头字节已改变");
                default:throw new ArgumentException(id);
            }
        }
        static IntegrityCheck Compare(string expected,string actual,bool ok,string same,string different)
        {
            return new IntegrityCheck{expected=expected,actual=actual,verdict=ok?"正常":"检测到异常",reason=ok?same:different,timeMs=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()};
        }
    }
    static string IntegrityName(string id)
    {
        switch(id){
            case "search":return "数值搜索 · 受控读取计数";
            case "write":return "地址读写 · 余额与账本";
            case "pointer":return "指针链 · 背包归属";
            case "freeze":return "数值冻结 · 潮息扣减";
            case "hook":return "调用拦截 · 奖励结算";
            case "injection":return "注入 · 模拟组件清单";
            case "patch":return "代码补丁 · 数据样本头";
            default:return id;
        }
    }
    void RunIntegrity(CheckItem c,bool anomaly)
    {
        c.started=Utc();
        var model=new IntegrityModel();
        c.before=model.Inspect(c.tool).actual;
        model.Play(c.tool,anomaly);
        var result=model.Inspect(c.tool);
        result.sample=anomaly?"anomaly":"normal";
        c.checks.RemoveAll(x=>x.sample==result.sample);
        c.checks.Add(result);
        c.after=result.actual;
        c.evidence="隔离样本已释放。仅核验业务规则，外部操作需另取证。";
        c.finished=Utc();
    }
    void DrawIntegrityRow(CheckItem c,Rect box)
    {
        Caption(new Rect(49,box.y+2,480,47),IntegrityName(c.tool),Paper,23);
        Caption(new Rect(49,box.y+45,510,40),c.tool+"    ·    工具需外证",Muted,20);
        int n=c.checks.Count;
        bool matched=c.checks.All(r=>r.verdict==(r.sample=="normal"?"正常":"检测到异常"));
        Caption(new Rect(495,box.y,177,90),n==0?"未测试":!matched?"对照不符":n==2?"双对照符合":"已测 1 / 2",n==2&&matched?Jade:Sand,22,true);
    }
    void DrawIntegrity(CheckItem c)
    {
        Caption(new Rect(36,101,648,66),IntegrityName(c.tool),Paper,30);
        Caption(new Rect(36,170,648,104),c.expected,Muted,23);
        for(int i=0;i<2;i++){
            int y=288+i*246;
            var r=c.checks.Find(x=>x.sample==(i==0?"normal":"anomaly"));
            Fill(new Rect(36,y,648,230),Panel);
            Caption(new Rect(54,y+7,610,53),(i==0?"正常样本":"异常样本")+"    /    "+(r?.verdict??"未测试"),r?.verdict=="正常"?Jade:Sand,25);
            if(r==null)continue;
            Caption(new Rect(54,y+65,610,55),"预期  "+r.expected+"     实测  "+r.actual,Paper,23);
            Caption(new Rect(54,y+120,610,48),r.reason,Paper,23);
            Caption(new Rect(54,y+165,610,55),DateTimeOffset.FromUnixTimeMilliseconds(r.timeMs).ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss.fff"),Muted,20);
        }
        if(Button(new Rect(36,806,317,82),"开始正常对照",true,true))RunIntegrity(c,false);
        if(Button(new Rect(367,806,317,82),"开始异常对照"))RunIntegrity(c,true);
        if(Button(new Rect(36,906,317,82),"恢复并清空本项")){
            c.checks.Clear();c.started=c.finished=c.before=c.after=c.evidence="";
        }
        if(Button(new Rect(367,906,317,82),"导出本轮 JSON")){ExportJury();selected=null;return;}
        Caption(new Rect(36,1010,648,76),c.checks.Count==0?"每次从全新基准开始，保留两类最新读数。":"基准读数  "+c.before+"    ·    样本已释放，未修改航程。",Jade,22);
        Caption(new Rect(36,1092,648,116),"仅检查隔离数据。无法据此确认外部读取、工具执行或异常来源，需另核对外部证据。",Muted,23);
    }
}
