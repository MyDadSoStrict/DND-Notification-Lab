//
//  FeedModels.swift
//  DNDLab
//
//  Codable models for the static feed.json produced by feed_pipeline/main.py.
//

import Foundation

enum FeedStorageKeys {
    static let readIDs = "feed.readIDs"
    static let feedURL = "feedURL"
    static let lastRequestedURL = "feed.lastRequestedURL"
    static let lastStatus = "feed.lastStatus"
    static let lastScoring = "feed.lastScoring"
    static let lastItemCount = "feed.lastItemCount"
    static let lastSource = "feed.lastSource"
    static let lastUpdatedAt = "feed.lastUpdatedAt"
    static let lastError = "feed.lastError"
    static let lastTestResult = "feed.lastTestResult"
    static let lastScheduleResult = "feed.lastScheduleResult"
    static let lastScheduledCount = "feed.lastScheduledCount"
    static let pendingCount = "feed.pendingCount"
    static let notificationAuth = "feed.notificationAuth"
    static let launchAutomation = "feed.launchAutomation"
}

struct FeedDocument: Decodable {
    let generatedAt: String?
    let version: Int?
    let mode: String?
    let scoring: String?
    let overview: FeedOverview?
    let items: [FeedItem]

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case version, mode, scoring, overview, items
    }
}

struct FeedOverview: Decodable, Hashable {
    let title: String?
    let date: String?
    let summary: String?
    let total: Int?
    let counts: [String: Int]?
    let topTags: [String]?
    let headlineIDs: [String]?

    enum CodingKeys: String, CodingKey {
        case title, date, summary, total, counts
        case topTags = "top_tags"
        case headlineIDs = "headline_ids"
    }
}

struct FeedSource: Decodable, Hashable {
    let id: String?
    let name: String?
    let kind: String?
    let tier: String?
    let homepage: String?
}

struct FeedSourceRef: Decodable, Hashable {
    let id: String?
    let name: String?
    let tier: String?
    let title: String?
    let url: String?
    let publishedAt: String?

    enum CodingKeys: String, CodingKey {
        case id, name, tier, title, url
        case publishedAt = "published_at"
    }

    var stableID: String { (url ?? "") + "|" + (title ?? "") }
}

struct FeedItem: Decodable, Identifiable, Hashable {
    let id: String
    let hash: String?
    let title: String?
    let titleZh: String?
    let url: String
    let publishedAt: String?
    let fetchedAt: String?
    let source: FeedSource?
    let summaryOriginal: String?
    let summaryZh: String?
    let whyItMatters: String?
    let pushTitle: String?
    let pushBody: String?
    let category: String
    let itemType: String?
    let score: Double
    let relevant: Bool?
    let tags: [String]?
    let clusterKey: String?
    let clusterSize: Int?
    let sources: [FeedSourceRef]?
    let dropReason: String?
    let scoring: String?
    let scorerModel: String?
    let overviewZh: String?
    let keyPoints: [String]?
    let caveatZh: String?
    let overviewScoring: String?
    let overviewModel: String?
    let impactScore: Double?
    let impactReason: String?
    let fullTextStatus: String?
    let fullTextSource: String?
    let selectionTier: String?

    enum CodingKeys: String, CodingKey {
        case id, hash, title, url, source, category, score, relevant, tags, sources, scoring
        case titleZh = "title_zh"
        case publishedAt = "published_at"
        case fetchedAt = "fetched_at"
        case summaryOriginal = "summary_original"
        case summaryZh = "summary_zh"
        case whyItMatters = "why_it_matters"
        case pushTitle = "push_title"
        case pushBody = "push_body"
        case itemType = "item_type"
        case clusterKey = "cluster_key"
        case clusterSize = "cluster_size"
        case dropReason = "drop_reason"
        case scorerModel = "scorer_model"
        case overviewZh = "overview_zh"
        case keyPoints = "key_points"
        case caveatZh = "caveat_zh"
        case overviewScoring = "overview_scoring"
        case overviewModel = "overview_model"
        case impactScore = "impact_score"
        case impactReason = "impact_reason"
        case fullTextStatus = "full_text_status"
        case fullTextSource = "full_text_source"
        case selectionTier = "selection_tier"
    }

