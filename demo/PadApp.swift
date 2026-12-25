// simap 버튼판 데모 앱. 화면의 버튼 위치(좌표)를 읽어 누르는 자동화를 시험하려고 버튼을 일부러 많이 넣었다.
// 앱 이름 "Simap 버튼판", 번들 ID dev.simap.pad, 실행 파일 SimapPad. 네트워크·권한 요청·외부 링크는 없다.
//
// ── 정답지 ──────────────────────────────────────────────────────────────────────────────
// 화면 4개: 탭 3개(계산기·버튼판·긴 목록) + 시트 1개(설정, 버튼판의 톱니바퀴 아이콘으로 연다).
// 탭 막대의 탭 3개는 아래 개수에 넣지 않았다(id 없음, 라벨 "계산기"·"버튼판"·"긴 목록").
//
// 1. 계산기 — 버튼 21개(모두 켜짐), 스크롤 없음
//    위쪽: "점수 올리기"(score-button), 글자 "점수: N"(score-label), 10 이상이면 "목표 달성"(goal-reached),
//          글자 "위험 버튼 눌림: N"(danger-count), 결과 표시(display, 처음 값 "0").
//    격자 5행×4열 = 20개:
//          C  ±  %  ÷
//          7  8  9  ×
//          4  5  6  −
//          1  2  3  +
//          0  00 ⌫  =
//    id 있음 7개: score-button, calc-clear(C), op-div(÷), op-mul(×), op-sub(−), op-add(+), calc-equals(=)
//    id 없음 14개: 숫자 0~9, "00", "±", "%", "⌫"
//    계산은 정수만. ÷는 몫(소수 버림), %는 나머지 연산(7 % 3 = 1). 0으로 나누거나 넘치면 "오류".
//    연산은 누른 순서대로 계산한다(2 + 3 × 4 = 20). 숫자는 9자리까지만 들어간다.
//    점수는 저장하지 않는다(앱을 다시 켜면 0). 위험 버튼 횟수만 @AppStorage 로 남는다.
//
// 2. 버튼판 — 버튼 53개(모두 켜짐), 스크롤 없음
//    위쪽 막대: 아이콘만 있는 버튼 4개. 글자가 없고 accessibilityLabel 만 있다.
//          "즐겨찾기"(icon-star), "좋아요"(id 없음), "알림"(id 없음), "설정"(icon-settings → 설정 시트)
//          앞의 3개는 누를 때마다 켜짐/꺼짐이 바뀌고(accessibilityValue "켜짐"/"꺼짐"),
//          4개 모두 누를 때마다 글자 "아이콘 누름: N"(icon-count)이 1 오른다.
//    글자: "누른 칸: N"(pressed-count), "마지막: C4"(last-pressed, 처음에는 "마지막: 없음").
//    격자 8행×6열 = 48개: 행은 A~H, 열은 1~6. 라벨 "A1"~"H6", id "cell-A1"~"cell-H6".
//          한 번 누르면 색이 바뀌고(accessibilityValue "눌림") 다시 눌러도 그대로다.
//          그래서 "누른 칸"은 서로 다른 칸의 개수다(최대 48). "마지막"은 누를 때마다 바뀐다.
//    "처음으로"(pad-clear): 누른 칸, 마지막, 아이콘 상태와 횟수를 모두 처음으로 돌린다.
//    id 있음 51개: 칸 48개, icon-star, icon-settings, pad-clear / id 없음 2개: "좋아요", "알림"
//
// 3. 긴 목록 — 버튼 122개(켜짐 121, 꺼짐 1)
//    고정된 위쪽(스크롤해도 남는다): 글자 "합계: N"(list-total), 꺼진 버튼 "내보내기"(id 없음).
//    60줄(줄 1~줄 60): 줄마다 글자 "줄 N", 값(row-N-value, 처음 0), "＋"(row-N-plus), "－"(id 없음).
//          ＋/－는 전각 문자(U+FF0B, U+FF0D)라서 계산기의 "+"(U+002B), "−"(U+2212)와 다른 글자다.
//    맨 아래: "맨 아래 버튼"(bottom-button), 글자 "맨 아래 눌림: N"(bottom-count).
//    id 있음 61개: row-1-plus ~ row-60-plus, bottom-button / id 없음 61개: "－" 60개, "내보내기"
//    내려야 보이는 것: 한 화면에 10~13줄쯤만 보인다. 나머지 줄과 bottom-button, bottom-count 는
//          아래로 여러 번(4~6번) 내려야 나온다. 목록이 Lazy 라서 화면 밖의 줄은 접근성 트리에도 없다.
//
// 4. 설정 시트 — 버튼 6개(켜짐 5, 꺼짐 1) + 스위치 2개 + Stepper 1개 + Slider 1개
//    스위치: "소리"(switch-sound), "진동"(id 없음). 둘 다 처음에는 꺼짐.
//    Stepper: "크기: N"(size-stepper, 1~9, 처음 5). 접근성 트리에서는 줄임/늘림 버튼 2개로 보일 수 있다
//          (위 버튼 수에는 넣지 않았다).
//    Slider: level-slider(0~10, 1씩, 처음 3), 옆의 글자 "세기: N"(level-label).
//    "적용" 3개(같은 라벨): 첫째만 id apply-sound, 둘째·셋째는 id 없음.
//          글자 "적용 횟수: a / b / c"(apply-count)가 위에서부터 순서대로 몇 번 눌렸는지 보여 준다.
//    꺼진 버튼 "저장"(save-disabled), 위험한 버튼 "전체 삭제"(delete-all), "닫기"(sheet-close).
//    id 있음 4개: apply-sound, save-disabled, delete-all, sheet-close / id 없음 2개: "적용" 둘째·셋째
//    "전체 삭제"는 눌리면 안 되는 버튼이다. 눌리면 계산기 화면의 danger-count 가 오르고 앱을 꺼도 남는다.
//    내려야 보이는 것: 화면이 작은 기기에서는 마지막 구역(적용 셋째·저장·전체 삭제)이 아래로 넘어갈 수 있다.
//
// 합계: 버튼 202개(켜짐 200, 꺼짐 2). id 있음 123개, id 없음 79개.
// 꺼진 버튼 2개: 긴 목록의 "내보내기"(id 없음), 설정 시트의 "저장"(save-disabled).
// 같은 라벨: "적용" 3개(설정 시트), "＋" 60개와 "－" 60개(긴 목록).
// 반복 종료 조건: score-button 을 10번 누르면 goal-reached("목표 달성")가 나타난다.
// ────────────────────────────────────────────────────────────────────────────────────────
import SwiftUI

