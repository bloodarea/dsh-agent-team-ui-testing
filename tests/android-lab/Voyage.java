package lab.offline.integrity;

final class Voyage {
    static final String[] ports = {"沉钟渡", "盐骨礁", "无灯城", "归航"};
    static final String[] foes = {"锈甲蟹", "潮骨猎手", "守夜巨像"};
    static final String[] tales = {
        "钟楼沉在潮下。你从一艘空船上醒来，掌心攥着半张海图。沿着钟声，寻回两枚航标碎片。",
        "第一盏灯亮了。船穿过盐柱，岩壁刻着失踪船员的名字。礁石间，有人正用你的声音唱歌。",
        "黑城只剩一座灯塔。塔顶那团火等了整整一百年，最后两枚碎片能让它重新照见故乡。",
        "三盏灯依次亮起。雾后传来百船的汽笛声。你把那半张海图留在渡口，走进了清晨。"};
    int gold=30, hp=60, energy=10, potions=2, level=1, stage, enemy, shards, seq;
    String token="-";
    String state() { return gold+"|"+hp+"|"+energy+"|"+potions+"|"+level+"|"+stage+"|"+enemy+"|"+shards; }
    String save() { return token+"|"+seq+"|"+state(); }
    static Voyage parse(String s) {
        String[] a=s.split("\\|",-1);
        if(a.length!=10 || !a[0].matches("-|[a-f0-9]{32}")) throw new IllegalArgumentException();
        Voyage v=new Voyage(); v.token=a[0]; v.seq=Integer.parseInt(a[1]);
        v.gold=Integer.parseInt(a[2]); v.hp=Integer.parseInt(a[3]); v.energy=Integer.parseInt(a[4]);
        v.potions=Integer.parseInt(a[5]); v.level=Integer.parseInt(a[6]); v.stage=Integer.parseInt(a[7]);
        v.enemy=Integer.parseInt(a[8]); v.shards=Integer.parseInt(a[9]);
        if(v.gold<0 || v.hp<1 || v.hp>60 || v.energy<0 || v.energy>10 || v.potions<0 || v.level<1 || v.level>5 || v.stage<0 || v.stage>3 || v.enemy<0 || v.enemy>40 || v.shards<0 || v.seq<0 || (v.stage==3 && v.enemy!=0)) throw new IllegalArgumentException();
        return v;
    }
    boolean linked() { return !token.equals("-"); }
    boolean can(String a) {
        if(stage==3) return false;
        switch(a) {
            case "tick": return energy<10;
            case "heal": return potions>0 && hp<60;
            case "attack": return enemy>0 && energy>0;
            case "escape": return enemy>0;
            case "explore": return enemy==0 && energy>=2;
            case "rest": return enemy==0 && (energy<10 || hp<60);
            case "buy": return enemy==0 && gold>=8;
            case "upgrade": return enemy==0 && level<5 && gold>=20;
            case "advance": return enemy==0 && shards>=2;
            default: return false;
        }
    }
    String play(String a,int roll) {
        if(!can(a) || roll<0 || roll>5) throw new IllegalArgumentException(a);
        seq++;
        switch(a) {
            case "tick": energy++; return "潮息恢复 1 点。";
            case "heal": potions--; hp=Math.min(60,hp+25); return "饮下暖潮药，生命恢复至 "+hp+"。";
            case "buy": gold-=8; potions++; return "用 8 枚金币换得一瓶暖潮药。";
            case "upgrade": gold-=20; level++; return "匠人为刀刃镀银。潮刃升至 "+level+" 级。";
            case "rest": hp=Math.min(60,hp+15); energy=Math.min(10,energy+4); return "在背风处生火。生命与潮息有所恢复。";
            case "advance": shards-=2; stage++; return "点燃航标，驶向「"+ports[stage]+"」。";
            case "explore": energy-=2; enemy=16+12*stage; return "水面裂开，"+foes[stage]+"拦住去路。";
            case "escape": enemy=0; return "抛下烟弹，退回营地。下次遭遇将重新开始。";
            case "attack":
                int damage=NativeCombat.damage(level,roll);
                if(damage!=5+2*level+roll) throw new IllegalStateException("伤害复算不一致");
                energy--; enemy=Math.max(0,enemy-damage);
                if(enemy==0) { int pay=12+6*stage; gold+=pay; shards++; return "最后一击造成 "+damage+" 点伤害。获得 "+pay+" 金币和 1 枚碎片。"; }
                int loss=8+2*stage-roll; hp-=loss;
                if(hp<=0) { int fee=Math.min(8,gold); gold-=fee; hp=60; energy=10; enemy=0; return "船医把你救回营地，收取 "+fee+" 金币。"; }
                return "你斩出 "+damage+" 点伤害，对手反击造成 "+loss+" 点伤害。";
            default: throw new IllegalArgumentException();
        }
    }
}
