package org.dsh.android.companion;

import android.inputmethodservice.InputMethodService;
import android.os.Bundle;
import android.util.Base64;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import java.nio.charset.StandardCharsets;

public final class ExperimentIme extends InputMethodService {
    private static ExperimentIme current;

    @Override public void onStartInput(EditorInfo info, boolean restarting) {
        super.onStartInput(info, restarting);
        current = this;
    }

    @Override public void onFinishInput() {
        if (current == this) current = null;
        super.onFinishInput();
    }

    @Override public void onDestroy() {
        if (current == this) current = null;
        super.onDestroy();
    }

    // Called on the main thread only by the shell-restricted provider. Never read editor contents.
    static String edit(String method, Bundle args) {
        if (current == null) return "disabled";
        EditorInfo info = current.getCurrentInputEditorInfo();
        InputConnection input = current.getCurrentInputConnection();
        if (info == null || input == null || info.packageName == null || !info.packageName.equals(args.getString("target"))) return "not_foreground";
        if ("submit".equals(method)) {
            int action = info.imeOptions & EditorInfo.IME_MASK_ACTION;
            if (action != EditorInfo.IME_ACTION_GO && action != EditorInfo.IME_ACTION_SEARCH &&
                action != EditorInfo.IME_ACTION_SEND && action != EditorInfo.IME_ACTION_DONE) return "rejected";
            return input.performEditorAction(action) ? "completed" : "rejected";
        }
        String value = "";
        if (!"clear".equals(method)) {
            String data = args.getString("data");
            if (data == null || data.length() > 2731) return "invalid";
            value = new String(Base64.decode(data, Base64.URL_SAFE | Base64.NO_WRAP), StandardCharsets.UTF_8);
            if (value.isEmpty() || value.codePointCount(0, value.length()) > 512) return "invalid";
        }
        input.beginBatchEdit();
        try {
            if (!"unicode".equals(method)) {
                if (!input.finishComposingText() || !input.performContextMenuAction(android.R.id.selectAll)) return "rejected";
            }
            return input.commitText(value, 1) ? "completed" : "rejected";
        } finally {
            input.endBatchEdit();
        }
    }
}