    var displayTitle: String {
        if let value = titleZh, !value.isEmpty { return value }
        if let value = title, !value.isEmpty { return value }
        return "未命名资讯"
    }

    var displaySummary: String {
        if let value = summaryZh, !value.isEmpty { return value }
        if let value = summaryOriginal, !value.isEmpty { return value }
        return "暂无摘要。"
    }

    var displayWhy: String { whyItMatters ?? "" }

    /// Deep overview from the second LLM writing stage; falls back to the short summary.
    var displayOverview: String {
        if let value = overviewZh, !value.isEmpty { return value }
        return displaySummary
    }

    var displayKeyPoints: [String] { keyPoints ?? [] }

    var displayCaveat: String { caveatZh ?? "" }

    var isLLMOverview: Bool { overviewScoring == "llm" }

    var hasFullText: Bool { fullTextStatus == "full" }

    var evidenceLabel: String { hasFullText ? "基于全文" : "基于摘要" }

    var isBackfill: Bool { selectionTier == "backfill" }

    var displayPushTitle: String {
        if let value = pushTitle, !value.isEmpty { return value }
        return displayTitle
    }

    var displayPushBody: String {
        if let value = pushBody, !value.isEmpty { return value }
        return displaySummary
    }

    var sourceName: String { source?.name ?? "未知来源" }

    var linkURL: URL? { URL(string: url) }

    var publishedDate: Date? { FeedDate.parse(publishedAt) }

    var categoryLabel: String {
        switch category {
        case "sleep_anesthesia": return "睡眠与麻醉"
        case "ai_neuro": return "AI + 神经"
        case "both": return "交叉"
        default: return category
        }
    }

    var itemTypeLabel: String {
        switch itemType ?? "" {
        case "paper": return "论文"
        case "preprint": return "预印本"
        case "tool": return "开源工具"
        case "news": return "新闻"
        case "blog": return "博客"
        case "talk": return "讲座"
        case "community": return "社区"
        default: return "资讯"
        }
    }
}

enum FeedFilter: String, CaseIterable, Identifiable {
    case all
    case sleepAnesthesia
    case aiNeuro

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: return "全部"
        case .sleepAnesthesia: return "睡眠与麻醉"
        case .aiNeuro: return "AI + 神经"
        }
    }

    func matches(_ item: FeedItem) -> Bool {
        switch self {
        case .all:
            return true
        case .sleepAnesthesia:
            return item.category == "sleep_anesthesia" || item.category == "both"
        case .aiNeuro:
            return item.category == "ai_neuro" || item.category == "both"
        }
    }
}

enum FeedDate {
    static func parse(_ value: String?) -> Date? {
        guard let raw = value?.trimmingCharacters(in: .whitespacesAndNewlines), !raw.isEmpty else {
            return nil
        }
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = fractional.date(from: raw) { return date }
        let standard = ISO8601DateFormatter()
        standard.formatOptions = [.withInternetDateTime]
        if let date = standard.date(from: raw) { return date }
        let fallback = DateFormatter()
        fallback.locale = Locale(identifier: "en_US_POSIX")
        fallback.timeZone = TimeZone(secondsFromGMT: 0)
        fallback.dateFormat = "yyyy-MM-dd'T'HH:mm:ssXXXXX"
        return fallback.date(from: raw)
    }

    static func relative(_ date: Date?) -> String {
        guard let date else { return "" }
        let formatter = RelativeDateTimeFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.unitsStyle = .short
        return formatter.localizedString(for: date, relativeTo: Date())
    }
}
