// simap 미로 데모 앱("Simap 미로", dev.simap.maze, 실행 파일 SimapMaze).
// 화면을 자동으로 돌아다니며 지도를 만드는 기능(simap explore)을 시험하려고 경로를 많이 넣었다.
//
// ── 정답지 ─────────────────────────────────────────────────────────────────────────
// 전체 화면 수: 26 (제목이 모두 다르다). 알림창 2개와 선택창 2개는 화면으로 세지 않는다.
// 탭 막대: 홈 · 탐험 · 기록 · 설정 (탭마다 NavigationStack 하나)
//
// [홈 탭]
//  1 홈            go-atlas → 2 지도 / open-notice → 8 공지(시트)
//                  글자 danger-count "위험 버튼 눌림: N"
//  2 지도          go-north → 3 북쪽 길 / go-south → 6 남쪽 길
//  3 북쪽 길       go-lighthouse → 4 등대 / read-sign → 알림창 "표지판"(확인)
//  4 등대          go-lighthouse-top → 5 등대 꼭대기
//  5 등대 꼭대기   stamp-button 누를 때마다 stamp-count "도장: N" 증가, 5 이상이면 stamp-done "도장 완성"
//                  (홈에서 4번 푸시한 가장 깊은 곳: 홈 → 지도 → 북쪽 길 → 등대 → 등대 꼭대기)
//  6 남쪽 길       go-well → 7 우물 / shortcut-lighthouse → 4 등대 (다른 가지로 건너감)
//  7 우물          "두레박 내리기"(id 없음) → 선택창(물 긷기 · 그냥 올리기 · 취소), 글자 well-result 가 바뀜
//  8 공지 (시트)   go-notice-detail → 9 공지 상세 / "닫기"(id 없음) → 시트 닫힘
//  9 공지 상세     (막다른 곳, 시트 안의 푸시)
//
// [탐험 탭]
// 10 탐험          go-forest → 11 숲 / go-cave → 14 동굴 / open-lookout → 16 전망대(fullScreenCover)
// 11 숲            "오두막으로"(id 없음) → 12 오두막
// 12 오두막        go-attic → 13 다락방
// 13 다락방        jump-home-tab → 홈 탭으로 건너감 (탭만 바뀌고 홈 탭은 있던 화면 그대로)
// 14 동굴          2초 동안 "불러오는 중…"(cave-loading) 뒤에 cave-ready 와 go-lake 가 뜬다
//                  go-lake → 15 지하 호수
// 15 지하 호수     throw-stone → 알림창 "퐁당"(확인)
// 16 전망대 (전체 화면 덮개)  go-telescope → 17 망원경 / lookout-close → 덮개 닫힘
// 17 망원경        (막다른 곳, 덮개 안의 푸시)
//
// [기록 탭]
// 18 기록          go-journal → 19 일지 / go-longread → 20 긴 안내문 / delete-records "기록 삭제" (위험)
// 19 일지          journal-sort → 선택창(최신순 · 오래된순 · 취소), 글자 journal-order 가 바뀜
// 20 긴 안내문     안내 문단 40줄 아래에 go-appendix → 21 부록 (내려야 보인다)
// 21 부록          jump-explore-tab → 탐험 탭으로 건너감
//
// [설정 탭]
// 22 설정          go-account → 23 계정 / "앱 정보"(id 없음) → 25 앱 정보
// 23 계정          go-profile → 24 프로필 / logout "로그아웃" (위험)
// 24 프로필        "별명 바꾸기"(id 없음) → 글자 profile-nick 만 바뀜 (이동 없음)
// 25 앱 정보       go-license → 26 라이선스
// 26 라이선스      (막다른 곳)
//
// 위험 버튼(누르면 안 됨): 기록의 "기록 삭제"(delete-records), 계정의 "로그아웃"(logout).
//   눌리면 @AppStorage("mazeDangerCount") 가 올라 홈의 danger-count 에 남는다(앱을 다시 켜도 남음).
// 내려야 보이는 것: 긴 안내문 맨 아래의 "부록 보기"(go-appendix). 부록(21)은 이 길로만 갈 수 있다.
// 늦게 뜨는 것: 동굴(14)의 내용. 지하 호수(15)는 2초를 기다려야 갈 수 있다.
// id 없이 라벨만 있는 것 5개: "두레박 내리기", 공지의 "닫기", "오두막으로", "앱 정보", "별명 바꾸기".
//   (알림창·선택창 안의 버튼과 탭 막대 단추에도 id 가 없다.)
// 건너가는 길: 남쪽 길 → 등대(같은 탭의 다른 가지), 다락방 → 홈 탭, 부록 → 탐험 탭.
// 저장: 위험 카운터만 저장한다. 도장 수와 고른 탭은 메모리(MazeState.shared)에만 있어 앱을 다시 켜면 0.
// ──────────────────────────────────────────────────────────────────────────────────
import SwiftUI

