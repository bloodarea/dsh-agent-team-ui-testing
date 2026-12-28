package org.dsh.android.companion;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

public final class ShellBridge extends ContentProvider {
    private static final int SHELL_UID = 2000;
    private static final int TAP_DURATION_MS = 60;
    private static final int MIN_SWIPE_MS = 50;
    private static final int MAX_SWIPE_MS = 1500;
    private final Handler main = new Handler(Looper.getMainLooper());

    @Override public boolean onCreate() { return true; }

    @Override public Bundle call(String method, String arg, Bundle extras) {
        if (Binder.getCallingUid() != SHELL_UID) throw new SecurityException("ADB shell UID required");
        if (arg != null) return reply("invalid");
        if ("status".equals(method) && (extras == null || extras.isEmpty())) return await(this::describe);
        boolean needsText = "replace".equals(method) || "unicode".equals(method);
        if ("clear".equals(method) || "submit".equals(method) || needsText) {
            if (extras == null || extras.size() != (needsText ? 2 : 1)) return reply("invalid");
            return await(pending -> pending.finish(reply(ExperimentIme.edit(method, extras))));
        }
        if (!"tap".equals(method) && !"swipe".equals(method)) return reply("invalid");
        boolean tap = "tap".equals(method);
        if (extras == null || extras.size() != (tap ? 2 : 5)) return reply("invalid");
        Integer x1 = integer(extras, "x1");
        Integer y1 = integer(extras, "y1");
        Integer x2 = tap ? x1 : integer(extras, "x2");
        Integer y2 = tap ? y1 : integer(extras, "y2");
        Integer duration = tap ? Integer.valueOf(TAP_DURATION_MS) : integer(extras, "durationMs");
        if (x1 == null || y1 == null || x2 == null || y2 == null || duration == null
            || duration < MIN_SWIPE_MS || duration > MAX_SWIPE_MS || (!tap && x1.equals(x2) && y1.equals(y2))) {
            return reply("invalid");
        }
        return await(pending -> {
            ExperimentActivity activity = ExperimentActivity.current;
            Rect bounds = activity == null ? null : activity.activeGestureArea();
            if (bounds == null) {
                pending.finish(reply("not_foreground"));
            } else if (!bounds.contains(x1, y1) || !bounds.contains(x2, y2)) {
                pending.finish(reply("outside"));
            } else if (ExperimentGestures.connected == null) {
                pending.finish(reply("disabled"));
            } else {
                ExperimentGestures.connected.performGesture(x1, y1, x2, y2, duration,
                    outcome -> pending.finish(reply(outcome)));
            }
        });
    }

    private void describe(Pending pending) {
        Bundle state = reply("ready");
        state.putBoolean("assistantConnected", ExperimentGestures.connected != null);
        ExperimentActivity activity = ExperimentActivity.current;
        if (activity != null) activity.describe(state);
        pending.finish(state);
    }

    private Bundle await(java.util.function.Consumer<Pending> operation) {
        Pending pending = new Pending();
        Runnable task = () -> {
            if (pending.reply.get() != null) return;
            try {
                operation.accept(pending);
            } catch (RuntimeException failure) {
                pending.finish(reply("rejected"));
            }
        };
        if (!main.post(task)) return reply("rejected");
        try {
            pending.done.await(4, TimeUnit.SECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        }
        if (pending.finish(reply("timeout"))) main.removeCallbacks(task);
        return pending.reply.get();
    }

    private static Integer integer(Bundle extras, String key) {
        Object value = extras.get(key);
        return value instanceof Integer ? (Integer) value : null;
    }

    private static Bundle reply(String status) {
        Bundle reply = new Bundle();
        reply.putString("status", status);
        return reply;
    }

    private static final class Pending {
        final AtomicReference<Bundle> reply = new AtomicReference<>();
        final CountDownLatch done = new CountDownLatch(1);

        boolean finish(Bundle result) {
            if (!reply.compareAndSet(null, result)) return false;
            done.countDown();
            return true;
        }
    }

    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) {
        throw new UnsupportedOperationException();
    }

    @Override public String getType(Uri uri) { return null; }

    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }

    @Override public int delete(Uri uri, String selection, String[] args) { throw new UnsupportedOperationException(); }

    @Override public int update(Uri uri, ContentValues values, String selection, String[] args) {
        throw new UnsupportedOperationException();
    }
}
