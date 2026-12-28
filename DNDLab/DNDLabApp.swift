//
//  DNDLabApp.swift
//  DNDLab
//
//  用途：真机验证「通知能否绕过勿扰模式 / 静音拨片」。
//  这个文件替换 Xcode 新建工程时自动生成的 DNDLabApp.swift。
//

import SwiftUI
@preconcurrency import UserNotifications
import UIKit

@main
struct DNDLabApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

@MainActor
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.setNotificationCategories(Self.categories())
        return true
    }

    /// 通知上的按钮：稍后提醒 / 完成
    static func categories() -> Set<UNNotificationCategory> {
        let snooze = UNNotificationAction(
            identifier: LabEngine.snoozeAction,
            title: "5 分钟后提醒",
            options: [.foreground]
        )
        let done = UNNotificationAction(
            identifier: LabEngine.doneAction,
            title: "完成",
            options: []
        )
        let category = UNNotificationCategory(
            identifier: LabEngine.categoryID,
            actions: [snooze, done],
            intentIdentifiers: [],
            options: []
        )
        let feedOpen = UNNotificationAction(
            identifier: FeedNotificationIDs.openAction,
            title: "打开原文",
            options: [.foreground]
        )
        let feedCategory = UNNotificationCategory(
            identifier: FeedNotificationIDs.category,
            actions: [feedOpen],
            intentIdentifiers: [],
            options: []
        )
        return [category, feedCategory]
    }

    /// App 在前台时收到通知：记录实际送达的 interruptionLevel，用于判断系统有没有降级。
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        let content = notification.request.content
        let title = content.title
        let level = LabEngine.levelName(content.interruptionLevel)
        let hasSound = content.sound == nil ? "无" : "有"
        let id = notification.request.identifier

        Task { @MainActor in
            LabEngine.shared.append(
                "前台收到通知",
                detail: "id=\(id) title=\(title) level=\(level) sound=\(hasSound)"
            )
        }
        return [.banner, .list, .sound]
    }

    /// 用户点击通知或点击通知上的按钮
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse
    ) async {
        let action = response.actionIdentifier
        let title = response.notification.request.content.title
        let id = response.notification.request.identifier

        // Feed notifications: remember read state and open the original URL on tap.
        if id.hasPrefix(FeedNotificationIDs.prefix) {
            let info = response.notification.request.content.userInfo
            if let itemID = info["feedItemID"] as? String {
                var ids = Set(UserDefaults.standard.stringArray(forKey: FeedStorageKeys.readIDs) ?? [])
                if ids.insert(itemID).inserted {
                    UserDefaults.standard.set(Array(ids), forKey: FeedStorageKeys.readIDs)
                }
            }
            if action == UNNotificationDefaultActionIdentifier || action == FeedNotificationIDs.openAction,
               let urlString = info["url"] as? String,
               let url = URL(string: urlString) {
                await MainActor.run {
                    UIApplication.shared.open(url)
                }
            }
        }

        Task { @MainActor in
            LabEngine.shared.handle(action: action, title: title, requestID: id)
        }
    }
}
