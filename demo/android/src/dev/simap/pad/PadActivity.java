/*
 * 정답지 — demo/PadApp.swift와 같은 시나리오.
 * 화면: 계산기, 버튼판, 긴 목록 탭 + 설정 대화상자.
 * 버튼: 계산기 21, 버튼판 53, 긴 목록 122, 설정 6 = 202개.
 * 탭 3개와 Stepper 버튼 2개 제외. 활성 200, 비활성 2(내보내기, 저장).
 * 버튼 ID 있음 123, 없음 79. 칸 48개(A1~H6), 목록 60줄.
 * ID: score_button, score_label, goal_reached, danger_count, display,
 * calc_clear, op_div, op_mul, op_sub, op_add, calc_equals,
 * icon_star, icon_settings, icon_count, pressed_count, last_pressed, pad_clear,
 * cell_A1~cell_H6, list_total, row_1_plus~row_60_plus,
 * row_1_value~row_60_value, bottom_button, bottom_count,
 * switch_sound, size_stepper, level_slider, level_label, apply_sound,
 * apply_count, save_disabled, delete_all, ask_permission, sheet_close. 그 외 ID 없음.
 * 종료: score_button 10번 → goal_reached(목표 달성).
 * 칸은 중복 클릭해도 개수 유지. 적용 3개는 독립 카운터.
 * delete_all은 누르지 않는다. 위험 횟수만 SharedPreferences로 보존.
 * iOS와 차이: resource-id는 dev.simap.pad:id/이름, 하이픈 대신 밑줄.
 * 기본 위젯, ListView, 두 버튼 Stepper를 사용한다.
 */
package dev.simap.pad;

import android.app.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.util.*;

public class PadActivity extends Activity {

    LinearLayout screenContent;
    int score,
        iconTapCount,
        bottomTapCount,
        sizeValue = 5,
        levelValue = 3;
    int[] rowValues = new int[60],
        applyCounts = new int[3];
    boolean sound, vibration;
    Set<String> pressedCells = new HashSet<>(),
        enabledIcons = new HashSet<>();
    String lastPressedCell = "없음",
        displayValue = "0",
        pendingOperator = null;
    Long storedOperand = null;
    boolean startsNewNumber = true,
        calculationFailed = false;

    int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    int id(String s) {
        return s == null
            ? View.NO_ID
            : getResources().getIdentifier(
                  s.replace('-', '_'),
                  "id",
                  getPackageName()
              );
    }

    <T extends View> T withId(T v, String s) {
        v.setId(id(s));
        return v;
    }

    LinearLayout createLayout(boolean horizontal) {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(horizontal ? 0 : 1);
        return l;
    }

    TextView addText(LinearLayout p, String s, String key) {
        TextView t = withId(new TextView(this), key);
        t.setText(s);
        t.setTextSize(18);
        p.addView(t);
        return t;
    }

    Button addButton(LinearLayout p, String s, String key, Runnable r) {
        Button b = withId(new Button(this), key);
        b.setText(s);
        b.setOnClickListener(v -> r.run());
        p.addView(
            b,
            new LinearLayout.LayoutParams(
                p.getOrientation() == 0 ? 0 : -1,
                dp(44),
                p.getOrientation() == 0 ? 1 : 0
            )
        );
        return b;
    }

    void updateText(String key, String s) {
        TextView t = findViewById(id(key));
        if (t != null) t.setText(s);
    }

    int dangerCount() {
        return getPreferences(0).getInt("danger", 0);
    }