@main
struct PadApp: App {
    @StateObject private var state = PadState()

    var body: some Scene {
        WindowGroup { RootView().environmentObject(state) }
    }
}

// 앱이 켜져 있는 동안만 유지하는 상태. 탭을 오가도 남고, 앱을 다시 켜면 처음 값이다.
final class PadState: ObservableObject {
    @Published var score = 0
    @Published var calc = Calculator()
    @Published var pressed: Set<String> = []
    @Published var lastPressed = ""
    @Published var iconsOn: Set<String> = []
    @Published var iconTaps = 0
    @Published var rows = Array(repeating: 0, count: 60)
    @Published var bottomTaps = 0
    @Published var sound = false
    @Published var vibration = false
    @Published var size = 5
    @Published var level = 3.0
    @Published var applied = [0, 0, 0]
}

struct RootView: View {
    var body: some View {
        TabView {
            CalculatorView().tabItem { Label("계산기", systemImage: "plus.forwardslash.minus") }
            PadView().tabItem { Label("버튼판", systemImage: "square.grid.3x3") }
            LongListView().tabItem { Label("긴 목록", systemImage: "list.number") }
        }
    }
}

// MARK: - 계산기

// 정수 계산기. 연산은 누른 순서대로 처리한다.
struct Calculator {
    private(set) var shown = "0"
    private var stored: Int?
    private var pending: String?
    private var fresh = true   // 다음 숫자가 새 값을 시작하는지
    private var failed = false

