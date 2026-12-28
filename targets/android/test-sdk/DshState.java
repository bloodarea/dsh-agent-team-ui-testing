package org.dsh.testing;

import java.util.ArrayDeque;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

/** Register thread-safe, non-persistent debug values. Only explicitly registered keys are addressable. */
public final class DshState implements DshProvider.Extension {
    public interface Reader { Object get() throws Exception; }
    public interface Field extends Reader { void set(Object value) throws Exception; }
    public interface Catalog { JSONArray rows() throws Exception; }
    public interface Preview { String dataUri(String id) throws Exception; }
    private static final ScheduledExecutorService timer = Executors.newSingleThreadScheduledExecutor();
    private static final int ttl = 60000;
    private final String group;
    private final Catalog catalog;
    private final Preview preview;
    private final Map<String, Reader> fields = new LinkedHashMap<>();
    private final Map<String, Change> pending = new LinkedHashMap<>();
    private final ArrayDeque<JSONObject> events = new ArrayDeque<>();
    private long seq, droppedThrough;
    private int eventBytes;

    public DshState(String group) { this(group, null, null); }
    public DshState(String group, Catalog catalog, Preview preview) {
        if (!group.matches("runtime|instrumentation|resource|tree")) throw new IllegalArgumentException();
        if ((catalog != null) != group.matches("resource|tree")) throw new IllegalArgumentException();
        this.group = group;
        this.catalog = catalog;
        this.preview = preview;
    }
    public synchronized DshState add(String id, Reader reader) {
        if (catalog != null || id.isEmpty() || id.length() > 128 || fields.containsKey(id)) throw new IllegalArgumentException();
        fields.put(id, reader);
        return this;
    }
    public synchronized void event(String id, JSONObject payload) {
        try {
            JSONObject record = new JSONObject(payload.toString()).put("id", id).put("seq", seq + 1).put("timeMs", System.currentTimeMillis());
            int size = record.toString().length() * 3;
            if (size > 65536) throw new IllegalArgumentException("Event too large");
            events.add(record);
            seq++;
            eventBytes += size;
            while (events.size() > 256 || eventBytes > 220000) {
                JSONObject evicted = events.removeFirst();
                eventBytes -= evicted.toString().length() * 3;
                droppedThrough = evicted.getLong("seq");
            }
        } catch (Exception e) { throw new IllegalArgumentException(e); }
    }
    private static final class Change {
        final Field field;
        final String token;
        final Object original, expected;
        Change(Field field, String token, Object original, Object expected) {
            this.field = field; this.token = token; this.original = original; this.expected = expected;
        }
    }
    private static boolean equal(Object a, Object b) {
        if (a instanceof Number && b instanceof Number)
            return Double.compare(((Number)a).doubleValue(), ((Number)b).doubleValue()) == 0;
        return Objects.equals(a, b);
    }
    private static JSONObject conflict() throws Exception { return new JSONObject().put("error", "conflict"); }
    private synchronized JSONObject restore(String id, String token) throws Exception {
        Change c = pending.get(id);
        if (c == null || !c.token.equals(token)) return conflict();
        Object current = c.field.get();
        if (!equal(current, c.expected) && !equal(current, c.original)) {
            pending.remove(id); // Never overwrite changes made by app code after the test write.
            return conflict();
        }
        if (!equal(current, c.original)) c.field.set(c.original);
        if (!equal(c.field.get(), c.original)) return conflict();
        pending.remove(id);
        return new JSONObject().put("restored", true).put("value", c.original);
    }
    private synchronized JSONObject apply(String id, String token, Object value) throws Exception {
        if (!(fields.get(id) instanceof Field) || pending.containsKey(id) || token.isEmpty()) return conflict();
        Field field = (Field)fields.get(id);
        Object original = field.get();
        if (!(value instanceof String && original instanceof String || value instanceof Number && original instanceof Number
                || value instanceof Boolean && original instanceof Boolean)) throw new IllegalArgumentException();
        Change c = new Change(field, token, original, value);
        pending.put(id, c);
        timer.schedule(() -> {
            synchronized (this) {
                if (pending.get(id) != c) return;
                try { event(id, restore(id, token)); }
                catch (Exception e) { event("restore-failed:" + id, new JSONObject()); }
            }
        }, ttl, TimeUnit.MILLISECONDS);
        try {
            field.set(value);
            Object actual = field.get();
            if (!equal(value, actual)) throw new IllegalStateException();
            return new JSONObject().put("value", actual).put("ttlMs", ttl);
        } catch (Exception failure) {
            field.set(original);
            if (equal(field.get(), original)) pending.remove(id);
            throw failure;
        }
    }
    private synchronized JSONArray fields() throws Exception {
        JSONArray result = new JSONArray();
        for (Map.Entry<String, Reader> entry : fields.entrySet()) {
            Object value = entry.getValue().get();
            result.put(new JSONObject().put("id", entry.getKey()).put("value", value == null ? JSONObject.NULL : value)
                .put("type", value == null ? "null" : value.getClass().getSimpleName()).put("writable", entry.getValue() instanceof Field));
        }
        return result;
    }
    private static JSONObject threads() throws Exception {
        JSONArray result = new JSONArray();
        boolean complete = true;
        for (Map.Entry<Thread, StackTraceElement[]> e : Thread.getAllStackTraces().entrySet()) {
            if (result.length() >= 48) { complete = false; break; }
            Thread t = e.getKey();
            JSONArray stack = new JSONArray();
            for (StackTraceElement frame : e.getValue()) {
                if (stack.length() >= 24) { complete = false; break; }
                stack.put(frame.toString());
            }
            result.put(new JSONObject().put("id", String.valueOf(t.getId())).put("name", t.getName())
                .put("state", t.getState().name()).put("stack", stack));
        }
        return new JSONObject().put("rows", result).put("complete", complete);
    }
    @Override public JSONObject call(String action, JSONObject args) throws Exception {
        if (action.equals("rows")) return new JSONObject().put("rows", catalog == null ? fields() : catalog.rows()).put("complete", true);
        if (group.equals("runtime") && action.equals("threads")) return threads();
        if (group.equals("resource") && action.equals("preview") && preview != null)
            return new JSONObject().put("preview", preview.dataUri(args.getString("id")));
        if (action.equals("events")) {
            synchronized (this) { return new JSONObject().put("events", new JSONArray(events)).put("droppedThrough", droppedThrough); }
        }
        String id = args.getString("id"), token = args.getString("token");
        if (group.equals("runtime") && action.equals("set")) return apply(id, token, args.get("value"));
        if (group.equals("instrumentation") && action.equals("attach")) return apply(id, token, true);
        if (group.equals("runtime") && action.equals("restore") || group.equals("instrumentation") && action.equals("detach"))
            return restore(id, token);
        throw new IllegalArgumentException();
    }
}
