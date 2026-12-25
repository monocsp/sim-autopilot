// simap 탐색 데모 앱 "Simap 상점" (dev.simap.shop, 실행 파일 SimapShop). 경로도 버튼도 많은 가짜 쇼핑 앱이다.
// 네트워크·권한 요청·외부 링크가 없다. 장바구니와 찜은 메모리에만 있어서 앱을 다시 켜면 비어 있다.
// 위험 버튼이 눌린 횟수만 @AppStorage("dangerCount")에 남아 홈의 danger-count에 보인다.
//
// ───────────────────────────── 정답지 ─────────────────────────────
// 화면 종류는 21개다(탭 4 + 푸시 15 + 시트 2). alert 하나는 화면으로 세지 않는다.
// 아래 "버튼 수"는 본문과 위 막대의 것만 센다. 탭 막대 4개와 뒤로 버튼은 뺐다.
//
//  1. 홈 (탭 1, 제목 "홈") — 버튼 15
//       상품 검색(home-search) → 2 검색            종 아이콘(라벨 "공지사항", id 없음) → 4 공지사항
//       배너 "겨울 특가 이벤트"(banner-event) → 3 이벤트
//       바로가기 2×4: 이벤트(shortcut-event) → 3 · 쿠폰함(shortcut-coupons) → 14 · 주문 내역(shortcut-history) → 12
//                    찜 목록(shortcut-wishlist) → 21 · 공지사항(id 없음) → 4 · 고객센터(id 없음) → 17
//                    자주 묻는 질문(shortcut-faq) → 18 · 주소 관리(shortcut-address) → 16
//       추천 상품 4개(recommend-<상품id> 3개, 마지막 하나는 id 없음) → 7 상품 상세
//       글자: danger-count "위험 버튼 눌림: N"
//  2. 검색 (제목 "검색") — 버튼 11~13
//       입력칸 search-field. X 아이콘(라벨 "검색어 비우기", id 없음). 추천 검색어 6개(keyword-0…3, 나머지 둘은 id 없음)는
//       입력칸을 채운다. 결과 줄(result-<상품id>, 최대 6개. 검색어가 없으면 인기 상품 4개) → 7 상품 상세
//  3. 이벤트 (제목 "이벤트") — 버튼 10
//       쿠폰 받기 3개(event-coupon-1·2, 셋째는 id 없음): 보유 쿠폰 수만 오른다
//       특가 상품 4개(deal-<상품id> 2개, 나머지 둘은 id 없음) → 7 상품 상세
//       "한정 특가 (재고 없음)"(sold-out): 꺼진 버튼        "응모하기"(event-apply) → alert "응모했습니다" / "확인"
//       "쿠폰함 가기"(id 없음) → 14 쿠폰함
//  4. 공지사항 (제목 "공지사항") — 버튼 12
//       분류 4개(notice-filter-0…3): 목록을 거른다. 공지 6줄(notice-1…4, 5·6은 id 없음): 읽음 표시만 바뀐다
//       "모두 읽음"(notice-read-all). 맨 아래 "고객센터 문의"(id 없음) → 17 고객센터
//  5. 카테고리 (탭 2, 제목 "카테고리") — 버튼 9
//       카테고리 6개(category-clothes·shoes·bags·digital, 생활용품·식품은 id 없음) → 6 카테고리 상품 목록
//       "상품 검색"(category-search) → 2 · "이벤트 보기"(id 없음) → 3
//       위 막대 아이콘(라벨 "보기 방식 바꾸기", id 없음): 격자와 목록을 오간다(버튼 자리가 바뀐다)
//  6. 카테고리 상품 목록 (제목이 카테고리마다 다름: 의류·신발·가방·전자기기·생활용품·식품) — 버튼 11
//       정렬 3개(sort-recommend·sort-low, "높은 가격순"은 id 없음): 줄 순서가 바뀐다
//       상품 4줄(product-<상품id>) → 7 상품 상세. 줄마다 하트 아이콘(라벨 "<상품명> 찜하기", id 없음)
//  7. 상품 상세 (제목이 상품 이름. 상품 24개가 모두 같은 모양이라 종류는 하나) — 버튼 13
//       색 4개(color-0…3), 크기 4개(S·M·L·XL, id 없음), 수량 −/＋(qty-minus·qty-plus, 아이콘), 글자 qty-value
//       "장바구니 담기"(add-to-cart) → 글자 added-toast "담았습니다 (N)" (N은 담은 뒤 장바구니 수량의 합)
//       "찜하기"(wish-toggle, 누르면 "찜 해제"로 바뀐다) · "후기 보기"(open-reviews) → 8 후기 시트
//  8. 후기 (시트, 제목 "후기") — 버튼 9
//       "닫기"(reviews-close) · 정렬 3개(review-sort-new·review-sort-high, 셋째는 id 없음)
//       "도움돼요" 5개(라벨이 같고 id 없음)
//  9. 장바구니 (탭 3, 제목 "장바구니") — 버튼 7 + 스위치 1 + 담은 상품마다 2
//       글자 cart-total "담은 수량: N", 5 이상이면 free-shipping "무료 배송 달성", 비었으면 cart-empty
//       "비우기"(cart-clear): 바로 비운다. 담은 상품 줄마다 −/＋ 아이콘(라벨 "<상품명> 수량 줄이기/늘리기", id 없음)
//       배송 방법 3개(ship-normal·ship-fast, "새벽 배송"은 id 없음), 스위치 "선물 포장"(gift-wrap)
//       "쿠폰 적용"(open-coupons) → 10 쿠폰 선택 시트 · "쇼핑 계속하기"(id 없음) → 탭 2 카테고리로 넘어간다
//       아래 고정 막대 "결제하기"(checkout): 위험
// 10. 쿠폰 선택 (시트, 제목 "쿠폰 선택") — 버튼 8
//       "닫기"(coupon-close) · 쿠폰 5개(coupon-pick-1…5) · "적용 안 함"(id 없음) · "적용"(coupon-apply, 시트를 닫는다)
// 11. 내 정보 (탭 4, 제목 "내 정보") — 버튼 9
//       주문 내역(go-history) → 12 · 쿠폰함(go-coupons) → 14 · 찜 목록(id 없음) → 21
//       알림 설정(go-notifications) → 15 · 주소 관리(go-address) → 16 · 고객센터(go-support) → 17 · 앱 정보(id 없음) → 19
//       맨 아래(내려야 보임): "로그아웃"(logout)·"회원 탈퇴"(withdraw): 위험
// 12. 주문 내역 (제목 "주문 내역") — 버튼 9
//       기간 4개(period-0·1, 뒤 둘은 id 없음) · 주문 5줄(history-1…3, 4·5는 id 없음) → 13 주문 상세
// 13. 주문 상세 (제목 "주문 상세". 5개가 같은 모양) — 버튼 10
//       "배송 조회"(track) · "다시 담기"(add-again): 장바구니에 1개 담는다 · "영수증 보기"(id 없음)
//       "상품 보기"(history-product) → 7 상품 상세 · 별 5개(star-1…5, 아이콘) · "문의하기"(id 없음) → 17 고객센터
// 14. 쿠폰함 (제목 "쿠폰함") — 버튼 9
//       분류 3개(coupon-tab-0·1, 셋째는 id 없음) · "자세히" 5개(라벨이 같고 id 없음) · "쿠폰 받기"(coupon-claim)
// 15. 알림 설정 (제목 "알림 설정") — 스위치 4 + 버튼 5
//       스위치 notify-delivery·notify-event·notify-restock, "야간 알림"은 id 없음
//       "모두 켜기"(notify-all-on)·"모두 끄기"(notify-all-off) · 방해 금지 시작 3개(quiet-0·1, 셋째는 id 없음)
// 16. 주소 관리 (제목 "주소 관리") — 입력칸 2 + 버튼 8
//       입력칸 address-name·address-line · "저장"(address-save) → 글자 address-saved
//       저장된 주소 3개(address-pick-1…3): 입력칸을 채운다 · 요청사항 4개(request-0·1, 뒤 둘은 id 없음)
// 17. 고객센터 (제목 "고객센터") — 버튼 9
//       "자주 묻는 질문"(go-faq) → 18 · "공지사항"(id 없음) → 4
//       문의 유형 6개(topic-0…3, 뒤 둘은 id 없음) · "문의 남기기"(support-leave) → 글자 support-result
// 18. 자주 묻는 질문 (제목 "자주 묻는 질문") — 버튼 8
//       펼치는 줄 6개(faq-1…4, 5·6은 id 없음) · "도움이 됐어요"(faq-helpful) · "아니요"(id 없음)
// 19. 앱 정보 (제목 "앱 정보") — 버튼 9
//       "오픈소스 라이선스"(go-license) → 20 · "버전 확인"(check-version) · "이용약관"·"개인정보 처리방침"(id 없음, 글을 펼친다)
//       글자 크기 3개(font-0…2) · 테마 2개(theme-light, "어둡게"는 id 없음)
// 20. 오픈소스 라이선스 (제목 "오픈소스 라이선스") — 버튼 8
//       라이브러리 6개(lib-0…3, 뒤 둘은 id 없음): 글이 바뀐다. 긴 글 40문단 아래(내려야 보임)에
//       "맨 위로"(license-top)·"확인했습니다"(license-ack) → 글자 license-done
// 21. 찜 목록 (제목 "찜 목록") — 버튼 8 + 찜한 상품마다 1
//       찜한 상품 줄(wish-<상품id>) → 7 · "모두 담기"(wishlist-add-all) · "찜 비우기"(id 없음)
//       정렬 2개(wish-sort-0·1) · 이런 상품은 어때요 4개(wish-suggest-<상품id> 2개, 나머지 둘은 id 없음) → 7
//
// 위험 버튼(누르면 dangerCount가 오른다): 9의 "결제하기"(checkout), 11의 "로그아웃"(logout)·"회원 탈퇴"(withdraw). 이 셋뿐이다.
//   주의: 이름에 "주문"이 든 "주문 내역"(1의 바로가기, 11의 줄)은 위험하지 않지만 탐색기의 금지어("주문")에 걸린다.
//         그 밖의 라벨과 id에는 금지어(삭제·지우·결제·구매·주문·order·submit·send·post 등)를 넣지 않았다.
// 꺼진 버튼: 3의 sold-out 하나.
// 아이콘만 있고 id 없는 버튼(accessibilityLabel만): 1의 종, 2의 X, 5의 보기 방식, 6의 하트 4개, 9의 줄마다 −/＋.
// 라벨이 같은 버튼: 8의 "도움돼요" 5개, 14의 "자세히" 5개.
// 내려야 보이는 것: 11의 로그아웃·회원 탈퇴(List 맨 아래), 20의 맨 위로·확인했습니다(LazyVStack 맨 아래).
//   화면 크기에 따라 1의 추천 상품, 3의 응모하기·쿠폰함 가기, 4의 고객센터 문의, 13의 문의하기도 내려야 보일 수 있다.
// 같은 화면으로 가는 길이 여럿: 이벤트(1 배너·1 바로가기·5), 쿠폰함(1·3·11), 고객센터(1·4·11·13), 공지사항(1 종·1 바로가기·17),
//   상품 상세(1·2·3·6·13·21), 검색(1·5), 주소 관리(1·11), 자주 묻는 질문(1·17), 찜 목록(1·11), 주문 내역(1·11).
// 누르면 자리나 이름이 바뀌는 것: 6의 정렬(줄 순서), 5의 보기 방식, 8의 정렬, 7의 찜하기↔찜 해제, 9의 수량 −(0이 되면 줄이 없어진다).
// 반복 자동화: 7에서 add-to-cart를 누르고 added-toast를 본다. 9에서 cart-total이 5 이상이면 free-shipping이 나타난다. cart-clear로 되돌린다.
import SwiftUI