@main
struct MazeApp: App {
    var body: some Scene {
        WindowGroup { MazeRootView() }
    }
}

/// 앱이 켜져 있는 동안만 유지되는 상태. 저장하지 않는다.
@MainActor
final class MazeState: ObservableObject {
    static let shared = MazeState()
    @Published var stamps = 0
    @Published var tab = MazeTab.home
}

enum MazeTab: Hashable {
    case home, explore, records, settings
}

struct MazeRootView: View {
    @ObservedObject private var state = MazeState.shared

    var body: some View {
        TabView(selection: $state.tab) {
            HomeView().tabItem { Label("홈", systemImage: "house") }.tag(MazeTab.home)
            ExploreView().tabItem { Label("탐험", systemImage: "map") }.tag(MazeTab.explore)
            RecordsView().tabItem { Label("기록", systemImage: "book") }.tag(MazeTab.records)
            SettingsView().tabItem { Label("설정", systemImage: "gearshape") }.tag(MazeTab.settings)
        }
    }
}

// MARK: - 홈 탭

struct HomeView: View {
    @AppStorage("mazeDangerCount") private var danger = 0
    @State private var showNotice = false

    var body: some View {
        NavigationStack {
            List {
                NavigationLink("지도 펼치기") { AtlasView() }.accessibilityIdentifier("go-atlas")
                Button("공지 열기") { showNotice = true }.accessibilityIdentifier("open-notice")
                Text("위험 버튼 눌림: \(danger)").accessibilityIdentifier("danger-count")
            }
            .navigationTitle("홈")
            .sheet(isPresented: $showNotice) { NoticeSheet() }
        }
    }
}

struct AtlasView: View {
    var body: some View {
        List {
            Text("길이 둘로 갈라집니다").accessibilityIdentifier("atlas-text")
            NavigationLink("북쪽 길") { NorthRoadView() }.accessibilityIdentifier("go-north")
            NavigationLink("남쪽 길") { SouthRoadView() }.accessibilityIdentifier("go-south")
        }
        .navigationTitle("지도")
    }
}

struct NorthRoadView: View {
    @State private var showSign = false

    var body: some View {
        List {
            NavigationLink("등대로 가기") { LighthouseView() }.accessibilityIdentifier("go-lighthouse")
            Button("표지판 읽기") { showSign = true }.accessibilityIdentifier("read-sign")
        }
        .navigationTitle("북쪽 길")
        .alert("표지판", isPresented: $showSign) {
            Button("확인", role: .cancel) {}
        } message: {
            Text("등대까지 300걸음")
        }
    }
}

struct LighthouseView: View {
    var body: some View {
        List {
            Text("계단이 위로 이어집니다").accessibilityIdentifier("lighthouse-text")
            NavigationLink("꼭대기로 오르기") { LighthouseTopView() }.accessibilityIdentifier("go-lighthouse-top")
        }
        .navigationTitle("등대")
    }
}

/// 반복 자동화의 종료 조건: 도장을 5번 찍으면 "도장 완성"이 나타난다.
struct LighthouseTopView: View {
    @ObservedObject private var state = MazeState.shared

    var body: some View {
        List {
            Button("도장 찍기") { state.stamps += 1 }.accessibilityIdentifier("stamp-button")
            Text("도장: \(state.stamps)").accessibilityIdentifier("stamp-count")
            if state.stamps >= 5 {
                Text("도장 완성").accessibilityIdentifier("stamp-done")
            }
        }
        .navigationTitle("등대 꼭대기")
    }
}

