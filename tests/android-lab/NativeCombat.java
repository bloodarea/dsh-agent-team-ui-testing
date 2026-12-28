package lab.offline.integrity;

/** The desktop rules test uses the same formula without an Android runtime. */
final class NativeCombat {
    private static final boolean LOADED = load();

    private NativeCombat() {}

    private static boolean load() {
        if (!"Dalvik".equals(System.getProperty("java.vm.name"))) return false;
        try {
            System.loadLibrary("combat");
            return strike(1, 0) == 7;
        } catch (UnsatisfiedLinkError error) {
            return false;
        }
    }

    private static native int strike(int level, int roll);

    static boolean loaded() { return LOADED; }

    static int damage(int level, int roll) {
        return LOADED ? strike(level, roll) : 5 + level * 2 + roll;
    }
}