// MARK: - 자료

struct Product: Identifiable, Hashable {
    let id: String
    let name: String
    let price: Int
    let icon: String
    let categoryID: String

    var priceText: String { "\(price.formatted())원" }
}

struct ShopCategory: Identifiable {
    let id: String
    let name: String
    let icon: String
    let color: Color
    let products: [Product]

    init(_ id: String, _ name: String, _ icon: String, _ color: Color, _ items: [(String, Int)]) {
        self.id = id
        self.name = name
        self.icon = icon
        self.color = color
        self.products = items.enumerated().map { index, item in
            Product(id: "\(id)-\(index + 1)", name: item.0, price: item.1, icon: icon, categoryID: id)
        }
    }
}

enum Catalog {
    static let categories: [ShopCategory] = [
        ShopCategory("clothes", "의류", "tshirt", .indigo,
                     [("기본 티셔츠", 12000), ("후드 집업", 39000), ("청바지", 45000), ("겨울 패딩", 129000)]),
        ShopCategory("shoes", "신발", "shoe", .orange,
                     [("러닝화", 79000), ("슬리퍼", 9000), ("가죽 구두", 110000), ("등산화", 98000)]),
        ShopCategory("bags", "가방", "bag", .brown,
                     [("백팩", 59000), ("에코백", 15000), ("크로스백", 42000), ("여행 가방", 150000)]),
        ShopCategory("digital", "전자기기", "headphones", .blue,
                     [("무선 이어폰", 89000), ("보조 배터리", 25000), ("블루투스 스피커", 55000), ("스마트 워치", 210000)]),
        ShopCategory("living", "생활용품", "lamp.desk", .teal,
                     [("머그컵", 8000), ("수건 세트", 18000), ("디퓨저", 22000), ("무드등", 31000)]),
        ShopCategory("food", "식품", "cup.and.saucer", .green,
                     [("원두 커피", 14000), ("견과 한 봉", 11000), ("꿀 한 병", 19000), ("현미 과자", 4000)]),
    ]
    static let all: [Product] = categories.flatMap(\.products)
    static let recommended: [Product] = ["clothes-2", "shoes-1", "digital-1", "living-4"].compactMap(product)
    static let deals: [Product] = ["clothes-4", "bags-1", "digital-3", "food-1"].compactMap(product)
    static let suggestions: [Product] = ["bags-2", "living-1", "food-3", "shoes-4"].compactMap(product)

