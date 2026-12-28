package org.dsh.testing;

import android.os.SystemClock;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.IOException;
import java.net.SocketTimeoutException;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;

/** Register only in debug builds. Wrap selected JSON calls on a worker thread. */
public final class DshNetwork implements DshProvider.Extension {
    public interface Transport { Result send() throws IOException; }
    public static final class Result {
        public final int status;
        public final JSONObject body;
        public final long contentLength;
        public Result(int status, JSONObject body, long contentLength) {
            this.status = status;
            this.body = body;
            this.contentLength = contentLength;
        }
    }
    private static final int CAPACITY = 128;
    private static final long MAX_SESSION_MS = 15 * 60_000L;
    private final Set<String> routes = new HashSet<>();
    private final ArrayDeque<JSONObject> events = new ArrayDeque<>();
    private String sessionId;
    private boolean active;
    private long seq, sessionEnd, ruleEnd;
    private String mode = "normal", method, route;
    private int delayMs, status;

    /** Pass static absolute templates, never concrete identifiers, query strings or credentials. */
    public DshNetwork(String... templates) {
        for (String template : templates) {
            if (template.length() > 512 || !template.matches("https?://[a-z0-9.:-]{1,128}/[A-Za-z0-9_./:-]*"))
                throw new IllegalArgumentException("Invalid HTTP route template");
            routes.add(template);
        }
    }

    private void expire() {
        long now = SystemClock.elapsedRealtime();
        if (now >= sessionEnd) active = false;
        if (!active || now >= ruleEnd) mode = "normal";
    }

    @Override public synchronized JSONObject call(String action, JSONObject args) throws Exception {
        expire();
        String id = args.getString("sessionId");
        if ("start".equals(action)) {
            if (active || id.length() != 36) throw new IllegalStateException("busy or invalid session");
            sessionId = id;
            events.clear();
            seq = 0;
            active = true;
            sessionEnd = SystemClock.elapsedRealtime() + MAX_SESSION_MS;
        } else if (!id.equals(sessionId)) {
            throw new IllegalStateException("expired session");
        } else if ("control".equals(action)) {
            if (!active) throw new IllegalStateException("stopped");
            String next = args.getString("mode");
            if (!"normal".equals(next)) {
                int ttl = args.getInt("ttlMs");
                int delay = args.optInt("delayMs", 0), code = args.optInt("status", 0);
                String target = args.getString("route"), verb = args.getString("method");
                if (!routes.contains(target) || !verb.matches("GET|POST|HEAD|PUT|DELETE|PATCH|OPTIONS")
                    || !next.matches("offline|delay|mock") || ttl < 1000 || ttl > 60000
                    || ("delay".equals(next) && (delay < 1 || delay > 10000))
                    || ("mock".equals(next) && (code < 200 || code > 599)))
                    throw new IllegalArgumentException("invalid rule");
                method = verb;
                route = target;
                delayMs = delay;
                status = code;
                ruleEnd = SystemClock.elapsedRealtime() + ttl;
            }
            mode = next;
        } else if ("stop".equals(action)) {
            active = false;
            mode = "normal";
        } else if (!"read".equals(action)) {
            throw new IllegalArgumentException("unknown operation");
        }
        JSONArray rows = new JSONArray();
        long after = args.optLong("afterSeq", 0);
        for (JSONObject event : events) if (event.getLong("seq") > after) rows.put(event);
        return new JSONObject().put("sessionId", sessionId).put("active", active).put("mode", mode)
            .put("now", System.currentTimeMillis()).put("lastSeq", seq).put("events", rows);
    }

    private static JSONObject part(JSONObject input, long length) throws JSONException {
        JSONObject headers = new JSONObject(), body = new JSONObject();
        if (length >= 0) headers.put("content-length", length);
        if (input != null) {
            headers.put("content-type", "application/json");
            for (String key : new String[]{"count", "total", "status", "code", "ok", "success"}) {
                Object value = input.opt(key);
                if (value instanceof Boolean || (value instanceof Integer && (Integer)value >= -1000000 && (Integer)value <= 1000000))
                    body.put(key, value);
            }
        }
        return new JSONObject().put("headers", headers).put("body", body);
    }

    /** Pass traceId from the app tracing SDK. An omitted ID permits time proximity only. */
    public Result execute(String verb, String template, String traceId, JSONObject request, Transport transport) throws IOException {
        String id, applied;
        int delay, code;
        synchronized (this) {
            expire();
            id = active && routes.contains(template) && verb.matches("GET|POST|HEAD|PUT|DELETE|PATCH|OPTIONS") ? sessionId : null;
            applied = template.equals(route) && verb.equals(method) ? mode : "normal";
            delay = delayMs;
            code = status;
        }
        if (id == null) return transport.send();
        long at = System.currentTimeMillis(), start = SystemClock.elapsedRealtime();
        Result result = null;
        String error = null;
        try {
            if ("offline".equals(applied)) throw new IOException("DSH offline simulation");
            if ("delay".equals(applied)) Thread.sleep(delay);
            result = "mock".equals(applied) ? new Result(code, new JSONObject(), 2) : transport.send();
            return result;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            error = "cancelled";
            throw new IOException(e);
        } catch (IOException e) {
            error = "offline".equals(applied) ? "offline" : e instanceof SocketTimeoutException ? "timeout" : "transport";
            throw e;
        } finally {
            synchronized (this) {
                expire();
                if (active && id.equals(sessionId)) {
                    try {
                        JSONObject row = new JSONObject().put("seq", seq + 1).put("at", at).put("url", template)
                            .put("method", verb).put("mode", applied).put("error", error)
                            .put("durationMs", SystemClock.elapsedRealtime() - start)
                            .put("status", result != null && result.status >= 100 && result.status <= 599 ? (Object)result.status : JSONObject.NULL)
                            .put("request", part(request, -1))
                            .put("response", result == null ? null : part(result.body, result.contentLength));
                        if (traceId != null && traceId.matches("[0-9a-fA-F]{32}")) row.put("traceId", traceId);
                        if (events.size() == CAPACITY) events.removeFirst();
                        events.addLast(row);
                        seq++;
                    } catch (JSONException ignored) {
                        // A diagnostic failure must not alter the transport result.
                    }
                }
            }
        }
    }
}
