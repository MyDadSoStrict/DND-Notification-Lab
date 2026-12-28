//
//  FeedNotificationScheduler.swift
//  DNDLab
//
//  Local-only feed notifications built on the same UNUserNotificationCenter
//  used by the DND experiment. No APNs, no timeSensitive entitlement.
//

import Foundation
import UserNotifications

enum FeedNotificationIDs {
    static let category = "FEED"
    static let openAction = "FEED_OPEN"
    static let prefix = "FEED-"
    static let testPrefix = "FEED-TEST-"
}

@MainActor
final class FeedNotificationScheduler {

    static let shared = FeedNotificationScheduler()
    static let highScoreThreshold = 8.0
    static let maxPerBatch = 4

    struct ScheduleResult {
        let scheduled: Int
        let skipped: Int
        let message: String
    }

    private let center = UNUserNotificationCenter.current()

    private init() {}

    func pendingFeedIdentifiers() async -> Set<String> {
        let requests = await center.pendingNotificationRequests()
        return Set(requests.map(\.identifier).filter {
            $0.hasPrefix(FeedNotificationIDs.prefix) && !$0.hasPrefix(FeedNotificationIDs.testPrefix)
        })
    }

    func ensureAuthorization() async -> Bool {
        let settings = await center.notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            return true
        case .denied:
            return false
        case .notDetermined:
            do {
                return try await center.requestAuthorization(options: [.alert, .sound, .badge])
            } catch {
                return false
            }
        @unknown default:
            return false
        }
    }

    func authorizationStatusName() async -> String {
        let settings = await center.notificationSettings()
        switch settings.authorizationStatus {
        case .notDetermined: return "notDetermined"
        case .denied: return "denied"
        case .authorized: return "authorized"
        case .provisional: return "provisional"
        case .ephemeral: return "ephemeral"
        @unknown default: return "unknown"
        }
    }

    func scheduleHighScoreUnread(items: [FeedItem]) async -> ScheduleResult {
        let eligible = items
            .filter { $0.score >= Self.highScoreThreshold }
            .sorted { $0.score > $1.score }
        guard !eligible.isEmpty else {
            return ScheduleResult(
                scheduled: 0,
                skipped: 0,
                message: "没有评分 ≥ \(String(format: "%.1f", Self.highScoreThreshold)) 的未读资讯可排程"
            )
        }
        guard await ensureAuthorization() else {
            return ScheduleResult(scheduled: 0, skipped: eligible.count, message: "未获得通知权限，无法排程资讯通知")
        }

        let pending = await pendingFeedIdentifiers()
        var queued: Set<String> = []
        var scheduled = 0
        var skipped = 0

        for item in eligible {
            let identifier = FeedNotificationIDs.prefix + item.id
            if pending.contains(identifier) || queued.contains(identifier) {
                skipped += 1
                continue
            }
            if scheduled >= Self.maxPerBatch {
                skipped += 1
                continue
            }
            let delay = TimeInterval(5 + scheduled * 6)
            let request = UNNotificationRequest(
                identifier: identifier,
                content: makeContent(item: item),
                trigger: UNTimeIntervalNotificationTrigger(timeInterval: delay, repeats: false)
            )
            do {
                try await center.add(request)
                queued.insert(identifier)
                scheduled += 1
            } catch {
                skipped += 1
            }
        }

        let message: String
        if scheduled > 0 {
            message = "已排程 \(scheduled) 条高分资讯通知（每轮最多 \(Self.maxPerBatch) 条，6 秒间隔）"
        } else {
            message = "没有新的高分未读资讯可排程"
        }
        return ScheduleResult(scheduled: scheduled, skipped: skipped, message: message)
    }

    func sendTest(item: FeedItem) async -> String {
        guard await ensureAuthorization() else {
            return "未获得通知权限，无法发送测试通知"
        }
        let content = makeContent(item: item)
        content.title = item.displayPushTitle
        content.subtitle = "资讯测试推送"
        content.body = item.displayPushBody
        let identifier = FeedNotificationIDs.testPrefix + String(Int(Date().timeIntervalSince1970))
        let request = UNNotificationRequest(
            identifier: identifier,
            content: content,
            trigger: UNTimeIntervalNotificationTrigger(timeInterval: 1, repeats: false)
        )
        do {
            try await center.add(request)
            return "1 秒后会收到一条资讯测试通知"
        } catch {
            return "测试通知排程失败：\(error.localizedDescription)"
        }
    }

    private func makeContent(item: FeedItem) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = item.displayPushTitle
        content.body = item.displayPushBody
        content.sound = .default
        content.interruptionLevel = .active
        content.threadIdentifier = "AIHOT-FEED"
        content.categoryIdentifier = FeedNotificationIDs.category
        content.relevanceScore = 0.8
        content.userInfo = [
            "url": item.url,
            "feedItemID": item.id
        ]
        return content
    }
}
