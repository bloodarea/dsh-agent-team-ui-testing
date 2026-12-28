package lab.offline.integrity;

import android.app.Activity;
import android.app.Dialog;
import android.os.SystemClock;
import android.text.Editable;
import android.text.InputFilter;
import android.text.TextWatcher;
import android.view.*;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;
import java.util.Locale;

/** Each dialog owns its test state. It never writes the voyage or its event log. */
final class LabControls {
    private static final int FULL = ViewGroup.LayoutParams.MATCH_PARENT;
    private static final int WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    private static final int MIB = 1024 * 1024;
    private final Activity host;
    private final Jury jury;
    private final Dialog dialog;
    private final ViewFlipper pages;
    private final TextView memory, timing;
    private final ProgressBar progress;
    private final Choreographer clock = Choreographer.getInstance();
    private byte[][] blocks;
    private int taps, drags, holds, multi, moves, fingers;
    private float startX, startY, maxTravel, initialSpan, spanDelta;
    private int frame, maxGap, stalls, run;
    private long previous;
    private Button normal, slow;
    private boolean delayed, running;

    static void show(Activity activity) {
        if (!activity.isFinishing() && !activity.isDestroyed()) new LabControls(activity);
    }

    private LabControls(Activity activity) {
        host = activity;
        jury = ((LabApp)activity.getApplication()).jury;
        dialog = new Dialog(host, android.R.style.Theme_Material_NoActionBar) {
            @Override protected void onStop() {
                release();
                super.onStop();
            }
        };
        dialog.setOwnerActivity(host);
        LinearLayout root = column();
        root.setBackgroundColor(0xff0d2029);
        int p = dp(8);
        root.setPadding(p,p,p,p);
        LinearLayout top = new LinearLayout(host);
        top.addView(label("雾海归航  /  原生测试"), new LinearLayout.LayoutParams(0, WRAP, 1));
        top.addView(button("关闭", v -> dialog.dismiss()));
        root.addView(top);
        pages = new ViewFlipper(host);
        LinearLayout tabs = new LinearLayout(host);
        String[] titles = {"输入", "列表", "手势", "性能"};
        for (int i = 0; i < titles.length; i++) {
            final int index = i;
            tabs.addView(button(titles[i], v -> {
                if (pages.getDisplayedChild() == index) return;
                InputMethodManager ime = host.getSystemService(InputMethodManager.class);
                if (ime != null) ime.hideSoftInputFromWindow(v.getWindowToken(), 0);
                if (pages.getDisplayedChild() == 3) release();
                pages.setDisplayedChild(index);
            }), new LinearLayout.LayoutParams(0, WRAP, 1));
        }
        root.addView(tabs);
        root.addView(pages, new LinearLayout.LayoutParams(FULL, 0, 1));
        addInput();
        addList();
        addGestures();
        LinearLayout perf = scrollPage();
        memory = label("");
        perf.addView(memory);
        perf.addView(pair(button("分配 8 MiB", v -> allocate()), button("释放内存", v -> free())));
        free();
        timing = label("每轮 60 个帧间隔。迟滞组每 10 帧暂停 64 ms，共 6 次。");
        progress = new ProgressBar(host, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(60);
        normal = button("正常帧", v -> start(false));
        slow = button("迟滞帧", v -> start(true));
        perf.addView(pair(normal, slow));
        perf.addView(progress, FULL, dp(16));
        perf.addView(timing);
        perf.addView(label("切页或关闭时停止采样并解除数组引用。实际回收时机由系统决定。"));
        dialog.setContentView(root);
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE
                | WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        View owner = host.getWindow().getDecorView();
        View.OnAttachStateChangeListener lifecycle = new View.OnAttachStateChangeListener() {
            @Override public void onViewAttachedToWindow(View view) {}
            @Override public void onViewDetachedFromWindow(View view) { dialog.dismiss(); }
        };
        dialog.setOnDismissListener(d -> owner.removeOnAttachStateChangeListener(lifecycle));
        dialog.show();
        owner.addOnAttachStateChangeListener(lifecycle);
    }

    private int dp(int n) { return Math.round(n * host.getResources().getDisplayMetrics().density); }
    private LinearLayout column() {
        LinearLayout out = new LinearLayout(host);
        out.setOrientation(LinearLayout.VERTICAL);
        return out;
    }
    private LinearLayout scrollPage() {
        ScrollView scroll = new ScrollView(host);
        LinearLayout body = column();
        scroll.addView(body, FULL, WRAP);
        pages.addView(scroll, FULL, FULL);
        return body;
    }
    private TextView label(String s) {
        TextView out = new TextView(host);
        out.setTextColor(0xff9ee4d9);
        out.setTextSize(15);
        out.setText(s);
        out.setPadding(dp(4), dp(6), dp(4), dp(6));
        return out;
    }
    private Button button(String title, View.OnClickListener listener) {
        Button out = new Button(host);
        out.setText(title);
        out.setAllCaps(false);
        out.setOnClickListener(listener);
        return out;
    }
    private LinearLayout pair(Button a, Button b) {
        LinearLayout row = new LinearLayout(host);
        row.addView(a, new LinearLayout.LayoutParams(0, WRAP, 1));
        row.addView(b, new LinearLayout.LayoutParams(0, WRAP, 1));
        return row;
    }
    private void addInput() {
        LinearLayout body = scrollPage();
        EditText input = new EditText(host);
        input.setHint("输入中文、英文或符号");
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(128)});
        input.setSingleLine(true);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        TextView echo = label("回显（0 个码点）");
        input.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            public void onTextChanged(CharSequence s, int start, int before, int count) {}
            public void afterTextChanged(Editable s) {
                echo.setText("回显（" + Character.codePointCount(s,0,s.length()) + " 个码点）\n" + s);
                boolean match="海A7🌊".contentEquals(s);
                String reading=Character.codePointCount(s,0,s.length())+" 个码点 · "+(match?"对照文本一致":"与对照不符");
                jury.observe("android_type",reading,match);
                jury.observe("android_ime",reading,match);
            }
        });
        body.addView(input);
        body.addView(echo);
        body.addView(button("清空输入", v -> input.setText("")));
        body.addView(label("对照文本  海A7🌊  共 4 个码点。仅使用测试文本。"));
    }
    private void addList() {
        LinearLayout body = column();
        TextView state = label("尚未选择航标");
        ListView list = new ListView(host);
        String[] items = new String[120];
        for (int i = 0; i < items.length; i++) items[i] = String.format(Locale.ROOT, "航标 %03d", i+1);
        list.setAdapter(new ArrayAdapter<String>(host, android.R.layout.simple_list_item_1, items));
        list.setOnItemClickListener((parent, view, position, id) -> {
            state.setText("已选 " + items[position] + " / 120");
            jury.observe("android_tap",items[position],position==0);
        });
        list.setOnScrollListener(new AbsListView.OnScrollListener(){
            int first=-1;
            public void onScrollStateChanged(AbsListView view,int state){}
            public void onScroll(AbsListView view,int pos,int visible,int total){
                if(visible==0 || first==pos)return;
                if(first>=0)jury.observe("android_scroll","首个可见航标 "+(first+1)+" → "+(pos+1),pos>first);
                first=pos;
            }
        });
        body.addView(state);
        body.addView(list, new LinearLayout.LayoutParams(FULL, 0, 1));
        pages.addView(body, FULL, FULL);
    }
    private void addGestures() {
        LinearLayout body = column();
        TextView pad = label("在此轻触、长按、拖动或双指缩放");
        pad.setGravity(Gravity.CENTER);
        pad.setBackgroundColor(0xff1d5056);
        int slop = ViewConfiguration.get(host).getScaledTouchSlop();
        pad.setOnTouchListener((view, e) -> {
            int action = e.getActionMasked();
            if (action == MotionEvent.ACTION_DOWN) {
                fingers = 1;
                moves = 0;
                startX = e.getX(); startY = e.getY();
                initialSpan = spanDelta = maxTravel = 0;
            }
            if (action == MotionEvent.ACTION_CANCEL) {
                pad.setText("本次手势已取消，未计入");
                return true;
            }
            fingers = Math.max(fingers, e.getPointerCount());
            if (action == MotionEvent.ACTION_MOVE) moves++;
            maxTravel = Math.max(maxTravel, (float)Math.hypot(e.getX()-startX, e.getY()-startY));
            if (e.getPointerCount() == 2) {
                float span = (float)Math.hypot(e.getX(1)-e.getX(), e.getY(1)-e.getY());
                if (action == MotionEvent.ACTION_POINTER_DOWN) initialSpan = span;
                spanDelta = span - initialSpan;
            }
            if (action == MotionEvent.ACTION_UP) {
                long duration = e.getEventTime() - e.getDownTime();
                if (fingers >= 2) multi++;
                else if (maxTravel > slop) drags++;
                else if (duration >= ViewConfiguration.getLongPressTimeout()) holds++;
                else { taps++; view.performClick(); }
                String gesture=fingers+" 指 · "+duration+" ms · 位移 "+Math.round(maxTravel)+" px · 指距变化 "+Math.round(spanDelta)+" px";
                jury.observe("android_input",gesture,fingers==1&&maxTravel<=slop&&duration<ViewConfiguration.getLongPressTimeout());
                jury.observe("android_gesture",gesture,fingers==2&&Math.abs(spanDelta)>slop);
                pad.setText("轻触 " + taps + "  长按 " + holds + "  拖动 " + drags + "  多指 " + multi
                        + "\n最近 " + fingers + " 指  " + duration + " ms  移动事件 " + moves
                        + "\n最大位移 " + Math.round(maxTravel) + " px  指距变化 " + Math.round(spanDelta) + " px");
            }
            return true;
        });
        body.addView(pad, new LinearLayout.LayoutParams(FULL, 0, 1));
        body.addView(button("清零手势计数", v -> {
            taps = holds = drags = multi = 0;
            pad.setText("轻触 0  长按 0  拖动 0  多指 0");
        }));
        pages.addView(body, FULL, FULL);
    }

    private void allocate() {
        if (blocks != null) return;
        Runtime runtime = Runtime.getRuntime();
        if (runtime.maxMemory() - (runtime.totalMemory() - runtime.freeMemory()) < 16L * MIB) {
            memory.setText("堆余量不足，跳过分配。持有 0 MiB");
            return;
        }
        try {
            blocks = new byte[8][MIB];
            for (byte[] chunk : blocks) java.util.Arrays.fill(chunk, (byte)0x5a);
            memoryEvidence("已持有 8 MiB 数组");
            memory.setText("持有 8 MiB · 8 个数组，共 8388608 字节。重复点击不累加");
        } catch (OutOfMemoryError unavailable) {
            blocks = null;
            memory.setText("分配失败，持有 0 MiB");
        }
    }
    private void free() {
        if(blocks!=null)memoryEvidence("解除 8 MiB 数组引用，未核对实际回收");
        blocks = null;
        memory.setText("持有 0 MiB · 仅统计测试数组的数据长度");
    }
    private void memoryEvidence(String text){
        for(String name:new String[]{"session","analyze","compare","snapshot"})jury.observe("android_memory_"+name,text,false);
        jury.observe("android_performance",text,false);
    }
    private void start(boolean delay) {
        if (running) return;
        run++;
        running = true;
        delayed = delay;
        normal.setEnabled(false); slow.setEnabled(false);
        frame = maxGap = stalls = 0;
        previous = 0;
        progress.setProgress(0);
        timing.setText("第 " + run + " 轮 · " + (delayed ? "迟滞" : "正常") + "采样中");
        clock.postFrameCallback(callback);
    }
    private final Choreographer.FrameCallback callback = new Choreographer.FrameCallback() {
        @Override public void doFrame(long nanos) {
            if (!running) return;
            if (previous != 0) {
                int ms = Math.round((nanos - previous) / 1000000f);
                maxGap = Math.max(ms, maxGap);
                progress.setProgress(++frame);
            }
            previous = nanos;
            if (frame == 60) {
                String readout="60 帧间隔 · 主动暂停 "+stalls+" 次 · 最大 "+maxGap+" ms";
                jury.observe("android_performance",readout,false);
                jury.observe("android_frame_stats",readout,false);
                running = false;
                normal.setEnabled(true); slow.setEnabled(true);
                timing.setText("第 " + run + " 轮完成 · 60 个间隔 · 主动暂停 " + stalls
                        + " 次\n最大帧回调间隔 " + maxGap + " ms");
                return;
            }
            if (delayed && frame % 10 == 0) {
                stalls++;
                SystemClock.sleep(64);
            }
            clock.postFrameCallback(this);
        }
    };
    private void release() {
        free();
        if (running) {
            running = false;
            clock.removeFrameCallback(callback);
            normal.setEnabled(true); slow.setEnabled(true);
            timing.setText("第 " + run + " 轮中止 · 已采集 " + frame + " 个间隔");
        }
    }
}
