// simap 데모 앱. 자동화 테스트의 대상으로 쓴다.
// 탭 3개(카운터·목록·입력), 조건 반복용 "목표 달성" 문구, 팝업, 같은 라벨의 버튼 두 개를 일부러 넣었다.
import SwiftUI

@main
struct DemoApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct RootView: View {
    var body: some View {
        TabView {
            CounterView()
                .tabItem { Label("카운터", systemImage: "plus.circle") }
            ListView()
                .tabItem { Label("목록", systemImage: "list.bullet") }
            FormView()
                .tabItem { Label("입력", systemImage: "square.and.pencil") }
        }
    }
}

struct CounterView: View {
    @State private var count = 0
    @State private var showAlert = false

    var body: some View {
        VStack(spacing: 24) {
            Text("횟수: \(count)")
                .font(.system(size: 40, weight: .bold))
                .accessibilityIdentifier("count-label")
            if count >= 5 {
                Text("목표 달성")
                    .font(.title2)
                    .foregroundColor(.green)
                    .accessibilityIdentifier("goal-label")
            }
            Button("더하기") { count += 1 }
                .buttonStyle(.borderedProminent)
                .accessibilityIdentifier("add-button")
            Button("초기화") { count = 0 }
                .accessibilityIdentifier("reset-button")
            Button("팝업 열기") { showAlert = true }
                .accessibilityIdentifier("alert-button")
            // 같은 라벨의 버튼 두 개: 모호한 셀렉터가 실패하는지 확인하는 용도
            HStack(spacing: 16) {
                Button("확인") { count += 10 }
                    .accessibilityIdentifier("confirm-left")
                Button("확인") { count += 100 }
                    .accessibilityIdentifier("confirm-right")
            }
        }
        .alert("알림", isPresented: $showAlert) {
            Button("닫기", role: .cancel) {}
        } message: {
            Text("팝업이 열렸습니다")
        }
    }
}

struct ListView: View {
    var body: some View {
        NavigationStack {
            List(1...60, id: \.self) { index in
                Text("항목 \(index)")
                    .accessibilityIdentifier("row-\(index)")
            }
            .navigationTitle("목록")
        }
    }
}

struct FormView: View {
    @State private var name = ""
    @State private var saved = ""

    var body: some View {
        VStack(spacing: 20) {
            TextField("이름", text: $name)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .accessibilityIdentifier("name-field")
            Button("저장") { saved = name }
                .buttonStyle(.borderedProminent)
                .accessibilityIdentifier("save-button")
            if !saved.isEmpty {
                Text("저장됨: \(saved)")
                    .accessibilityIdentifier("saved-label")
            }
            Spacer()
        }
        .padding()
    }
}