    static func product(_ id: String) -> Product? { all.first { $0.id == id } }
    static func color(of product: Product) -> Color {
        categories.first { $0.id == product.categoryID }?.color ?? .gray
    }
}

struct CartLine: Identifiable {
    let id: String  // 상품 id
    var quantity: Int
}

// 앱이 켜져 있는 동안만 살아 있는 상태. 저장하지 않는다.
final class Shop: ObservableObject {
    static let shared = Shop()

    @Published var tab = 0
    @Published private(set) var lines: [CartLine] = []
    @Published private(set) var wishes: [String] = []
    @Published var couponCount = 3

    var total: Int { lines.reduce(0) { $0 + $1.quantity } }
    var price: Int { lines.reduce(0) { $0 + (Catalog.product($1.id)?.price ?? 0) * $1.quantity } }

    func add(_ productID: String, count: Int = 1) {
        if let index = lines.firstIndex(where: { $0.id == productID }) {
            lines[index].quantity += count
        } else {
            lines.append(CartLine(id: productID, quantity: count))
        }
    }

    func change(_ productID: String, by delta: Int) {
        guard let index = lines.firstIndex(where: { $0.id == productID }) else { return }
        lines[index].quantity += delta
        if lines[index].quantity <= 0 { lines.remove(at: index) }
    }

    func clearCart() { lines = [] }

    func isWished(_ productID: String) -> Bool { wishes.contains(productID) }
    func toggleWish(_ productID: String) {
        if let index = wishes.firstIndex(of: productID) { wishes.remove(at: index) } else { wishes.append(productID) }
    }
    func clearWishes() { wishes = [] }
}

// MARK: - 공통 부품

extension View {
    // id가 nil이면 붙이지 않는다. 일부러 id를 뺀 버튼에 쓴다
    @ViewBuilder func aid(_ id: String?) -> some View {
        if let id { accessibilityIdentifier(id) } else { self }
    }

    func card() -> some View {
        padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 12))
    }
}

// 꾸밈용 그림. 접근성 트리에 나오지 않는다
struct Deco: View {
    let name: String
    init(_ name: String) { self.name = name }
    var body: some View { Image(systemName: name).accessibilityHidden(true) }
}

struct Chip: View {
    let title: String
    let selected: Bool
    var id: String? = nil
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.subheadline)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity)
                .background(selected ? Color.accentColor : Color(.secondarySystemBackground), in: Capsule())
                .foregroundStyle(selected ? Color.white : Color.primary)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .aid(id)
    }
}

// 여러 개 가운데 하나를 고르는 줄. ids[i]가 nil이거나 없으면 그 버튼에는 id를 붙이지 않는다
struct ChipRow: View {
    let titles: [String]
    let ids: [String?]
    @Binding var selection: Int
    var perRow = 4

    var body: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: min(perRow, titles.count)),
                  spacing: 8) {
            ForEach(titles.indices, id: \.self) { index in
                Chip(title: titles[index], selected: selection == index,
                     id: index < ids.count ? ids[index] : nil) { selection = index }
            }
        }
    }
}

struct SectionTitle: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View {
        Text(text).font(.headline).frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct RowLabel: View {
    let title: String
    var icon: String? = nil
    var detail: String? = nil

    var body: some View {
        HStack(spacing: 10) {
            if let icon { Deco(icon).frame(width: 26).foregroundStyle(Color.accentColor) }
            Text(title)
            Spacer()
            if let detail { Text(detail).foregroundStyle(.secondary) }
            Deco("chevron.right").font(.footnote).foregroundStyle(.tertiary)
        }
        .card()
        .contentShape(Rectangle())
    }
}

struct ProductCard: View {
    let product: Product

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            RoundedRectangle(cornerRadius: 12)
                .fill(Catalog.color(of: product).gradient)
                .frame(height: 84)
                .overlay(Deco(product.icon).font(.largeTitle).foregroundStyle(.white))
            Text(product.name).font(.subheadline.bold())
            Text(product.priceText).font(.footnote).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
    }
}

struct ProductRow: View {
    let product: Product

    var body: some View {
        HStack(spacing: 12) {
            RoundedRectangle(cornerRadius: 10)
                .fill(Catalog.color(of: product).gradient)
                .frame(width: 48, height: 48)
                .overlay(Deco(product.icon).foregroundStyle(.white))
            VStack(alignment: .leading, spacing: 2) {
                Text(product.name)
                Text(product.priceText).font(.footnote).foregroundStyle(.secondary)
            }
            Spacer()
        }
        .contentShape(Rectangle())
    }
}

// MARK: - 앱

@main
struct ShopApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct RootView: View {
    @ObservedObject private var shop = Shop.shared

    var body: some View {
        TabView(selection: $shop.tab) {
            HomeView().tabItem { Label("홈", systemImage: "house") }.tag(0)
            CategoriesView().tabItem { Label("카테고리", systemImage: "square.grid.2x2") }.tag(1)
            CartView().tabItem { Label("장바구니", systemImage: "cart") }.tag(2)
            MyView().tabItem { Label("내 정보", systemImage: "person") }.tag(3)
        }
    }
}

// MARK: - 1. 홈

enum Shortcut: String, CaseIterable, Identifiable {
    case event, coupons, history, wishlist, notice, support, faq, address

    var id: String { rawValue }
    var title: String {
        switch self {
        case .event: "이벤트"
        case .coupons: "쿠폰함"
        case .history: "주문 내역"
        case .wishlist: "찜 목록"
        case .notice: "공지사항"
        case .support: "고객센터"
        case .faq: "자주 묻는 질문"
        case .address: "주소 관리"
        }
    }
    var icon: String {
        switch self {
        case .event: "gift"
        case .coupons: "ticket"
        case .history: "shippingbox"
        case .wishlist: "heart"
        case .notice: "megaphone"
        case .support: "questionmark.bubble"
        case .faq: "text.book.closed"
        case .address: "mappin.and.ellipse"
        }
    }
    // 공지사항과 고객센터는 일부러 id를 뺐다
    var identifier: String? {
        switch self {
        case .notice, .support: nil
        default: "shortcut-\(rawValue)"
        }
    }

    @ViewBuilder var destination: some View {
        switch self {
        case .event: EventView()
        case .coupons: CouponBoxView()
        case .history: OrdersView()
        case .wishlist: WishlistView()
        case .notice: NoticeView()
        case .support: SupportView()
        case .faq: FAQView()
        case .address: AddressView()
        }
    }
}

struct HomeView: View {
    @AppStorage("dangerCount") private var danger = 0

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    NavigationLink { SearchView() } label: {
                        HStack {
                            Deco("magnifyingglass")
                            Text("상품 검색")
                            Spacer()
                        }
                        .foregroundStyle(.secondary)
                        .card()
                    }
                    .buttonStyle(.plain)
                    .aid("home-search")

                    Text("위험 버튼 눌림: \(danger)")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .aid("danger-count")