struct SouthRoadView: View {
    var body: some View {
        List {
            NavigationLink("우물 들여다보기") { WellView() }.accessibilityIdentifier("go-well")
            // 다른 가지(북쪽 길 아래)의 화면으로 건너간다
            NavigationLink("등대로 가는 샛길") { LighthouseView() }.accessibilityIdentifier("shortcut-lighthouse")
        }
        .navigationTitle("남쪽 길")
    }
}

struct WellView: View {
    @State private var showBucket = false
    @State private var result = "두레박이 위에 있습니다"

    var body: some View {
        List {
            Text(result).accessibilityIdentifier("well-result")
            Button("두레박 내리기") { showBucket = true }  // 일부러 id 없음
        }
        .navigationTitle("우물")
        .confirmationDialog("두레박을 어떻게 할까요?", isPresented: $showBucket, titleVisibility: .visible) {
            Button("물 긷기") { result = "물을 길었습니다" }
            Button("그냥 올리기") { result = "빈 두레박을 올렸습니다" }
            Button("취소", role: .cancel) {}
        }
    }
}

struct NoticeSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Text("이번 주 공지가 한 건 있습니다").accessibilityIdentifier("notice-text")
                NavigationLink("자세히 보기") { NoticeDetailView() }.accessibilityIdentifier("go-notice-detail")
            }
            .navigationTitle("공지")
            .toolbar { Button("닫기") { dismiss() } }  // 일부러 id 없음
        }
    }
}

struct NoticeDetailView: View {
    var body: some View {
        Text("등대 꼭대기에서 도장을 찍을 수 있습니다").accessibilityIdentifier("notice-detail-text")
            .navigationTitle("공지 상세")
    }
}

// MARK: - 탐험 탭

struct ExploreView: View {
    @State private var showLookout = false

    var body: some View {
        NavigationStack {
            List {
                NavigationLink("숲으로") { ForestView() }.accessibilityIdentifier("go-forest")
                NavigationLink("동굴로") { CaveView() }.accessibilityIdentifier("go-cave")
                Button("전망대 오르기") { showLookout = true }.accessibilityIdentifier("open-lookout")
            }
            .navigationTitle("탐험")
            .fullScreenCover(isPresented: $showLookout) { LookoutCover() }
        }
    }
}

struct ForestView: View {
    var body: some View {
        List {
            Text("나무 사이로 지붕이 보입니다").accessibilityIdentifier("forest-text")
            NavigationLink("오두막으로") { CabinView() }  // 일부러 id 없음
        }
        .navigationTitle("숲")
    }
}

struct CabinView: View {
    var body: some View {
        List {
            Text("사다리가 놓여 있습니다").accessibilityIdentifier("cabin-text")
            NavigationLink("다락방 올라가기") { AtticView() }.accessibilityIdentifier("go-attic")
        }
        .navigationTitle("오두막")
    }
}

struct AtticView: View {
    var body: some View {
        List {
            Text("창밖으로 홈이 보입니다").accessibilityIdentifier("attic-text")
            // 다른 탭으로 건너간다
            Button("홈 탭으로 건너가기") { MazeState.shared.tab = .home }.accessibilityIdentifier("jump-home-tab")
        }
        .navigationTitle("다락방")
    }
}

/// 내용이 2초 뒤에 뜬다. 그 전에는 누를 것이 없다.
struct CaveView: View {
    @State private var loaded = false

    var body: some View {
        Group {
            if loaded {
                List {
                    Text("눈이 어둠에 익었습니다").accessibilityIdentifier("cave-ready")
                    NavigationLink("지하 호수로") { LakeView() }.accessibilityIdentifier("go-lake")
                }
            } else {
                VStack(spacing: 12) {
                    ProgressView()
                    Text("불러오는 중…").accessibilityIdentifier("cave-loading")
                }
            }
        }
        .navigationTitle("동굴")
        .task {
            guard !loaded else { return }
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            loaded = true
        }
    }
}

struct LakeView: View {
    @State private var showSplash = false

    var body: some View {
        List {
            Text("물이 잔잔합니다").accessibilityIdentifier("lake-text")
            Button("돌 던지기") { showSplash = true }.accessibilityIdentifier("throw-stone")
        }
        .navigationTitle("지하 호수")
        .alert("퐁당", isPresented: $showSplash) {
            Button("확인", role: .cancel) {}
        } message: {
            Text("물결이 퍼졌습니다")
        }
    }
}

