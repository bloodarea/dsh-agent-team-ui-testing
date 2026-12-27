package org.dsh.android.companion;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.view.accessibility.AccessibilityEvent;

import java.util.function.Consumer;

public final class ExperimentGestures extends AccessibilityService {
    static ExperimentGestures connected;
    private boolean busy;

    @Override protected void onServiceConnected() {
        super.onServiceConnected();
        connected = this;
    }

    @Override public void onDestroy() {
        if (connected == this) connected = null;
        super.onDestroy();
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent event) {}

    @Override public void onInterrupt() {}

    void performGesture(int x1, int y1, int x2, int y2, int duration, Consumer<String> result) {
        if (busy) {
            result.accept("busy");
            return;
        }
        Path path = new Path();
        path.moveTo(x1, y1);
        if (x1 != x2 || y1 != y2) path.lineTo(x2, y2);
        GestureDescription gesture = new GestureDescription.Builder()
            .addStroke(new GestureDescription.StrokeDescription(path, 0, duration))
            .build();
        busy = true;
        boolean accepted = false;
        try {
            accepted = dispatchGesture(gesture, new GestureResultCallback() {
                @Override public void onCompleted(GestureDescription description) {
                    busy = false;
                    result.accept("completed");
                }

                @Override public void onCancelled(GestureDescription description) {
                    busy = false;
                    result.accept("cancelled");
                }
            }, null);
        } finally {
            if (!accepted) {
                busy = false;
                result.accept("rejected");
            }
        }
    }
}