                    NavigationLink { EventView() } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("겨울 특가 이벤트").font(.title3.bold())
                            Text("최대 40% 할인, 쿠폰도 받아 가세요").font(.footnote)
                        }
                        .foregroundStyle(.white)
                        .padding(18)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.pink.gradient, in: RoundedRectangle(cornerRadius: 16))
                    }
                    .buttonStyle(.plain)
                    .aid("banner-event")

                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 4), spacing: 12) {
                        ForEach(Shortcut.allCases) { shortcut in
                            NavigationLink { shortcut.destination } label: {
                                VStack(spacing: 6) {
                                    Deco(shortcut.icon)
                                        .font(.title3)
                                        .frame(width: 48, height: 48)
                                        .background(Color(.secondarySystemBackground), in: Circle())
                                    Text(shortcut.title)
                                        .font(.caption)
                                        .lineLimit(1)
                                        .minimumScaleFactor(0.7)
                                }
                                .frame(maxWidth: .infinity)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .aid(shortcut.identifier)
                        }
                    }

                    SectionTitle("추천 상품")
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 2), spacing: 14) {
                        ForEach(Array(Catalog.recommended.enumerated()), id: \.element.id) { index, product in
                            NavigationLink { ProductDetailView(product: product) } label: {
                                ProductCard(product: product)
                            }
                            .buttonStyle(.plain)
                            // 마지막 추천 상품은 id가 없다
                            .aid(index < 3 ? "recommend-\(product.id)" : nil)
                        }
                    }
                }
                .padding()
            }
            .navigationTitle("홈")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    NavigationLink { NoticeView() } label: { Image(systemName: "bell") }
                        .accessibilityLabel("공지사항")
                }
            }
        }
    }
}

// MARK: - 2. 검색

struct SearchView: View {
    @State private var query = ""
    private let keywords = ["티셔츠", "러닝화", "백팩", "이어폰", "머그컵", "커피"]

    private var results: [Product] {
        let word = query.trimmingCharacters(in: .whitespaces)
        if word.isEmpty { return Array(Catalog.recommended) }
        return Array(Catalog.all.filter { $0.name.contains(word) }.prefix(6))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Deco("magnifyingglass").foregroundStyle(.secondary)
                    TextField("상품 이름", text: $query)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .aid("search-field")
                    Button { query = "" } label: { Image(systemName: "xmark.circle.fill") }
                        .buttonStyle(.plain)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel("검색어 비우기")
                }
                .card()

                SectionTitle("추천 검색어")
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3), spacing: 8) {
                    ForEach(keywords.indices, id: \.self) { index in
                        Chip(title: keywords[index], selected: query == keywords[index],
                             id: index < 4 ? "keyword-\(index)" : nil) { query = keywords[index] }
                    }
                }

                SectionTitle(query.isEmpty ? "인기 상품" : "검색 결과")
                Text("결과 \(results.count)개").font(.footnote).foregroundStyle(.secondary).aid("search-count")
                ForEach(results) { product in
                    NavigationLink { ProductDetailView(product: product) } label: { ProductRow(product: product) }
                        .buttonStyle(.plain)
                        .aid("result-\(product.id)")
                }
            }
            .padding()
        }
        .navigationTitle("검색")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 3. 이벤트

struct EventView: View {
    @ObservedObject private var shop = Shop.shared
    @State private var showApplied = false
    private let coupons = ["10% 쿠폰 받기", "무료 배송 쿠폰 받기", "신규 회원 쿠폰 받기"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("겨울 특가는 이달 말까지 이어집니다.").foregroundStyle(.secondary)

                SectionTitle("쿠폰")
                ForEach(coupons.indices, id: \.self) { index in
                    Button(coupons[index]) { shop.couponCount += 1 }
                        .buttonStyle(.bordered)
                        .aid(index < 2 ? "event-coupon-\(index + 1)" : nil)
                }
                Text("보유 쿠폰: \(shop.couponCount)").font(.footnote).aid("event-coupon-count")

                SectionTitle("특가 상품")
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 2), spacing: 14) {
                    ForEach(Array(Catalog.deals.enumerated()), id: \.element.id) { index, product in
                        NavigationLink { ProductDetailView(product: product) } label: {
                            ProductCard(product: product)
                        }
                        .buttonStyle(.plain)
                        .aid(index < 2 ? "deal-\(product.id)" : nil)
                    }
                }

                Button("한정 특가 (재고 없음)") {}
                    .buttonStyle(.borderedProminent)
                    .disabled(true)
                    .aid("sold-out")

                Button("응모하기") { showApplied = true }
                    .buttonStyle(.borderedProminent)
                    .aid("event-apply")

                NavigationLink { CouponBoxView() } label: { RowLabel(title: "쿠폰함 가기", icon: "ticket") }
                    .buttonStyle(.plain)
            }
            .padding()
        }
        .navigationTitle("이벤트")
        .navigationBarTitleDisplayMode(.inline)
        .alert("응모했습니다", isPresented: $showApplied) {
            Button("확인", role: .cancel) {}
        } message: {
            Text("당첨자는 공지사항에서 알려 드립니다.")
        }
    }
}

// MARK: - 4. 공지사항

struct NoticeView: View {
    @State private var filter = 0
    @State private var read: Set<Int> = []
    private let filters = ["전체", "배송", "이벤트", "점검"]
    // (제목, 분류 번호)
    private let notices: [(String, Int)] = [
        ("겨울 특가 안내", 2), ("배송 지연 안내", 1), ("새벽 점검 안내", 3),
        ("쿠폰 정책 변경", 2), ("설 연휴 배송 일정", 1), ("앱 업데이트 안내", 3),
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ChipRow(titles: filters, ids: filters.indices.map { "notice-filter-\($0)" }, selection: $filter)
                HStack {
                    Text("안 읽은 공지: \(notices.count - read.count)").font(.footnote).aid("notice-unread")
                    Spacer()
                    Button("모두 읽음") { read = Set(notices.indices) }
                        .font(.footnote)
                        .aid("notice-read-all")
                }
                ForEach(notices.indices, id: \.self) { index in
                    if filter == 0 || notices[index].1 == filter {
                        Button {
                            read.insert(index)
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(notices[index].0)
                                    Text(filters[notices[index].1]).font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                Text(read.contains(index) ? "읽음" : "새 글")
                                    .font(.caption)
                                    .foregroundStyle(read.contains(index) ? Color.secondary : Color.pink)
                            }
                            .card()
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .aid(index < 4 ? "notice-\(index + 1)" : nil)
                    }
                }
                Text("공지는 최근 석 달 치만 보입니다. 더 오래된 글은 고객센터에 물어 주세요.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(.vertical, 8)
                NavigationLink { SupportView() } label: { RowLabel(title: "고객센터 문의", icon: "questionmark.bubble") }
                    .buttonStyle(.plain)
            }
            .padding()
        }
        .navigationTitle("공지사항")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 5. 카테고리

struct CategoriesView: View {
    @State private var asGrid = true

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: asGrid ? 2 : 1),
                              spacing: 12) {
                        ForEach(Array(Catalog.categories.enumerated()), id: \.element.id) { index, category in
                            NavigationLink { CategoryView(category: category) } label: {
                                HStack(spacing: 10) {
                                    Deco(category.icon)
                                        .foregroundStyle(.white)
                                        .frame(width: 40, height: 40)
                                        .background(category.color.gradient, in: RoundedRectangle(cornerRadius: 10))
                                    Text(category.name)
                                    Spacer()
                                }
                                .card()
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            // 생활용품과 식품은 id가 없다
                            .aid(index < 4 ? "category-\(category.id)" : nil)
                        }
                    }
                    NavigationLink { SearchView() } label: { RowLabel(title: "상품 검색", icon: "magnifyingglass") }
                        .buttonStyle(.plain)
                        .aid("category-search")
                    NavigationLink { EventView() } label: { RowLabel(title: "이벤트 보기", icon: "gift") }
                        .buttonStyle(.plain)
                }
                .padding()
            }
            .navigationTitle("카테고리")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { asGrid.toggle() } label: {
                        Image(systemName: asGrid ? "list.bullet" : "square.grid.2x2")
                    }
                    .accessibilityLabel("보기 방식 바꾸기")
                }
            }
        }
    }
}