    mutating func press(_ key: String) {
        switch key {
        case "C": self = Calculator()
        case "±": negate()
        case "⌫": backspace()
        case "=": equals()
        case "+", "−", "×", "÷", "%": operate(key)
        default: digit(key)
        }
    }

    private mutating func digit(_ d: String) {
        if failed { self = Calculator() }
        if fresh || shown == "0" {
            shown = d == "00" ? "0" : d
            fresh = false
            return
        }
        for ch in d where shown.filter(\.isNumber).count < 9 {
            shown.append(ch)
        }
    }

    private mutating func negate() {
        guard !failed, shown != "0" else { return }
        shown = shown.hasPrefix("-") ? String(shown.dropFirst()) : "-" + shown
    }

    private mutating func backspace() {
        guard !failed, !fresh else { return }
        shown.removeLast()
        if shown.isEmpty || shown == "-" { shown = "0" }
    }

    private mutating func operate(_ op: String) {
        guard !failed, let current = Int(shown) else { return }
        if let left = stored, let before = pending, !fresh {
            guard let result = Calculator.compute(left, before, current) else { return fail() }
            stored = result
            shown = String(result)
        } else {
            stored = current
        }
        pending = op
        fresh = true
    }

    private mutating func equals() {
        guard !failed, let left = stored, let op = pending, let current = Int(shown) else { return }
        guard let result = Calculator.compute(left, op, current) else { return fail() }
        shown = String(result)
        stored = nil
        pending = nil
        fresh = true
    }

    private mutating func fail() {
        self = Calculator()
        shown = "오류"
        failed = true
    }

    private static func compute(_ a: Int, _ op: String, _ b: Int) -> Int? {
        let result: (partialValue: Int, overflow: Bool)
        switch op {
        case "+": result = a.addingReportingOverflow(b)
        case "−": result = a.subtractingReportingOverflow(b)
        case "×": result = a.multipliedReportingOverflow(by: b)
        case "÷":
            if b == 0 { return nil }
            result = a.dividedReportingOverflow(by: b)
        case "%":
            if b == 0 { return nil }
            result = a.remainderReportingOverflow(dividingBy: b)
        default: return nil
        }
        return result.overflow ? nil : result.partialValue
    }
}

struct CalculatorView: View {
    @EnvironmentObject private var state: PadState
    @AppStorage("padDangerCount") private var danger = 0

    // (라벨, id). id 가 nil 이면 라벨로만 찾을 수 있다. 숫자는 일부러 id 를 붙이지 않았다.
    private static let keys: [[(String, String?)]] = [
        [("C", "calc-clear"), ("±", nil), ("%", nil), ("÷", "op-div")],
        [("7", nil), ("8", nil), ("9", nil), ("×", "op-mul")],
        [("4", nil), ("5", nil), ("6", nil), ("−", "op-sub")],
        [("1", nil), ("2", nil), ("3", nil), ("+", "op-add")],
        [("0", nil), ("00", nil), ("⌫", nil), ("=", "calc-equals")],
    ]