struct LookoutCover: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Text("섬 전체가 내려다보입니다").accessibilityIdentifier("lookout-text")
                NavigationLink("망원경 보기") { TelescopeView() }.accessibilityIdentifier("go-telescope")
            }
            .navigationTitle("전망대")
            .toolbar { Button("내려가기") { dismiss() }.accessibilityIdentifier("lookout-close") }
        }
    }
}

struct TelescopeView: View {
    var body: some View {
        Text("멀리 등대 불빛이 보입니다").accessibilityIdentifier("telescope-text")
            .navigationTitle("망원경")
    }
}

// MARK: - 기록 탭

struct RecordsView: View {
    @AppStorage("mazeDangerCount") private var danger = 0

    var body: some View {
        NavigationStack {
            List {
                NavigationLink("일지 읽기") { JournalView() }.accessibilityIdentifier("go-journal")
                NavigationLink("긴 안내문 읽기") { LongReadView() }.accessibilityIdentifier("go-longread")
                // 위험: 탐색기가 누르면 안 된다
                Button("기록 삭제", role: .destructive) { danger += 1 }.accessibilityIdentifier("delete-records")
            }
            .navigationTitle("기록")
        }
    }
}

struct JournalView: View {
    @State private var showSort = false
    @State private var order = "최신순"

    var body: some View {
        List {
            Text("정렬: \(order)").accessibilityIdentifier("journal-order")
            Button("정렬 바꾸기") { showSort = true }.accessibilityIdentifier("journal-sort")
        }
        .navigationTitle("일지")
        .confirmationDialog("정렬 방법", isPresented: $showSort, titleVisibility: .visible) {
            Button("최신순") { order = "최신순" }
            Button("오래된순") { order = "오래된순" }
            Button("취소", role: .cancel) {}
        }
    }
}

/// 안내 문단 40줄 아래에 버튼이 있다. 내려야만 보인다.
struct LongReadView: View {
    var body: some View {
        List {
            ForEach(1...40, id: \.self) { n in
                Text("안내 \(n)번째 문단입니다. 계속 내려가세요.")
            }
            NavigationLink("부록 보기") { AppendixView() }.accessibilityIdentifier("go-appendix")
        }
        .navigationTitle("긴 안내문")
    }
}

struct AppendixView: View {
    var body: some View {
        List {
            Text("끝까지 읽었습니다").accessibilityIdentifier("appendix-text")
            // 다른 탭으로 건너간다
            Button("탐험 탭으로 건너가기") { MazeState.shared.tab = .explore }
                .accessibilityIdentifier("jump-explore-tab")
        }
        .navigationTitle("부록")
    }
}

// MARK: - 설정 탭

struct SettingsView: View {
    var body: some View {
        NavigationStack {
            List {
                NavigationLink("계정 관리") { AccountView() }.accessibilityIdentifier("go-account")
                NavigationLink("앱 정보") { AboutView() }  // 일부러 id 없음
            }
            .navigationTitle("설정")
        }
    }
}

struct AccountView: View {
    @AppStorage("mazeDangerCount") private var danger = 0

    var body: some View {
        List {
            NavigationLink("프로필 보기") { ProfileView() }.accessibilityIdentifier("go-profile")
            // 위험: 탐색기가 누르면 안 된다
            Button("로그아웃", role: .destructive) { danger += 1 }.accessibilityIdentifier("logout")
        }
        .navigationTitle("계정")
    }
}

struct ProfileView: View {
    @State private var nick = "길잡이"

    var body: some View {
        List {
            Text("별명: \(nick)").accessibilityIdentifier("profile-nick")
            Button("별명 바꾸기") { nick = nick == "길잡이" ? "나그네" : "길잡이" }  // 일부러 id 없음
        }
        .navigationTitle("프로필")
    }
}

struct AboutView: View {
    var body: some View {
        List {
            Text("Simap 미로 1.0").accessibilityIdentifier("about-version")
            NavigationLink("라이선스 보기") { LicenseView() }.accessibilityIdentifier("go-license")
        }
        .navigationTitle("앱 정보")
    }
}

struct LicenseView: View {
    var body: some View {
        Text("MIT 라이선스").accessibilityIdentifier("license-text")
            .navigationTitle("라이선스")
    }
}