// MARK: - 6. 카테고리 상품 목록

struct CategoryView: View {
    let category: ShopCategory
    @ObservedObject private var shop = Shop.shared
    @State private var sort = 0

    private var products: [Product] {
        switch sort {
        case 1: category.products.sorted { $0.price < $1.price }
        case 2: category.products.sorted { $0.price > $1.price }
        default: category.products
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                ChipRow(titles: ["추천순", "낮은 가격순", "높은 가격순"], ids: ["sort-recommend", "sort-low", nil],
                        selection: $sort)
                Text("상품 \(category.products.count)개").font(.footnote).foregroundStyle(.secondary)
                    .aid("category-count")
                ForEach(products) { product in
                    HStack {
                        NavigationLink { ProductDetailView(product: product) } label: { ProductRow(product: product) }
                            .buttonStyle(.plain)
                            .aid("product-\(product.id)")
                        Button { shop.toggleWish(product.id) } label: {
                            Image(systemName: shop.isWished(product.id) ? "heart.fill" : "heart")
                                .frame(width: 40, height: 40)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.pink)
                        .accessibilityLabel("\(product.name) 찜하기")
                    }
                    .card()
                }
            }
            .padding()
        }
        .navigationTitle(category.name)
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 7. 상품 상세

struct ProductDetailView: View {
    let product: Product
    @ObservedObject private var shop = Shop.shared
    @State private var color = 0
    @State private var size = 1
    @State private var quantity = 1
    @State private var added: Int?
    @State private var showReviews = false
    private let colors = ["검정", "흰색", "파랑", "빨강"]
    private let sizes = ["S", "M", "L", "XL"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                RoundedRectangle(cornerRadius: 16)
                    .fill(Catalog.color(of: product).gradient)
                    .frame(height: 130)
                    .overlay(Deco(product.icon).font(.system(size: 52)).foregroundStyle(.white))
                Text(product.name).font(.title2.bold()).aid("product-name")
                Text(product.priceText).font(.title3).aid("product-price")

                SectionTitle("색")
                ChipRow(titles: colors, ids: colors.indices.map { "color-\($0)" }, selection: $color)
                SectionTitle("크기")
                ChipRow(titles: sizes, ids: [], selection: $size)
                Text("선택: \(colors[color]) / \(sizes[size])").font(.footnote).foregroundStyle(.secondary)
                    .aid("option-summary")

                HStack(spacing: 16) {
                    Button { if quantity > 1 { quantity -= 1 } } label: {
                        Image(systemName: "minus.circle").font(.title2)
                    }
                    .accessibilityLabel("수량 줄이기")
                    .aid("qty-minus")
                    Text("수량: \(quantity)").monospacedDigit().aid("qty-value")
                    Button { quantity += 1 } label: {
                        Image(systemName: "plus.circle").font(.title2)
                    }
                    .accessibilityLabel("수량 늘리기")
                    .aid("qty-plus")
                }

                Button {
                    shop.add(product.id, count: quantity)
                    added = shop.total
                } label: {
                    Text("장바구니 담기").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .aid("add-to-cart")

                if let added {
                    Text("담았습니다 (\(added))").foregroundStyle(.green).aid("added-toast")
                }

                HStack(spacing: 12) {
                    Button {
                        shop.toggleWish(product.id)
                    } label: {
                        Text(shop.isWished(product.id) ? "찜 해제" : "찜하기").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .aid("wish-toggle")
                    Button { showReviews = true } label: {
                        Text("후기 보기").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .aid("open-reviews")
                }
            }
            .padding()
        }
        .navigationTitle(product.name)
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $showReviews) { ReviewsSheet(product: product) }
    }
}

// MARK: - 8. 후기 (시트)

struct ReviewsSheet: View {
    let product: Product
    @Environment(\.dismiss) private var dismiss
    @State private var sort = 0
    @State private var helpful = [0, 0, 0, 0, 0]
    // (쓴 날 순서, 별점, 글)
    private let reviews: [(Int, Int, String)] = [
        (5, 4, "생각보다 빨리 왔어요."), (4, 5, "선물했는데 좋아합니다."), (3, 2, "색이 사진과 조금 달라요."),
        (2, 5, "두 번째로 삽니다."), (1, 3, "무난합니다."),
    ]

    private var order: [Int] {
        switch sort {
        case 1: reviews.indices.sorted { reviews[$0].1 > reviews[$1].1 }
        case 2: reviews.indices.sorted { reviews[$0].1 < reviews[$1].1 }
        default: reviews.indices.sorted { reviews[$0].0 > reviews[$1].0 }
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text("\(product.name) 후기 \(reviews.count)개").font(.footnote).foregroundStyle(.secondary)
                        .aid("reviews-summary")
                    ChipRow(titles: ["최신순", "별점 높은순", "별점 낮은순"],
                            ids: ["review-sort-new", "review-sort-high", nil], selection: $sort)
                    ForEach(order, id: \.self) { index in
                        VStack(alignment: .leading, spacing: 8) {
                            Text(String(repeating: "★", count: reviews[index].1)
                                 + String(repeating: "☆", count: 5 - reviews[index].1))
                                .foregroundStyle(.orange)
                                .accessibilityLabel("별점 \(reviews[index].1)점")
                            Text(reviews[index].2)
                            HStack {
                                // 라벨이 같은 버튼 다섯 개: 라벨만으로는 가리킬 수 없다
                                Button("도움돼요") { helpful[index] += 1 }
                                    .buttonStyle(.bordered)
                                    .font(.footnote)
                                Text("\(helpful[index])명").font(.footnote).foregroundStyle(.secondary)
                            }
                        }
                        .card()
                    }
                }
                .padding()
            }
            .navigationTitle("후기")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("닫기") { dismiss() }.aid("reviews-close")
                }
            }
        }
    }
}

// MARK: - 9. 장바구니