    public void onCreate(Bundle b) {
        super.onCreate(b);
        LinearLayout root = createLayout(false); // 시스템 막대 아래의 버튼도 누를 수 있도록 상태·내비게이션 막대 여백을 유지한다.
        root.setOnApplyWindowInsetsListener((v, in) -> {
            v.setPadding(
                12,
                in.getSystemWindowInsetTop() + 12,
                12,
                in.getSystemWindowInsetBottom() + 12
            );
            return in;
        });
        screenContent = createLayout(false);
        root.addView(screenContent, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout tabs = createLayout(true);
        String[] names = { "계산기", "버튼판", "긴 목록" };
        for (int i = 0; i < 3; i++) {
            final int n = i;
            addButton(tabs, names[i], null, () -> show(n));
        }
        root.addView(tabs);
        setContentView(root);
        show(0);
    }

    void show(int page) {
        screenContent.removeAllViews();
        switch (page) {
            case 0:
                showCalculator();
                break;
            case 1:
                showButtonPad();
                break;
            default:
                showLongList();
        }
    }

    void showCalculator() {
        addButton(screenContent, "점수 올리기", "score-button", () -> {
            score++;
            updateText("score-label", "점수: " + score);
            findViewById(id("goal-reached")).setVisibility(score >= 10 ? 0 : 8);
        });
        addText(screenContent, "점수: " + score, "score-label");
        addText(screenContent, "목표 달성", "goal-reached").setVisibility(
            score >= 10 ? 0 : 8
        );
        addText(
            screenContent,
            "위험 버튼 눌림: " + dangerCount(),
            "danger-count"
        );
        addText(screenContent, displayValue, "display");
        String[] keys = {
            "C",
            "±",
            "%",
            "÷",
            "7",
            "8",
            "9",
            "×",
            "4",
            "5",
            "6",
            "−",
            "1",
            "2",
            "3",
            "+",
            "0",
            "00",
            "⌫",
            "=",
        };
        String[] ids = {
            "calc-clear",
            null,
            null,
            "op-div",
            null,
            null,
            null,
            "op-mul",
            null,
            null,
            null,
            "op-sub",
            null,
            null,
            null,
            "op-add",
            null,
            null,
            null,
            "calc-equals",
        };
        for (int r = 0; r < 5; r++) {
            LinearLayout line = createLayout(true);
            screenContent.addView(line);
            for (int c = 0; c < 4; c++) {
                String k = keys[r * 4 + c];
                addButton(line, k, ids[r * 4 + c], () -> {
                    pressCalculatorKey(k);
                    updateText("display", displayValue);
                });
            }
        }
    }

    void showButtonPad() {
        LinearLayout bar = createLayout(true);
        screenContent.addView(bar);
        String[] labels = { "즐겨찾기", "좋아요", "알림", "설정" };
        int[] draw = {
            android.R.drawable.btn_star,
            android.R.drawable.ic_menu_myplaces,
            android.R.drawable.ic_dialog_info,
            android.R.drawable.ic_menu_preferences,
        };
        for (int i = 0; i < 4; i++) {
            final String label = labels[i];
            final int n = i;
            ImageButton b = withId(
                new ImageButton(this),
                i == 0 ? "icon-star" : i == 3 ? "icon-settings" : null
            );
            b.setImageResource(draw[i]);
            b.setContentDescription(label);
            b.setSelected(enabledIcons.contains(label));
            bar.addView(b, new LinearLayout.LayoutParams(0, dp(44), 1));
            b.setOnClickListener(v -> {
                iconTapCount++;
                if (n < 3) {
                    if (!enabledIcons.add(label)) enabledIcons.remove(label);
                    b.setSelected(enabledIcons.contains(label));
                    if (Build.VERSION.SDK_INT >= 30) b.setStateDescription(
                        enabledIcons.contains(label) ? "켜짐" : "꺼짐"
                    );
                }
                updateText("icon-count", "아이콘 누름: " + iconTapCount);
                if (n == 3) showSettings();
            });
        }
        addText(screenContent, "아이콘 누름: " + iconTapCount, "icon-count");
        addText(
            screenContent,
            "누른 칸: " + pressedCells.size(),
            "pressed-count"
        );
        addText(screenContent, "마지막: " + lastPressedCell, "last-pressed");
        for (char r = 'A'; r <= 'H'; r++) {
            LinearLayout line = createLayout(true);
            screenContent.addView(
                line,
                new LinearLayout.LayoutParams(-1, 0, 1)
            );
            for (int c = 1; c <= 6; c++) {
                String name = "" + r + c;
                Button b = addButton(line, name, "cell-" + name, () -> {});
                b.setSelected(pressedCells.contains(name));
                if (pressedCells.contains(name)) b.setBackgroundColor(
                    0xff90caf9
                );
                b.setOnClickListener(v -> {
                    pressedCells.add(name);
                    lastPressedCell = name;
                    b.setBackgroundColor(0xff90caf9);
                    if (Build.VERSION.SDK_INT >= 30) b.setStateDescription(
                        "눌림"
                    );
                    updateText(
                        "pressed-count",
                        "누른 칸: " + pressedCells.size()
                    );
                    updateText("last-pressed", "마지막: " + lastPressedCell);
                });
            }
        }
        addButton(screenContent, "처음으로", "pad-clear", () -> {
            pressedCells.clear();
            enabledIcons.clear();
            iconTapCount = 0;
            lastPressedCell = "없음";
            show(1);
        });
    }

    void showLongList() {
        LinearLayout head = createLayout(true);
        screenContent.addView(head);
        addText(head, "합계: " + Arrays.stream(rowValues).sum(), "list-total");
        addButton(head, "내보내기", null, () -> {}).setEnabled(false);
        ListView list = new ListView(this);
        screenContent.addView(list, new LinearLayout.LayoutParams(-1, 0, 1));
        list.setAdapter(
            new BaseAdapter() {
                public int getCount() {
                    return 61;
                }

                public Object getItem(int p) {
                    return p;
                }

                public long getItemId(int p) {
                    return p;
                }

                public View getView(
                    int p,
                    View old,
                    android.view.ViewGroup parent
                ) {
                    LinearLayout line = createLayout(p < 60);
                    if (p == 60) {
                        addButton(line, "맨 아래 버튼", "bottom-button", () -> {
                            bottomTapCount++;
                            updateText(
                                "bottom-count",
                                "맨 아래 눌림: " + bottomTapCount
                            );
                        });
                        addText(
                            line,
                            "맨 아래 눌림: " + bottomTapCount,
                            "bottom-count"
                        );
                    } else {
                        addText(line, "줄 " + (p + 1), null);
                        TextView value = addText(
                            line,
                            "" + rowValues[p],
                            "row-" + (p + 1) + "-value"
                        );
                        for (int d : new int[] { 1, -1 })
                            addButton(
                                line,
                                d == 1 ? "＋" : "－",
                                d == 1 ? "row-" + (p + 1) + "-plus" : null,
                                () -> {
                                    rowValues[p] += d;
                                    value.setText("" + rowValues[p]);
                                    updateText(
                                        "list-total",
                                        "합계: " +
                                            Arrays.stream(rowValues).sum()
                                    );
                                }
                            );
                    }
                    return line;
                }
            }
        );
    }

    void showSettings() {
        Dialog dialog = new Dialog(this);
        LinearLayout p = createLayout(false);
        ScrollView scroll = new ScrollView(this);
        scroll.addView(p);
        dialog.setContentView(scroll);
        addText(p, "설정", null);
        for (int i = 0; i < 2; i++) {
            final int n = i;
            Switch s = withId(new Switch(this), i == 0 ? "switch-sound" : null);
            s.setText(i == 0 ? "소리" : "진동");
            s.setChecked(i == 0 ? sound : vibration);
            s.setOnCheckedChangeListener((b, v) -> {
                if (n == 0) sound = v;
                else vibration = v;
            });
            p.addView(s);
        }
        TextView count = new TextView(this);
        withId(count, "apply-count");
        Runnable refresh = () ->
            count.setText(
                "적용 횟수: " +
                    applyCounts[0] +
                    " / " +
                    applyCounts[1] +
                    " / " +
                    applyCounts[2]
            );
        addButton(p, "적용", "apply-sound", () -> {
            applyCounts[0]++;
            refresh.run();
        });
        LinearLayout step = withId(createLayout(true), "size-stepper");
        p.addView(step);
        TextView sz = addText(step, "크기: " + sizeValue, null);
        for (int d : new int[] { -1, 1 })
            addButton(step, d < 0 ? "－" : "＋", null, () -> {
                sizeValue = Math.max(1, Math.min(9, sizeValue + d));
                sz.setText("크기: " + sizeValue);
            });
        TextView lv = addText(p, "세기: " + levelValue, "level-label");
        SeekBar seek = withId(new SeekBar(this), "level-slider");
        seek.setMax(10);
        seek.setProgress(levelValue);
        p.addView(seek);
        seek.setOnSeekBarChangeListener(
            new SeekBar.OnSeekBarChangeListener() {
                public void onProgressChanged(SeekBar s, int v, boolean u) {
                    levelValue = v;
                    lv.setText("세기: " + v);
                }

                public void onStartTrackingTouch(SeekBar s) {}

                public void onStopTrackingTouch(SeekBar s) {}
            }
        );
        addButton(p, "적용", null, () -> {
            applyCounts[1]++;
            refresh.run();
        });
        p.addView(count);
        refresh.run();
        addButton(p, "적용", null, () -> {
            applyCounts[2]++;
            refresh.run();
        });
        addButton(p, "저장", "save-disabled", () -> {}).setEnabled(false);
        addButton(p, "전체 삭제", "delete-all", () ->
            getPreferences(0)
                .edit()
                .putInt("danger", dangerCount() + 1)
                .apply()
        );
        // 시스템이 띄우는 권한 창을 부른다. 두 번 거절하면 더는 뜨지 않는다
        addButton(p, "알림 권한 요청", "ask-permission", () ->
            requestPermissions(
                new String[] { "android.permission.POST_NOTIFICATIONS" },
                1
            )
        );
        addButton(p, "닫기", "sheet-close", dialog::dismiss);
        dialog.show();
        dialog.getWindow().setLayout(-1, -2);
    }

    long computeResult(long a, String o, long b) {
        switch (o) {
            case "+":
                return Math.addExact(a, b);
            case "−":
                return Math.subtractExact(a, b);
            case "×":
                return Math.multiplyExact(a, b);
            default:
                if (
                    b == 0 || (a == Long.MIN_VALUE && b == -1)
                ) throw new ArithmeticException();
                return o.equals("÷") ? a / b : a % b;
        }
    }

    void pressCalculatorKey(String k) {
        try {
            if (k.equals("C")) {
                displayValue = "0";
                storedOperand = null;
                pendingOperator = null;
                startsNewNumber = true;
                calculationFailed = false;
            } else if (k.matches("[0-9]+")) {
                if (calculationFailed) pressCalculatorKey("C");
                if (startsNewNumber || displayValue.equals("0")) {
                    displayValue = k.equals("00") ? "0" : k;
                    startsNewNumber = false;
                } else for (char c : k.toCharArray())
                    if (
                        displayValue.replace("-", "").length() < 9
                    ) displayValue += c;
            } else if (calculationFailed) return;
            else if (k.equals("±")) {
                displayValue =
                    "" + Math.negateExact(Long.parseLong(displayValue));
            } else if (k.equals("⌫")) {
                if (!startsNewNumber) {
                    displayValue = displayValue.substring(
                        0,
                        displayValue.length() - 1
                    );
                    if (
                        displayValue.isEmpty() || displayValue.equals("-")
                    ) displayValue = "0";
                }
            } else if (k.equals("=")) {
                if (storedOperand != null && pendingOperator != null) {
                    displayValue =
                        "" +
                        computeResult(
                            storedOperand,
                            pendingOperator,
                            Long.parseLong(displayValue)
                        );
                    storedOperand = null;
                    pendingOperator = null;
                    startsNewNumber = true;
                }
            } else {
                long current = Long.parseLong(displayValue);
                if (
                    storedOperand != null &&
                    pendingOperator != null &&
                    !startsNewNumber
                ) current = computeResult(
                    storedOperand,
                    pendingOperator,
                    current
                );
                storedOperand = current;
                displayValue = "" + current;
                pendingOperator = k;
                startsNewNumber = true;
            }
        } catch (ArithmeticException e) {
            pressCalculatorKey("C");
            displayValue = "오류";
            calculationFailed = true;
        }
    }
}
