/* Freestanding JNI entry: the two opaque JNI handles are never dereferenced.
 * Android's jint is a 32-bit signed int on all four target ABIs. */
_Static_assert(sizeof(int) == 4, "JNI requires a 32-bit int");

__attribute__((visibility("default")))
int Java_lab_offline_integrity_NativeCombat_strike(void *env, void *type, int level, int roll) {
    (void)env;
    (void)type;
    return (int)(5u + 2u * (unsigned)level + (unsigned)roll);
}