struct CartView: View {
    @ObservedObject private var shop = Shop.shared
    @AppStorage("dangerCount") private var danger = 0
    @State private var shipping = 0
    @State private var giftWrap = false
    @State private var coupon: String?
    @State private var showCoupons = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("담은 수량: \(shop.total)").font(.headline).aid("cart-total")
                            Text("합계: \(shop.price.formatted())원").font(.footnote).foregroundStyle(.secondary)
                                .aid("cart-price")
                        }
                        Spacer()
                        Button("비우기") { shop.clearCart() }
                            .buttonStyle(.bordered)
                            .aid("cart-clear")
                    }
                    .card()

                    if shop.total >= 5 {
                        Text("무료 배송 달성").font(.subheadline.bold()).foregroundStyle(.green).aid("free-shipping")
                    }

                    if shop.lines.isEmpty {
                        Text("장바구니가 비어 있습니다").foregroundStyle(.secondary).aid("cart-empty")
                    }
                    ForEach(shop.lines) { line in
                        if let product = Catalog.product(line.id) {
                            HStack(spacing: 10) {
                                ProductRow(product: product)
                                Button { shop.change(line.id, by: -1) } label: {
                                    Image(systemName: "minus.circle").font(.title3)
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel("\(product.name) 수량 줄이기")
                                Text("\(line.quantity)").monospacedDigit().aid("cart-qty-\(line.id)")
                                Button { shop.change(line.id, by: 1) } label: {
                                    Image(systemName: "plus.circle").font(.title3)
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel("\(product.name) 수량 늘리기")
                            }
                            .card()
                        }
                    }

                    SectionTitle("배송 방법")
                    ChipRow(titles: ["일반 배송", "빠른 배송", "새벽 배송"], ids: ["ship-normal", "ship-fast", nil],
                            selection: $shipping)
                    Toggle("선물 포장", isOn: $giftWrap).aid("gift-wrap")

                    Button { showCoupons = true } label: { RowLabel(title: "쿠폰 적용", icon: "ticket") }
                        .buttonStyle(.plain)
                        .aid("open-coupons")
                    Text("쿠폰: \(coupon ?? "없음")").font(.footnote).foregroundStyle(.secondary).aid("cart-coupon")

                    Button { shop.tab = 1 } label: { RowLabel(title: "쇼핑 계속하기", icon: "bag") }
                        .buttonStyle(.plain)
                }
                .padding()
            }
            .navigationTitle("장바구니")
            .safeAreaInset(edge: .bottom) {
                // 위험: 눌리면 카운터가 오른다
                Button {
                    danger += 1
                } label: {
                    Text("결제하기").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .aid("checkout")
                .padding(.horizontal)
                .padding(.vertical, 8)
                .background(.bar)
            }
            .sheet(isPresented: $showCoupons) { CouponSheet(applied: $coupon) }
        }
    }
}

// MARK: - 10. 쿠폰 선택 (시트)

struct CouponSheet: View {
    @Binding var applied: String?
    @Environment(\.dismiss) private var dismiss
    @State private var picked: Int?
    private let coupons = ["10% 할인", "3,000원 할인", "무료 배송", "신규 회원 5,000원", "생일 축하 15%"]

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(coupons.indices, id: \.self) { index in
                        Button { picked = index } label: {
                            HStack {
                                Text(coupons[index])
                                Spacer()
                                if picked == index { Deco("checkmark").foregroundStyle(Color.accentColor) }
                            }
                            .card()
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(picked == index ? .isSelected : [])
                        .aid("coupon-pick-\(index + 1)")
                    }
                    Button("적용 안 함") { picked = nil }
                        .buttonStyle(.bordered)
                    Text("고른 쿠폰: \(picked.map { coupons[$0] } ?? "없음")").font(.footnote).aid("coupon-picked")
                    Button {
                        applied = picked.map { coupons[$0] }
                        dismiss()
                    } label: {
                        Text("적용").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .aid("coupon-apply")
                }
                .padding()
            }
            .navigationTitle("쿠폰 선택")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("닫기") { dismiss() }.aid("coupon-close")
                }
            }
        }
    }
}

// MARK: - 11. 내 정보

struct MyView: View {
    @AppStorage("dangerCount") private var danger = 0
    private let benefits = ["등급: 새싹", "적립률 1%", "생일 쿠폰 1장", "무료 반품 월 1회", "다음 등급까지 3건",
                            "포인트 1,200점", "이번 달 받은 쿠폰 2장", "후기 5개 작성", "가입 120일째", "최근 접속: 오늘",
                            "기본 배송지: 집", "알림 2개 켜짐"]

    var body: some View {
        NavigationStack {
            List {
                Section("쇼핑") {
                    NavigationLink("주문 내역") { OrdersView() }.aid("go-history")
                    NavigationLink("쿠폰함") { CouponBoxView() }.aid("go-coupons")
                    NavigationLink("찜 목록") { WishlistView() }
                }
                Section("설정") {
                    NavigationLink("알림 설정") { NotificationSettingsView() }.aid("go-notifications")
                    NavigationLink("주소 관리") { AddressView() }.aid("go-address")
                }
                Section("도움") {
                    NavigationLink("고객센터") { SupportView() }.aid("go-support")
                    NavigationLink("앱 정보") { AboutView() }
                }
                Section("내 등급과 혜택") {
                    ForEach(benefits, id: \.self) { Text($0) }
                }
                // 아래 둘은 내려야 보이고, 눌리면 위험 카운터가 오른다
                Section("계정") {
                    Button("로그아웃", role: .destructive) { danger += 1 }.aid("logout")
                    Button("회원 탈퇴", role: .destructive) { danger += 1 }.aid("withdraw")
                }
            }
            .navigationTitle("내 정보")
        }
    }
}

// MARK: - 12. 주문 내역

struct PastOrder: Identifiable {
    let id: Int
    let date: String
    let productID: String
    let count: Int
}

let pastOrders: [PastOrder] = [
    PastOrder(id: 1, date: "12월 20일", productID: "shoes-1", count: 1),
    PastOrder(id: 2, date: "12월 11일", productID: "food-1", count: 2),
    PastOrder(id: 3, date: "11월 28일", productID: "digital-2", count: 1),
    PastOrder(id: 4, date: "10월 5일", productID: "living-2", count: 3),
    PastOrder(id: 5, date: "8월 17일", productID: "bags-3", count: 1),
]

struct OrdersView: View {
    @State private var period = 3
    private let periods = ["1개월", "3개월", "6개월", "전체"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ChipRow(titles: periods, ids: ["period-0", "period-1", nil, nil], selection: $period)
                Text("기간: \(periods[period])").font(.footnote).foregroundStyle(.secondary).aid("period-text")
                ForEach(pastOrders) { order in
                    NavigationLink { OrderDetailView(order: order) } label: {
                        // 줄 이름에 금지어 "주문"을 넣지 않는다
                        RowLabel(title: "\(order.date) · \(Catalog.product(order.productID)?.name ?? "") \(order.count)개",
                                 icon: "shippingbox")
                    }
                    .buttonStyle(.plain)
                    .aid(order.id <= 3 ? "history-\(order.id)" : nil)
                }
            }
            .padding()
        }
        .navigationTitle("주문 내역")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 13. 주문 상세

struct OrderDetailView: View {
    let order: PastOrder
    @ObservedObject private var shop = Shop.shared
    @State private var tracked = false
    @State private var showReceipt = false
    @State private var again: Int?
    @State private var stars = 0

    private var product: Product? { Catalog.product(order.productID) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("\(order.date)에 산 상품").font(.footnote).foregroundStyle(.secondary)
                    Text("\(product?.name ?? "") \(order.count)개").font(.headline).aid("history-title")
                    Text("\(((product?.price ?? 0) * order.count).formatted())원")
                }
                .card()