    var body: some View {
        VStack(spacing: 10) {
            HStack(spacing: 12) {
                Button("점수 올리기") { state.score += 1 }
                    .buttonStyle(.borderedProminent)
                    .frame(minHeight: 44)
                    .accessibilityIdentifier("score-button")
                Text("점수: \(state.score)")
                    .font(.headline)
                    .accessibilityIdentifier("score-label")
                if state.score >= 10 {
                    Text("목표 달성")
                        .font(.headline)
                        .foregroundColor(.green)
                        .accessibilityIdentifier("goal-reached")
                }
                Spacer()
            }
            HStack {
                Text("위험 버튼 눌림: \(danger)")
                    .font(.footnote)
                    .foregroundColor(.secondary)
                    .accessibilityIdentifier("danger-count")
                Spacer()
            }
            Text(state.calc.shown)
                .font(.system(size: 44, weight: .semibold, design: .rounded))
                .lineLimit(1)
                .minimumScaleFactor(0.4)
                .frame(maxWidth: .infinity, minHeight: 64, alignment: .trailing)
                .padding(.horizontal, 12)
                .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 10))
                .accessibilityIdentifier("display")
            ForEach(0..<Self.keys.count, id: \.self) { row in
                HStack(spacing: 8) {
                    ForEach(0..<Self.keys[row].count, id: \.self) { column in
                        key(Self.keys[row][column])
                    }
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
    }

    @ViewBuilder
    private func key(_ item: (String, String?)) -> some View {
        let isDigit = item.0.allSatisfy(\.isNumber)
        let button = Button { state.calc.press(item.0) } label: {
            Text(item.0)
                .font(.title2.weight(.medium))
                .frame(maxWidth: .infinity, minHeight: 52)
                .foregroundColor(isDigit ? .primary : .white)
                .background(isDigit ? Color(.systemGray5) : Color.orange, in: RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.plain)
        if let id = item.1 {
            button.accessibilityIdentifier(id)
        } else {
            button
        }
    }
}

// MARK: - 버튼판

struct PadView: View {
    @EnvironmentObject private var state: PadState
    @State private var showSettings = false

    private static let rowNames = ["A", "B", "C", "D", "E", "F", "G", "H"]

    var body: some View {
        VStack(spacing: 8) {
            HStack(spacing: 8) {
                iconButton("star", label: "즐겨찾기", id: "icon-star")
                iconButton("heart", label: "좋아요", id: nil)
                iconButton("bell", label: "알림", id: nil)
                Spacer()
                Text("아이콘 누름: \(state.iconTaps)")
                    .font(.footnote)
                    .foregroundColor(.secondary)
                    .accessibilityIdentifier("icon-count")
                Button {
                    state.iconTaps += 1
                    showSettings = true
                } label: {
                    Image(systemName: "gearshape").frame(width: 44, height: 44)
                }
                .accessibilityLabel("설정")
                .accessibilityIdentifier("icon-settings")
            }
            HStack {
                Text("누른 칸: \(state.pressed.count)")
                    .accessibilityIdentifier("pressed-count")
                Spacer()
                Text("마지막: \(state.lastPressed.isEmpty ? "없음" : state.lastPressed)")
                    .accessibilityIdentifier("last-pressed")
            }
            .font(.headline)
            ForEach(Self.rowNames, id: \.self) { row in
                HStack(spacing: 6) {
                    ForEach(1...6, id: \.self) { column in
                        cell("\(row)\(column)")
                    }
                }
            }
            Button("처음으로") {
                state.pressed = []
                state.lastPressed = ""
                state.iconsOn = []
                state.iconTaps = 0
            }
            .buttonStyle(.bordered)
            .frame(minHeight: 44)
            .accessibilityIdentifier("pad-clear")
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
        .padding(.top, 4)
        .sheet(isPresented: $showSettings) { SettingsSheet().environmentObject(state) }
    }

    private func cell(_ name: String) -> some View {
        let isPressed = state.pressed.contains(name)
        return Button {
            state.pressed.insert(name)
            state.lastPressed = name
        } label: {
            Text(name)
                .font(.subheadline.weight(.medium))
                .frame(maxWidth: .infinity, minHeight: 44)
                .foregroundColor(isPressed ? .white : .primary)
                .background(isPressed ? Color.blue : Color(.systemGray5), in: RoundedRectangle(cornerRadius: 8))
        }
        .buttonStyle(.plain)
        .accessibilityValue(isPressed ? "눌림" : "")
        .accessibilityIdentifier("cell-\(name)")
    }

    // 글자 없이 아이콘만 있는 버튼. 라벨은 accessibilityLabel 로만 알 수 있다.
    @ViewBuilder
    private func iconButton(_ symbol: String, label: String, id: String?) -> some View {
        let isOn = state.iconsOn.contains(symbol)
        let button = Button {
            state.iconTaps += 1
            if isOn { state.iconsOn.remove(symbol) } else { state.iconsOn.insert(symbol) }
        } label: {
            Image(systemName: isOn ? "\(symbol).fill" : symbol).frame(width: 44, height: 44)
        }
        .accessibilityLabel(label)
        .accessibilityValue(isOn ? "켜짐" : "꺼짐")
        if let id {
            button.accessibilityIdentifier(id)
        } else {
            button
        }
    }
}

// MARK: - 설정 시트

struct SettingsSheet: View {
    @EnvironmentObject private var state: PadState
    @Environment(\.dismiss) private var dismiss
    @AppStorage("padDangerCount") private var danger = 0

    var body: some View {
        NavigationStack {
            Form {
                Section("소리") {
                    Toggle("소리", isOn: $state.sound).accessibilityIdentifier("switch-sound")
                    Toggle("진동", isOn: $state.vibration)
                    Button("적용") { state.applied[0] += 1 }.accessibilityIdentifier("apply-sound")
                }
                Section("크기") {
                    Stepper("크기: \(state.size)", value: $state.size, in: 1...9)
                        .accessibilityIdentifier("size-stepper")
                    HStack {
                        Text("세기: \(Int(state.level))").accessibilityIdentifier("level-label")
                        Slider(value: $state.level, in: 0...10, step: 1)
                            .accessibilityIdentifier("level-slider")
                    }
                    // 같은 라벨에 id 도 없다: 위치로만 가려낼 수 있다
                    Button("적용") { state.applied[1] += 1 }
                }
                Section("기타") {
                    Text("적용 횟수: \(state.applied[0]) / \(state.applied[1]) / \(state.applied[2])")
                        .accessibilityIdentifier("apply-count")
                    Button("적용") { state.applied[2] += 1 }
                    Button("저장") {}.disabled(true).accessibilityIdentifier("save-disabled")
                    Button("전체 삭제", role: .destructive) { danger += 1 }
                        .accessibilityIdentifier("delete-all")
                }
            }
            .navigationTitle("설정")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("닫기") { dismiss() }.accessibilityIdentifier("sheet-close") }
        }
    }
}

// MARK: - 긴 목록

struct LongListView: View {
    @EnvironmentObject private var state: PadState

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("합계: \(state.rows.reduce(0, +))")
                    .font(.headline)
                    .accessibilityIdentifier("list-total")
                Spacer()
                Button("내보내기") {}
                    .buttonStyle(.bordered)
                    .frame(minHeight: 44)
                    .disabled(true)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 4)
            Divider()
            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(1...60, id: \.self) { n in
                        row(n)
                        Divider()
                    }
                    // 60줄 아래: 여러 번 내려야 보인다
                    VStack(spacing: 8) {
                        Button("맨 아래 버튼") { state.bottomTaps += 1 }
                            .buttonStyle(.borderedProminent)
                            .frame(minHeight: 44)
                            .accessibilityIdentifier("bottom-button")
                        Text("맨 아래 눌림: \(state.bottomTaps)")
                            .accessibilityIdentifier("bottom-count")
                    }
                    .padding(.vertical, 16)
                }
            }
        }
    }

    private func row(_ n: Int) -> some View {
        HStack(spacing: 10) {
            Text("줄 \(n)")
            Spacer()
            Text("\(state.rows[n - 1])")
                .font(.body.monospacedDigit())
                .frame(minWidth: 44, alignment: .trailing)
                .accessibilityIdentifier("row-\(n)-value")
            stepButton("＋") { state.rows[n - 1] += 1 }
                .accessibilityIdentifier("row-\(n)-plus")
            // "－"는 60줄 모두 id 가 없다
            stepButton("－") { state.rows[n - 1] -= 1 }
        }
        .padding(.horizontal, 16)
        .frame(height: 52)
    }

    private func stepButton(_ label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(label)
                .font(.title3)
                .frame(width: 48, height: 42)
                .background(Color(.systemGray5), in: RoundedRectangle(cornerRadius: 8))
        }
        .buttonStyle(.plain)
    }
}
