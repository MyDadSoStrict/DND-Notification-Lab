//
//  FeedStore.swift
//  DNDLab
//
//  Loads a static feed.json from a user-configured URL, falls back to the
//  bundled sample_feed.json, and owns read state + local notification actions.
//

import Foundation
import Combine

@MainActor
final class FeedStore: ObservableObject {

    @Published var selectedFilter: FeedFilter = .all
    @Published private(set) var items: [FeedItem] = []
    @Published private(set) var overview: FeedOverview?
    @Published private(set) var isLoading = false
    @Published private(set) var isUsingSample = true
    @Published private(set) var statusMessage = "正在加载内置示例…"
    @Published private(set) var lastUpdated: Date?
    @Published private(set) var readIDs: Set<String> = []
    @Published private(set) var scheduledCount = 0

    private let readIDsKey = FeedStorageKeys.readIDs

    init() {
        loadReadIDs()
        loadSample(reason: "当前显示内置示例")
    }

    var filteredItems: [FeedItem] {
        items.filter { selectedFilter.matches($0) }
    }

    var unreadCount: Int {
        items.filter { !isRead($0) }.count
    }

    var highScoreUnreadCount: Int {
        items.filter { !isRead($0) && $0.score >= FeedNotificationScheduler.highScoreThreshold }.count
    }

    func isRead(_ item: FeedItem) -> Bool {
        readIDs.contains(item.id)
    }

    func markRead(_ item: FeedItem) {
        if readIDs.insert(item.id).inserted {
            saveReadIDs()
        }
    }

    func markAllRead() {
        let ids = Set(items.map(\.id))
        guard !ids.isSubset(of: readIDs) else { return }
        readIDs.formUnion(ids)
        saveReadIDs()
    }

    func reloadReadIDs() {
        loadReadIDs()
    }

    func refresh(feedURLString: String) async {
        let trimmed = feedURLString.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            if items.isEmpty {
                loadSample(reason: "未配置 feedURL，显示内置示例")
            } else if isUsingSample {
                statusMessage = "未配置 feedURL，当前显示内置示例"
            } else {
                statusMessage = "未配置 feedURL，保留当前内容"
            }
            await refreshPendingState()
            return
        }
        guard let url = URL(string: trimmed),
              let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https" else {
            statusMessage = "feedURL 格式无效，需以 http(s):// 开头"
            return
        }
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }

        var request = URLRequest(url: url)
        request.timeoutInterval = 20
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/json", forHTTPHeaderField: "Accept")

        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                throw URLError(.badServerResponse)
            }
            let document = try JSONDecoder().decode(FeedDocument.self, from: data)
            items = document.items
            overview = document.overview
            isUsingSample = false
            lastUpdated = Date()
            statusMessage = "已更新 \(document.items.count) 条（\(scoringText(document.scoring))）"
            loadReadIDs()
            await refreshPendingState()
        } catch {
            if items.isEmpty {
                loadSample(reason: "网络请求失败，显示内置示例：\(error.localizedDescription)")
            } else {
                statusMessage = "刷新失败，保留当前内容：\(error.localizedDescription)"
            }
        }
    }

    func refreshPendingState() async {
        let pending = await FeedNotificationScheduler.shared.pendingFeedIdentifiers()
        scheduledCount = pending.count
    }

    @discardableResult
    func scheduleHighScoreUnread() async -> Int {
        let candidates = items.filter {
            !isRead($0) && $0.score >= FeedNotificationScheduler.highScoreThreshold
        }
        let result = await FeedNotificationScheduler.shared.scheduleHighScoreUnread(items: candidates)
        statusMessage = result.message
        await refreshPendingState()
        return result.scheduled
    }

    func sendTestNotification() async {
        guard let item = items.first(where: { !isRead($0) }) ?? items.first else {
            statusMessage = "暂无可测试的资讯"
            return
        }
        statusMessage = await FeedNotificationScheduler.shared.sendTest(item: item)
    }

    // MARK: - Private

    private func loadSample(reason: String) {
        guard let url = Bundle.main.url(forResource: "sample_feed", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let document = try? JSONDecoder().decode(FeedDocument.self, from: data) else {
            statusMessage = "未找到内置 sample_feed.json"
            return
        }
        items = document.items
        overview = document.overview
        isUsingSample = true
        lastUpdated = nil
        statusMessage = reason
    }

    private func loadReadIDs() {
        let stored = UserDefaults.standard.stringArray(forKey: readIDsKey) ?? []
        readIDs = Set(stored)
    }

    private func saveReadIDs() {
        UserDefaults.standard.set(Array(readIDs), forKey: readIDsKey)
    }

    private func scoringText(_ scoring: String?) -> String {
        switch scoring ?? "" {
        case "llm": return "LLM 精选"
        case "rule": return "离线规则"
        case "mixed": return "混合模式"
        default: return "未知模式"
        }
    }
}
