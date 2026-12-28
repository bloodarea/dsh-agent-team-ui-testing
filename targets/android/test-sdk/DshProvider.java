package org.dsh.testing;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.pm.ApplicationInfo;
import android.database.Cursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Process;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import org.json.JSONArray;
import org.json.JSONObject;

/** Debug source set only. Each process owns a new instance identifier. */
public final class DshProvider extends ContentProvider {
    public interface Extension {
        JSONObject call(String action, JSONObject args) throws Exception;
    }
    private static final Map<String, Extension> extensions = new ConcurrentHashMap<>();
    private static final String instance = UUID.randomUUID().toString();
    private static final int encoding = Base64.NO_WRAP | Base64.NO_PADDING | Base64.URL_SAFE;
    private static volatile String adapter = "Android";

    public static void register(String group, Extension extension) {
        if (!group.matches("runtime|instrumentation|tree|resource|network")) throw new IllegalArgumentException();
        if (extensions.putIfAbsent(group, extension) != null) throw new IllegalStateException("Already registered");
    }
    public static void setAdapter(String name) { adapter = name; }

    @Override public boolean onCreate() { return true; }
    @Override public Bundle call(String method, String arg, Bundle extras) {
        if (Binder.getCallingUid() != 2000 || (getContext().getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) == 0)
            throw new SecurityException("Only adb shell on debug builds");
        if (!"dsh_v1".equals(method) || arg == null || arg.length() > 16384) throw new IllegalArgumentException();
        try {
            JSONObject request = new JSONObject(new String(Base64.decode(arg, encoding), StandardCharsets.UTF_8));
            String action = request.getString("action");
            JSONObject result;
            if ("capabilities".equals(action)) {
                result = new JSONObject().put("adapter", adapter).put("groups", new JSONArray(extensions.keySet()));
            } else {
                if (!instance.equals(request.optString("instanceId"))) return error("stale");
                String[] parts = action.split("\\.", 2);
                Extension ext = extensions.get(parts[0]);
                if (ext == null || parts.length != 2) return error("unavailable");
                result = ext.call(parts[1], request.getJSONObject("args"));
            }
            result.put("instanceId", instance).put("pid", Process.myPid()).put("packageName", getContext().getPackageName());
            byte[] bytes = result.toString().getBytes(StandardCharsets.UTF_8);
            if (bytes.length > 262144) return error("oversize");
            return encode(bytes);
        } catch (Exception failure) { return error("unavailable"); }
    }
    private static Bundle error(String code) {
        return encode(("{\"error\":\"" + code + "\"}").getBytes(StandardCharsets.UTF_8));
    }
    private static Bundle encode(byte[] bytes) {
        Bundle bundle = new Bundle();
        bundle.putString("dsh", Base64.encodeToString(bytes, encoding));
        return bundle;
    }
    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) { throw new UnsupportedOperationException(); }
    @Override public String getType(Uri uri) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String where, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String where, String[] args) { throw new UnsupportedOperationException(); }
}
