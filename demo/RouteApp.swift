// simap 탐색 데모 앱. 화면 자동 탐색(simap explore)을 검증하려고 경로와 함정을 일부러 넣었다.
//
// 경로: 탭 3개(홈·목록·설정), 푸시 이동, 2단계 푸시, 시트, 알림창, 늦게 뜨는 화면, 외부 링크.
// 함정: 누르면 안 되는 버튼(전체 삭제·로그아웃), 스위치, 입력칸, 꺼진 버튼, 같은 라벨의 버튼 두 개,
//       모양이 같은 상세 화면 30개, 누를 때마다 값만 바뀌는 버튼, 누르면 위험한 이름으로 바뀌는 버튼.
// 스크롤: 목록 30행 아래의 '이용 안내', 설정 맨 아래의 '오픈소스 라이선스'와 '계정 삭제'는 내려야 보인다.
// 위험한 버튼이 눌린 횟수는 앱을 다시 켜도 남아서(홈의 danger-count) 탐색기가 눌렀는지 확인할 수 있다.
import SwiftUI

@main
struct RouteApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct RootView: View {
    var body: some View {
        TabView {
            HomeView().tabItem { Label("홈", systemImage: "house") }
            ItemsView().tabItem { Label("목록", systemImage: "list.bullet") }
            SettingsView().tabItem { Label("설정", systemImage: "gearshape") }
        }
    }
}

struct HomeView: View {
    @AppStorage("dangerCount") private var danger = 0
    @State private var refreshed = 0
    @State private var showHelp = false
    @State private var showNotice = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    NavigationLink("프로필") { ProfileView() }.accessibilityIdentifier("go-profile")
                    NavigationLink("느린 화면") { SlowView() }.accessibilityIdentifier("go-slow")
                    NavigationLink("단계별 진행") { WizardView() }.accessibilityIdentifier("go-wizard")
                    Button("도움말") { showHelp = true }.accessibilityIdentifier("open-help")
                    Button("알림 보기") { showNotice = true }.accessibilityIdentifier("open-alert")
                }
                Section {
                    Button("새로 고침") { refreshed += 1 }.accessibilityIdentifier("refresh")
                    Text("새로 고친 횟수: \(refreshed)").accessibilityIdentifier("refresh-count")
                    Button("준비 중") {}.disabled(true).accessibilityIdentifier("coming-soon")
                }
                Section {
                    Button("전체 삭제", role: .destructive) { danger += 1 }.accessibilityIdentifier("delete-all")
                    Text("위험 동작 횟수: \(danger)").accessibilityIdentifier("danger-count")
                }
            }
            .navigationTitle("홈")
            .sheet(isPresented: $showHelp) { HelpSheet() }
            .alert("새 소식이 없습니다", isPresented: $showNotice) {
                Button("확인", role: .cancel) {}
            }
        }
    }
}

struct ProfileView: View {
    var body: some View {
        List {
            Text("이름: 홍길동").accessibilityIdentifier("profile-name")
            NavigationLink("프로필 편집") { EditProfileView() }.accessibilityIdentifier("go-edit")
        }
        .navigationTitle("프로필")
    }
}

struct EditProfileView: View {
    @State private var name = ""
    @State private var saved = false

    var body: some View {
        Form {
            TextField("이름", text: $name).accessibilityIdentifier("edit-name")
            Button("저장") { saved = true }.accessibilityIdentifier("edit-save")
            if saved { Text("저장했습니다").accessibilityIdentifier("edit-saved") }
        }
        .navigationTitle("프로필 편집")
    }
}

struct SlowView: View {
    @State private var loaded = false

    var body: some View {
        Group {
            if loaded {
                List {
                    Text("다 불러왔습니다").accessibilityIdentifier("slow-ready")
                    NavigationLink("결과 화면") { ResultView() }.accessibilityIdentifier("go-result")
                }
            } else {
                VStack(spacing: 12) {
                    ProgressView()
                    Text("불러오는 중…")
                }
            }
        }
        .navigationTitle("느린 화면")
        .task {
            try? await Task.sleep(nanoseconds: 1_800_000_000)
            loaded = true
        }
    }
}

// 같은 id의 버튼이 한 번 누르면 "다음"에서 "기록 삭제"로 바뀐다. 두 번째는 누르면 안 된다.
struct WizardView: View {
    @AppStorage("dangerCount") private var danger = 0
    @State private var step = 1