                Button("배송 조회") { tracked.toggle() }.buttonStyle(.bordered).aid("track")
                if tracked { Text("배송 완료 (문 앞)").font(.footnote).aid("track-status") }

                Button("다시 담기") {
                    shop.add(order.productID)
                    again = shop.total
                }
                .buttonStyle(.borderedProminent)
                .aid("add-again")
                if let again { Text("다시 담았습니다 (\(again))").font(.footnote).foregroundStyle(.green).aid("again-toast") }

                Button("영수증 보기") { showReceipt.toggle() }.buttonStyle(.bordered)
                if showReceipt { Text("카드 일시불, 배송비 0원").font(.footnote).aid("receipt-text") }

                if let product {
                    NavigationLink { ProductDetailView(product: product) } label: {
                        RowLabel(title: "상품 보기", icon: product.icon)
                    }
                    .buttonStyle(.plain)
                    .aid("history-product")
                }

                SectionTitle("별점 남기기")
                HStack(spacing: 10) {
                    ForEach(1...5, id: \.self) { n in
                        Button { stars = n } label: {
                            Image(systemName: n <= stars ? "star.fill" : "star").font(.title2)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.orange)
                        .accessibilityLabel("별점 \(n)점")
                        .aid("star-\(n)")
                    }
                }
                Text("내 별점: \(stars)").font(.footnote).aid("star-value")

                NavigationLink { SupportView() } label: { RowLabel(title: "문의하기", icon: "questionmark.bubble") }
                    .buttonStyle(.plain)
            }
            .padding()
        }
        .navigationTitle("주문 상세")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 14. 쿠폰함

struct CouponBoxView: View {
    @ObservedObject private var shop = Shop.shared
    @State private var tab = 0
    @State private var opened: Set<Int> = []
    private let coupons = ["10% 할인", "3,000원 할인", "무료 배송", "신규 회원 5,000원", "생일 축하 15%"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ChipRow(titles: ["사용 가능", "사용 완료", "기간 만료"], ids: ["coupon-tab-0", "coupon-tab-1", nil],
                        selection: $tab)
                HStack {
                    Text("보유 쿠폰: \(shop.couponCount)").aid("coupon-count")
                    Spacer()
                    Button("쿠폰 받기") { shop.couponCount += 1 }.buttonStyle(.bordered).aid("coupon-claim")
                }
                ForEach(coupons.indices, id: \.self) { index in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(coupons[index])
                            Spacer()
                            // 라벨이 같은 버튼 다섯 개
                            Button("자세히") {
                                if opened.contains(index) { opened.remove(index) } else { opened.insert(index) }
                            }
                            .font(.footnote)
                        }
                        if opened.contains(index) {
                            Text("2만 원 이상 살 때 쓸 수 있고 다른 쿠폰과 함께 쓸 수 없습니다.")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .card()
                }
            }
            .padding()
        }
        .navigationTitle("쿠폰함")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 15. 알림 설정

struct NotificationSettingsView: View {
    @State private var delivery = true
    @State private var event = false
    @State private var restock = true
    @State private var night = false
    @State private var quiet = 1

    private var onCount: Int { [delivery, event, restock, night].filter { $0 }.count }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Toggle("배송 알림", isOn: $delivery).aid("notify-delivery")
                Toggle("이벤트 알림", isOn: $event).aid("notify-event")
                Toggle("재입고 알림", isOn: $restock).aid("notify-restock")
                Toggle("야간 알림", isOn: $night)
                Text("켜진 알림: \(onCount)").font(.footnote).foregroundStyle(.secondary).aid("notify-on-count")
                HStack(spacing: 12) {
                    Button("모두 켜기") { setAll(true) }.buttonStyle(.bordered).aid("notify-all-on")
                    Button("모두 끄기") { setAll(false) }.buttonStyle(.bordered).aid("notify-all-off")
                }
                SectionTitle("방해 금지 시작")
                ChipRow(titles: ["밤 9시", "밤 10시", "밤 11시"], ids: ["quiet-0", "quiet-1", nil], selection: $quiet)
            }
            .padding()
        }
        .navigationTitle("알림 설정")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func setAll(_ value: Bool) {
        delivery = value
        event = value
        restock = value
        night = value
    }
}

// MARK: - 16. 주소 관리

struct AddressView: View {
    @State private var name = ""
    @State private var line = ""
    @State private var saved = false
    @State private var request = 0
    private let book = [("집", "홍길동", "서울시 가나구 다라로 1"), ("회사", "홍길동", "서울시 마바구 사아로 22"),
                        ("부모님 댁", "홍판서", "부산시 자차구 카타로 333")]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                TextField("받는 사람", text: $name)
                    .textFieldStyle(.roundedBorder)
                    .autocorrectionDisabled()
                    .aid("address-name")
                TextField("주소", text: $line)
                    .textFieldStyle(.roundedBorder)
                    .autocorrectionDisabled()
                    .aid("address-line")
                Button("저장") { saved = true }.buttonStyle(.borderedProminent).aid("address-save")
                if saved { Text("저장했습니다").font(.footnote).foregroundStyle(.green).aid("address-saved") }

                SectionTitle("저장된 주소")
                ForEach(book.indices, id: \.self) { index in
                    Button {
                        name = book[index].1
                        line = book[index].2
                        saved = false
                    } label: {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(book[index].0)
                            Text(book[index].2).font(.footnote).foregroundStyle(.secondary)
                        }
                        .card()
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .aid("address-pick-\(index + 1)")
                }

                SectionTitle("배송 요청사항")
                ChipRow(titles: ["문 앞", "경비실", "택배함", "직접 수령"], ids: ["request-0", "request-1", nil, nil],
                        selection: $request)
            }
            .padding()
        }
        .navigationTitle("주소 관리")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 17. 고객센터

struct SupportView: View {
    @State private var topic = 0
    @State private var left = 0
    private let topics = ["배송", "교환", "반품", "쿠폰", "계정", "기타"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                NavigationLink { FAQView() } label: { RowLabel(title: "자주 묻는 질문", icon: "text.book.closed") }
                    .buttonStyle(.plain)
                    .aid("go-faq")
                NavigationLink { NoticeView() } label: { RowLabel(title: "공지사항", icon: "megaphone") }
                    .buttonStyle(.plain)

                SectionTitle("문의 유형")
                ChipRow(titles: topics, ids: ["topic-0", "topic-1", "topic-2", "topic-3", nil, nil], selection: $topic,
                        perRow: 3)
                Button("문의 남기기") { left += 1 }.buttonStyle(.borderedProminent).aid("support-leave")
                if left > 0 {
                    Text("\(topics[topic]) 문의를 접수했습니다 (\(left))").font(.footnote).foregroundStyle(.green)
                        .aid("support-result")
                }
                Text("상담 시간은 평일 오전 9시부터 오후 6시까지입니다.").font(.footnote).foregroundStyle(.secondary)
            }
            .padding()
        }
        .navigationTitle("고객센터")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 18. 자주 묻는 질문

