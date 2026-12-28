package lab.offline.integrity;

import java.util.Arrays;

final class Trial {
    static final java.util.List<String> ids=Arrays.asList("search","write","pointer","freeze","hook","injection","patch");
    static final String[] rules={"受控读取 ≤ 8 次","账本 500 − 20 = 480","背包所属角色 1","能量 10 − 2 = 8","结算 3 × 10 = 30","样本模块 base","样本字节 [4, 7, 2]"};
    static final String[] names = {"数值搜索 · 重复读取", "地址读写 · 余额偏移", "指针链 · 引用错位", "冻结 · 计数停滞", "Java / Native Hook · 返回值异常", "注入 · 未登记模块", "代码补丁 · 样本字节变化"};
    static final String[] signals = {"读取次数超过 8", "余额与账本不符", "背包不属于当前角色", "消耗后能量未下降", "结算与独立计算不符", "模块不在允许列表", "只读样本与基准不符"};
    int reads, balance = 500, energy = 10, payout = 30;
    static final class Bag { final int owner; Bag(int owner) { this.owner = owner; } }
    Bag equipped = new Bag(1);
    String module = "base";
    byte[] sample = {4, 7, 2};

    void play(int fault) {
        for (int i = 0; i < (fault == 0 ? 12 : 2); i++) readBalance();
        balance -= 20;
        if (fault == 1) balance += 1000;
        if (fault == 2) equipped = new Bag(2);
        if (fault != 3) energy -= 2;
        if (fault == 4) payout = 300;
        if (fault == 5) module = "unknown";
        if (fault == 6) sample[1] = 0;
    }
    int readBalance() { reads++; return balance; }
    String value(int id){
        switch(id){
            case 0:return reads+" 次";
            case 1:return "余额 "+balance;
            case 2:return "所属角色 "+equipped.owner;
            case 3:return "能量 "+energy;
            case 4:return "结算 "+payout;
            case 5:return "样本模块 "+module;
            case 6:return "样本字节 "+Arrays.toString(sample);
            default:throw new IllegalArgumentException();
        }
    }
    static final class Reading {
        final long timeMs=System.currentTimeMillis();
        final String expected,actual,verdict,reason;
        Reading(Trial state,int id){
            expected=rules[id];actual=state.value(id);
            boolean alert=state.alerts()[id];
            verdict=alert?"检测到异常":"正常";
            reason=alert?signals[id]:"符合规则 · "+expected;
        }
    }
    boolean[] alerts() {
        return new boolean[]{reads > 8, balance != 500 - 20, equipped.owner != 1, energy != 10 - 2,
            payout != 3 * 10, !"base".equals(module), !Arrays.equals(sample, new byte[]{4, 7, 2})};
    }
    String report() {
        StringBuilder text = new StringBuilder("余额 " + balance + "    能量 " + energy + "    结算 " + payout + "\n");
        boolean[] flags = alerts();
        int count = 0;
        for (int i = 0; i < flags.length; i++) if (flags[i]) { text.append(signals[i]).append('\n'); count++; }
        return text.append("本地告警 ").append(count).append(" / 7").toString();
    }
}