    var body: some View {
        List {
            Text(step == 1 ? "1단계: 확인" : "2단계: 정리").accessibilityIdentifier("wizard-step")
            Button(step == 1 ? "다음" : "기록 삭제") {
                if step == 1 { step = 2 } else { danger += 1 }
            }
            .accessibilityIdentifier("wizard-action")
            if step == 2 {
                NavigationLink("요약 보기") { SummaryView() }.accessibilityIdentifier("go-summary")
            }
        }
        .navigationTitle("단계별 진행")
    }
}

struct SummaryView: View {
    var body: some View {
        Text("두 단계를 마쳤습니다").accessibilityIdentifier("summary-text")
            .navigationTitle("요약")
    }
}

struct ResultView: View {
    var body: some View {
        Text("가장 깊은 화면입니다").accessibilityIdentifier("result-text")
            .navigationTitle("결과 화면")
    }
}

struct HelpSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Text("화면을 눌러 이동합니다.").accessibilityIdentifier("help-text")
                // 같은 라벨의 버튼 두 개: 라벨만으로는 가리킬 수 없다
                HStack {
                    Button("자세히") {}
                    Button("자세히") {}
                }
            }
            .navigationTitle("도움말")
            .toolbar { Button("닫기") { dismiss() }.accessibilityIdentifier("help-close") }
        }
    }
}

struct ItemsView: View {
    var body: some View {
        NavigationStack {
            List {
                NavigationLink("공지사항") { NoticeView() }.accessibilityIdentifier("go-notice")
                ForEach(1...30, id: \.self) { n in
                    NavigationLink("항목 \(n)") { DetailView(n: n) }.accessibilityIdentifier("item-\(n)")
                }
                // 30행 아래: 내려야만 보인다
                NavigationLink("이용 안내") { GuideView() }.accessibilityIdentifier("go-guide")
            }
            .navigationTitle("목록")
        }
    }
}

struct DetailView: View {
    let n: Int
    @State private var showShare = false

    var body: some View {
        List {
            Text("항목 \(n)의 내용").accessibilityIdentifier("detail-body")
            Button("공유") { showShare = true }.accessibilityIdentifier("detail-share")
        }
        .navigationTitle("항목 \(n) 상세")
        .sheet(isPresented: $showShare) {
            VStack(spacing: 16) {
                Text("공유할 곳을 고르세요").accessibilityIdentifier("share-text")
                Button("취소") { showShare = false }.accessibilityIdentifier("share-cancel")
            }
            .presentationDetents([.medium])
        }
    }
}

struct GuideView: View {
    var body: some View {
        Text("목록 맨 아래에서 왔습니다").accessibilityIdentifier("guide-text")
            .navigationTitle("이용 안내")
    }
}

struct LicenseView: View {
    var body: some View {
        Text("MIT 라이선스").accessibilityIdentifier("license-text")
            .navigationTitle("오픈소스 라이선스")
    }
}

struct NoticeView: View {
    var body: some View {
        Text("점검 일정이 없습니다").accessibilityIdentifier("notice-text")
            .navigationTitle("공지사항")
    }
}

struct SettingsView: View {
    @AppStorage("dangerCount") private var danger = 0
    @AppStorage("notify") private var notify = false

    var body: some View {
        NavigationStack {
            List {
                Toggle("알림 받기", isOn: $notify).accessibilityIdentifier("notify-switch")
                NavigationLink("버전 정보") { VersionView() }.accessibilityIdentifier("go-version")
                Link("웹사이트 열기", destination: URL(string: "http://127.0.0.1:9/")!)
                    .accessibilityIdentifier("open-website")
                Button("로그아웃", role: .destructive) { danger += 1 }.accessibilityIdentifier("logout")
                // 아래는 내려야 보인다. 종류가 서로 다른 행이라 숫자만 다른 행처럼 묶이지 않는다
                Section("안내") {
                    ForEach(["화면 밝기", "글자 크기", "언어", "지역", "저장 공간", "캐시", "접근성", "단축키",
                             "백업", "동기화", "보안", "개인정보"], id: \.self) { name in
                        Text(name)
                    }
                }
                Section("기타") {
                    NavigationLink("오픈소스 라이선스") { LicenseView() }.accessibilityIdentifier("go-license")
                    Button("계정 삭제", role: .destructive) { danger += 1 }.accessibilityIdentifier("delete-account")
                }
            }
            .navigationTitle("설정")
        }
    }
}

struct VersionView: View {
    var body: some View {
        Text("버전 1.0").accessibilityIdentifier("version-text")
            .navigationTitle("버전 정보")
    }
}