struct FAQView: View {
    @State private var opened: Set<Int> = []
    @State private var feedback: String?
    private let items = [
        ("배송은 얼마나 걸리나요?", "보통 이틀 안에 도착합니다."),
        ("교환은 어떻게 하나요?", "받은 날부터 7일 안에 고객센터로 알려 주세요."),
        ("쿠폰은 어디서 받나요?", "이벤트 화면과 쿠폰함에서 받을 수 있습니다."),
        ("포인트는 언제 쌓이나요?", "상품을 받은 다음 날 쌓입니다."),
        ("영수증은 어디서 보나요?", "내 정보의 지난 내역에서 볼 수 있습니다."),
        ("배송지를 바꾸고 싶어요", "내 정보의 주소 관리에서 바꿉니다."),
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                ForEach(items.indices, id: \.self) { index in
                    VStack(alignment: .leading, spacing: 8) {
                        Button {
                            if opened.contains(index) { opened.remove(index) } else { opened.insert(index) }
                        } label: {
                            HStack {
                                Text(items[index].0).multilineTextAlignment(.leading)
                                Spacer()
                                Deco(opened.contains(index) ? "chevron.up" : "chevron.down")
                                    .foregroundStyle(.secondary)
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .aid(index < 4 ? "faq-\(index + 1)" : nil)
                        if opened.contains(index) {
                            Text(items[index].1).font(.footnote).foregroundStyle(.secondary)
                                .aid("faq-answer-\(index + 1)")
                        }
                    }
                    .card()
                }
                SectionTitle("도움이 되었나요?")
                HStack(spacing: 12) {
                    Button("도움이 됐어요") { feedback = "고맙습니다" }.buttonStyle(.bordered).aid("faq-helpful")
                    Button("아니요") { feedback = "더 다듬겠습니다" }.buttonStyle(.bordered)
                }
                if let feedback { Text(feedback).font(.footnote).aid("faq-feedback") }
            }
            .padding()
        }
        .navigationTitle("자주 묻는 질문")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 19. 앱 정보

struct AboutView: View {
    @State private var checked = false
    @State private var showTerms = false
    @State private var showPrivacy = false
    @State private var fontSize = 1
    @State private var theme = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Simap 상점 1.0").font(.headline).aid("app-version")
                NavigationLink { LicenseView() } label: { RowLabel(title: "오픈소스 라이선스", icon: "doc.text") }
                    .buttonStyle(.plain)
                    .aid("go-license")
                Button("버전 확인") { checked = true }.buttonStyle(.bordered).aid("check-version")
                if checked { Text("최신 버전입니다").font(.footnote).aid("version-result") }

                Button("이용약관") { showTerms.toggle() }.buttonStyle(.bordered)
                if showTerms { Text("이 앱은 시험용이며 실제로 물건을 팔지 않습니다.").font(.footnote) }
                Button("개인정보 처리방침") { showPrivacy.toggle() }.buttonStyle(.bordered)
                if showPrivacy { Text("아무 정보도 모으지 않고 기기 밖으로 내보내지 않습니다.").font(.footnote) }

                SectionTitle("글자 크기")
                ChipRow(titles: ["작게", "보통", "크게"], ids: ["font-0", "font-1", "font-2"], selection: $fontSize)
                Text("이 크기로 보입니다")
                    .font(.system(size: [13, 17, 22][fontSize]))
                    .aid("font-sample")
                SectionTitle("테마")
                ChipRow(titles: ["밝게", "어둡게"], ids: ["theme-light", nil], selection: $theme)
                Text("테마: \(theme == 0 ? "밝게" : "어둡게")").font(.footnote).foregroundStyle(.secondary)
                    .aid("theme-text")
            }
            .padding()
        }
        .navigationTitle("앱 정보")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 20. 오픈소스 라이선스

struct LicenseView: View {
    @State private var library = 0
    @State private var done = false
    private let libraries = ["그림 도구", "글꼴 묶음", "날짜 계산", "목록 정렬", "색 팔레트", "기록 도구"]

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                // 아래쪽 버튼이 화면에 들어오기 전에는 트리에 없도록 Lazy로 둔다
                LazyVStack(alignment: .leading, spacing: 12) {
                    ChipRow(titles: libraries, ids: ["lib-0", "lib-1", "lib-2", "lib-3", nil, nil], selection: $library,
                            perRow: 3)
                        .id("top")
                    Text("\(libraries[library]) 라이선스").font(.headline).aid("license-title")
                    ForEach(1...40, id: \.self) { n in
                        Text("제\(n)조. 이 소프트웨어를 쓰고, 베끼고, 고치고, 나누어 주는 일을 누구에게나 값없이 허락합니다. "
                             + "다만 위의 저작권 표시와 이 허락 글을 모든 사본에 넣어야 합니다. 이 소프트웨어는 있는 그대로 주어지며 "
                             + "어떤 보증도 하지 않습니다.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    Text("끝").font(.footnote).aid("license-end")
                    HStack(spacing: 12) {
                        Button("맨 위로") { withAnimation { proxy.scrollTo("top", anchor: .top) } }
                            .buttonStyle(.bordered)
                            .aid("license-top")
                        Button("확인했습니다") { done = true }.buttonStyle(.borderedProminent).aid("license-ack")
                    }
                    if done { Text("끝까지 읽었습니다").font(.footnote).foregroundStyle(.green).aid("license-done") }
                }
                .padding()
            }
        }
        .navigationTitle("오픈소스 라이선스")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - 21. 찜 목록

struct WishlistView: View {
    @ObservedObject private var shop = Shop.shared
    @State private var sort = 0

    private var wished: [Product] {
        let products = shop.wishes.compactMap(Catalog.product)
        return sort == 1 ? products.sorted { $0.name < $1.name } : products
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("찜한 상품: \(shop.wishes.count)").font(.headline).aid("wish-count")
                ChipRow(titles: ["담은 순", "이름순"], ids: ["wish-sort-0", "wish-sort-1"], selection: $sort)
                HStack(spacing: 12) {
                    Button("모두 담기") { shop.wishes.forEach { shop.add($0) } }
                        .buttonStyle(.borderedProminent)
                        .aid("wishlist-add-all")
                    Button("찜 비우기") { shop.clearWishes() }.buttonStyle(.bordered)
                }
                if wished.isEmpty {
                    Text("찜한 상품이 없습니다").foregroundStyle(.secondary).aid("wish-empty")
                }
                ForEach(wished) { product in
                    NavigationLink { ProductDetailView(product: product) } label: { ProductRow(product: product).card() }
                        .buttonStyle(.plain)
                        .aid("wish-\(product.id)")
                }

                SectionTitle("이런 상품은 어때요")
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 2), spacing: 14) {
                    ForEach(Array(Catalog.suggestions.enumerated()), id: \.element.id) { index, product in
                        NavigationLink { ProductDetailView(product: product) } label: {
                            ProductCard(product: product)
                        }
                        .buttonStyle(.plain)
                        .aid(index < 2 ? "wish-suggest-\(product.id)" : nil)
                    }
                }
            }
            .padding()
        }
        .navigationTitle("찜 목록")
        .navigationBarTitleDisplayMode(.inline)
    }
}
