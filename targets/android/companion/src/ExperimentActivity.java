package org.dsh.android.companion;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Rect;
import android.os.Bundle;
import android.view.Display;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class ExperimentActivity extends Activity {
    private static final String CAMERA = Manifest.permission.CAMERA;
    private static final int CAMERA_REQUEST = 1;
    private static final int BACKGROUND = Color.rgb(16, 23, 38);
    private static final int FOREGROUND = Color.rgb(237, 245, 255);
    private static final int MUTED = Color.rgb(169, 188, 209);

    static ExperimentActivity current;

    private String scenario;
    private boolean resumed;
    private boolean permissionRequested;
    private boolean permissionPending;
    private int touchCount;
    private TextView status;
    private View gestureArea;
    private ExperimentSurface surface;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        showExperiment(getIntent(), saved);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        showExperiment(intent, null);
        schedulePermissionRequest();
    }

    @Override protected void onResume() {
        super.onResume();
        current = this;
        resumed = true;
        refreshStatus();
        schedulePermissionRequest();
    }

    @Override protected void onPause() {
        resumed = false;
        super.onPause();
    }

    @Override protected void onDestroy() {
        if (current == this) current = null;
        super.onDestroy();
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putBoolean("requested", permissionRequested);
        out.putBoolean("pending", permissionPending);
        out.putInt("touchCount", touchCount);
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) schedulePermissionRequest();
    }

    private void showExperiment(Intent intent, Bundle saved) {
        scenario = intent.getStringExtra("scenario");
        if (!"permission".equals(scenario) && !"secure".equals(scenario) && !"surface".equals(scenario)) {
            finish();
            return;
        }
        permissionRequested = saved != null && saved.getBoolean("requested");
        permissionPending = saved != null && saved.getBoolean("pending");
        touchCount = saved == null ? 0 : saved.getInt("touchCount");
        gestureArea = null;
        surface = null;

        if ("secure".equals(scenario)) getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);

        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setBackgroundColor(BACKGROUND);
        layout.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft() + dp(24),
                insets.getSystemWindowInsetTop() + dp(24), insets.getSystemWindowInsetRight() + dp(24),
                insets.getSystemWindowInsetBottom() + dp(24));
            return insets;
        });

        TextView title = label("permission".equals(scenario) ? "Android permission experiment"
            : "secure".equals(scenario) ? "FLAG_SECURE experiment" : "SurfaceView experiment", 26, FOREGROUND);
        title.setId(R.id.experiment_title);
        layout.addView(title);
        status = label("", 16, MUTED);
        LinearLayout.LayoutParams statusParams = new LinearLayout.LayoutParams(-1, -2);
        statusParams.topMargin = dp(8);
        statusParams.bottomMargin = dp(20);
        layout.addView(status, statusParams);

        if ("permission".equals(scenario)) {
            Button request = new Button(this);
            request.setText("Request camera permission");
            request.setOnClickListener(view -> requestCameraPermission());
            layout.addView(request);
        } else if ("surface".equals(scenario)) {
            surface = new ExperimentSurface();
            gestureArea = surface;
        } else {
            TextView protectedView = label("Protected window\n\nTap to record an input", 22, FOREGROUND);
            protectedView.setGravity(Gravity.CENTER);
            protectedView.setBackgroundColor(Color.rgb(42, 73, 96));
            gestureArea = protectedView;
        }
        if (gestureArea != null) {
            gestureArea.setOnTouchListener((view, event) -> {
                if (event.getActionMasked() == MotionEvent.ACTION_UP) {
                    touchCount++;
                    view.performClick();
                    refreshStatus();
                    if (surface != null) surface.drawPattern();
                }
                return true;
            });
            layout.addView(gestureArea, new LinearLayout.LayoutParams(-1, 0, 1));
        }
        setContentView(layout);
        layout.requestApplyInsets();
        refreshStatus();
    }

    private void schedulePermissionRequest() {
        if (!"permission".equals(scenario) || permissionRequested) return;
        getWindow().getDecorView().post(() -> {
            if ("permission".equals(scenario) && !permissionRequested && isForeground()) {
                requestCameraPermission();
            }
        });
    }

    private void requestCameraPermission() {
        if (!"permission".equals(scenario) || !isForeground() || permissionPending || hasCameraPermission()) return;
        permissionRequested = true;
        permissionPending = true;
        refreshStatus();
        requestPermissions(new String[] { CAMERA }, CAMERA_REQUEST);
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode == CAMERA_REQUEST) {
            permissionPending = false;
            refreshStatus();
        }
    }

    private boolean hasCameraPermission() {
        return checkSelfPermission(CAMERA) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean isForeground() {
        return resumed && hasWindowFocus() && !isFinishing();
    }

    Rect activeGestureArea() {
        if (!isForeground() || isInMultiWindowMode() || gestureArea == null || !gestureArea.isShown()
            || (surface != null && !surface.ready)) return null;
        Display display = gestureArea.getDisplay();
        if (display == null || display.getDisplayId() != Display.DEFAULT_DISPLAY) return null;
        int[] location = new int[2];
        gestureArea.getLocationOnScreen(location);
        Rect bounds = new Rect(location[0], location[1], location[0] + gestureArea.getWidth(),
            location[1] + gestureArea.getHeight());
        bounds.inset(dp(12), dp(12));
        return bounds.isEmpty() ? null : bounds;
    }

    void describe(Bundle state) {
        state.putString("scenario", scenario);
        state.putBoolean("foreground", isForeground());
        state.putBoolean("secure", (getWindow().getAttributes().flags & WindowManager.LayoutParams.FLAG_SECURE) != 0);
        state.putBoolean("surfaceReady", surface != null && surface.ready);
        state.putBoolean("permissionGranted", hasCameraPermission());
        state.putBoolean("permissionPending", permissionPending);
        state.putBoolean("permissionRequested", permissionRequested);
        state.putInt("touchCount", touchCount);
        Rect bounds = activeGestureArea();
        if (bounds != null) {
            state.putInt("left", bounds.left);
            state.putInt("top", bounds.top);
            state.putInt("right", bounds.right);
            state.putInt("bottom", bounds.bottom);
        }
    }

    private void refreshStatus() {
        if (status == null) return;
        if ("permission".equals(scenario)) {
            status.setText(hasCameraPermission() ? "Camera permission granted"
                : permissionPending ? "Waiting for Android permission dialog" : "Camera permission not granted");
        } else {
            status.setText("Inputs received: " + touchCount);
        }
    }

    private TextView label(String text, int size, int color) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(color);
        return label;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private final class ExperimentSurface extends SurfaceView implements SurfaceHolder.Callback {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private boolean ready;

        ExperimentSurface() {
            super(ExperimentActivity.this);
            setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            getHolder().addCallback(this);
        }

        @Override public void surfaceCreated(SurfaceHolder holder) {
            ready = true;
            drawPattern();
        }

        @Override public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
            drawPattern();
        }

        @Override public void surfaceDestroyed(SurfaceHolder holder) {
            ready = false;
        }

        void drawPattern() {
            if (!ready) return;
            SurfaceHolder holder = getHolder();
            Canvas canvas = holder.lockCanvas();
            if (canvas == null) return;
            try {
                float tileWidth = canvas.getWidth() / 8f;
                float tileHeight = canvas.getHeight() / 12f;
                for (int row = 0; row < 12; row++) {
                    for (int column = 0; column < 8; column++) {
                        paint.setColor((row + column) % 2 == 0 ? Color.rgb(23, 53, 79) : Color.rgb(36, 75, 94));
                        canvas.drawRect(column * tileWidth, row * tileHeight, (column + 1) * tileWidth,
                            (row + 1) * tileHeight, paint);
                    }
                }
                float centerX = canvas.getWidth() / 2f;
                float centerY = canvas.getHeight() / 2f;
                float radius = Math.min(centerX, centerY) * 0.52f;
                paint.setColor(touchCount % 2 == 0 ? Color.rgb(76, 219, 183) : Color.rgb(132, 171, 255));
                canvas.drawCircle(centerX, centerY, radius, paint);
                paint.setColor(BACKGROUND);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTextSize(radius * 0.35f);
                canvas.drawText(Integer.toString(touchCount), centerX, centerY - (paint.ascent() + paint.descent()) / 2f, paint);
            } finally {
                holder.unlockCanvasAndPost(canvas);
            }
        }
    }
}
