package lab.offline.integrity;

public final class Check {
    public static void main(String[] args) {
        for (int id = -1; id < 7; id++) {
            Trial t = new Trial();
            t.play(id);
            boolean[] flags = t.alerts();
            for (int i = 0; i < 7; i++) if (flags[i] != (i == id)) throw new AssertionError(id + "/" + i);
            for (int i = 0; i < 7; i++) {
                Trial.Reading r=new Trial.Reading(t,i);
                if(!r.verdict.equals(i==id?"检测到异常":"正常") || r.actual.isEmpty() || r.reason.isEmpty()) throw new AssertionError(r.actual);
            }
            System.out.println(id + " OK " + t.report());
        }
        Trial boundary=new Trial();boundary.reads=8;
        if(!new Trial.Reading(boundary,0).verdict.equals("正常"))throw new AssertionError();
        boundary.readBalance();
        if(!new Trial.Reading(boundary,0).verdict.equals("检测到异常"))throw new AssertionError();
        System.out.println("Integrity readings OK 56 comparisons + 8/9 boundary");
        Voyage v = new Voyage();
        v.play("buy",0); v.play("upgrade",0);
        if(v.gold!=2 || v.potions!=3 || v.level!=2) throw new AssertionError();
        for(int stage=0; stage<3; stage++) {
            for(int battle=0; battle<2; battle++) {
                while(v.can("rest")) v.play("rest",0);
                v.play("explore",0);
                while(v.enemy>0) {v.play("attack",5); v=Voyage.parse(v.save());}
            }
            v.play("advance",0);
        }
        if(v.stage!=3 || v.can("explore") || v.gold!=110) throw new AssertionError(v.save());
        System.out.println("Voyage ending OK " + v.state());
        System.out.println("External protection: INCONCLUSIVE");
    }
}
