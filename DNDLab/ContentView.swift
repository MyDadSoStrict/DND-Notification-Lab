//
//  ContentView.swift
//  DNDLab
//
//  用途：真机验证「通知能否绕过勿扰模式 / 静音拨片」。
//  这个文件替换 Xcode 新建工程时自动生成的 ContentView.swift。
//

import SwiftUI
import UIKit
@preconcurrency import UserNotifications

// MARK: - 日志条目

struct LabEntry: Identifiable, Hashable {
    let id = UUID()
    let time: Date
    let title: String
    let detail: String
}

// MARK: - 测试引擎

@MainActor
final class LabEngine: ObservableObject {

    static let shared = LabEngine()
    static let categoryID = "LAB"
    static let snoozeAction = "SNOOZE"
    static let doneAction = "DONE"

    // MARK: 可选项

    enum Level: String, CaseIterable, Identifiable {
        case active
        case timeSensitive
        case critical

        var id: String { rawValue }

        var title: String {
            switch self {
            case .active:        return "active（普通）"
            case .timeSensitive: return "timeSensitive（时效性）"
            case .critical:      return "critical（关键，需授权）"
            }
        }

        var interruption: UNNotificationInterruptionLevel {
            switch self {
            case .active:        return .active
            case .timeSensitive: return .timeSensitive
            case .critical:      return .critical
            }
        }
    }

    enum Delay: Double, CaseIterable, Identifiable {
        case tenSeconds = 10
        case thirtySeconds = 30
        case oneMinute = 60
        case threeMinutes = 180

        var id: Double { rawValue }

        var title: String {
            switch self {
            case .tenSeconds:    return "10 秒"
            case .thirtySeconds: return "30 秒"
            case .oneMinute:     return "1 分钟"
            case .threeMinutes:  return "3 分钟"
            }
        }
    }

    // MARK: 状态

    @Published var entries: [LabEntry] = []
    @Published private(set) var pendingCount = 0

    @Published private(set) var authLine = "—"
    @Published private(set) var alertLine = "—"
    @Published private(set) var soundLine = "—"
    @Published private(set) var timeSensitiveLine = "—"
    @Published private(set) var criticalLine = "—"
    @Published private(set) var deliveryLine = "—"
    @Published private(set) var needsAuthorization = false

    @Published var level: Level = .timeSensitive
    @Published var delay: Delay = .tenSeconds
    @Published var useCustomSound = true
    @Published var burstMode = false
    @Published private(set) var busy = false

    /// 自定义铃声是否真的进了 App 包（没进包系统会静默回落到默认音）
    var customSoundAvailable: Bool {
        Bundle.main.url(forResource: "alarm_test", withExtension: "wav") != nil
    }

    // MARK: 日志

    func append(_ title: String, detail: String = "") {
        entries.insert(LabEntry(time: .now, title: title, detail: detail), at: 0)
        if entries.count > 200 {
            entries.removeLast(entries.count - 200)
        }
    }

    func clearLog() {
        entries.removeAll()
    }

    // MARK: 权限

    func refresh() async {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()

        authLine          = Self.describe(settings.authorizationStatus)
        alertLine         = Self.describe(settings.alertSetting)
        soundLine         = Self.describe(settings.soundSetting)
        timeSensitiveLine = Self.describe(settings.timeSensitiveSetting)
        criticalLine      = Self.describe(settings.criticalAlertSetting)
        deliveryLine      = Self.describe(settings.scheduledDeliverySetting)
        pendingCount      = await center.pendingNotificationRequests().count
        needsAuthorization = (settings.authorizationStatus == .notDetermined)
    }

    func requestBasicAuthorization() async {
        await run("请求基础权限") {
            do {
                let granted = try await UNUserNotificationCenter.current()
                    .requestAuthorization(options: [.alert, .sound, .badge])
                self.append("请求基础权限", detail: "granted = \(granted)")
            } catch {
                self.append("请求基础权限失败", detail: error.localizedDescription)
            }
        }
    }

    func requestCriticalAuthorization() async {
        await run("请求 Critical 权限") {
            do {
                let granted = try await UNUserNotificationCenter.current()
                    .requestAuthorization(options: [.alert, .sound, .badge, .criticalAlert])
                self.append("请求 Critical 权限", detail: "granted = \(granted)（true 说明 entitlement 生效或系统放宽）")
            } catch {
                self.append("请求 Critical 权限失败", detail: "\(error.localizedDescription)｜code = \((error as NSError).code)")
            }
        }
    }

    // MARK: 排程

    func scheduleNow() async {
        await run("排程") {
            let center = UNUserNotificationCenter.current()
            let settings = await center.notificationSettings()

            let status = settings.authorizationStatus
            guard status == .authorized || status == .provisional || status == .ephemeral else {
                self.append("还没授权，先点「请求基础通知权限」", detail: "status = \(Self.describe(status))")
                return
            }

            let count = self.burstMode ? 3 : 1
            let base = self.delay.rawValue
            let stamp = Int(Date().timeIntervalSince1970)
            var ok = 0

            for index in 0..<count {
                let content = UNMutableNotificationContent()
                content.title = "测试通知 \(index + 1)/\(count)"
                content.subtitle = self.level.title
                content.body = "约 \(Int(base)) 秒后触发。观察：是否亮屏 / 是否响铃 / 是否只进通知中心。"
                content.categoryIdentifier = Self.categoryID
                content.threadIdentifier = "LAB-\(stamp)"
                content.interruptionLevel = self.level.interruption
                content.relevanceScore = 1.0
                content.sound = self.makeSound()
                content.userInfo = ["level": self.level.rawValue]

                let interval = base + Double(index) * 6.0
                guard interval >= 1 else { continue }

                let trigger = UNTimeIntervalNotificationTrigger(timeInterval: interval, repeats: false)
                let request = UNNotificationRequest(
                    identifier: "LAB-\(stamp)-\(index)",
                    content: content,
                    trigger: trigger
                )

                do {
                    try await center.add(request)
                    ok += 1
                } catch {
                    self.append("排程失败", detail: "\(error.localizedDescription)｜code = \((error as NSError).code)")
                }
            }

            self.append(
                "已排程 \(ok) 条",
                detail: "level=\(self.level.rawValue) 自定义铃声=\(self.useCustomSound) 连发=\(self.burstMode)"
            )
        }
    }

    func clearAll() async {
        let center = UNUserNotificationCenter.current()
        center.removeAllPendingNotificationRequests()
        center.removeAllDeliveredNotifications()
        append("已清除全部待处理与已送达通知")
        await refresh()
    }

    // MARK: 通知交互

    func handle(action: String, title: String, requestID: String) {
        switch action {
        case Self.snoozeAction:
            append("点了「稍后提醒」", detail: title)
            Task { await scheduleSnooze(seconds: 5) }
        case Self.doneAction:
            append("点了「完成」", detail: title)
        case FeedNotificationIDs.openAction:
            append("资讯：打开原文", detail: title)
        case UNNotificationDefaultActionIdentifier:
            append("点击了通知本体", detail: "id=\(requestID) title=\(title)")
        case UNNotificationDismissActionIdentifier:
            append("划掉了通知", detail: title)
        default:
            append("未知操作 \(action)", detail: title)
        }
    }

    /// 实验室里用 5 秒方便观察；正式产品改成 5 分钟。
    func scheduleSnooze(seconds: TimeInterval) async {
        let content = UNMutableNotificationContent()
        content.title = "稍后提醒"
        content.body = "这是「稍后提醒」链路测试。"
        content.categoryIdentifier = Self.categoryID
        content.interruptionLevel = level.interruption
        content.sound = makeSound()

        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: seconds, repeats: false)
        do {
            try await UNUserNotificationCenter.current().add(
                UNNotificationRequest(
                    identifier: "SNOOZE-\(Int(Date().timeIntervalSince1970))",
                    content: content,
                    trigger: trigger
                )
            )
            append("已重排稍后提醒", detail: "\(Int(seconds)) 秒后")
        } catch {
            append("稍后提醒排程失败", detail: error.localizedDescription)
        }
        await refresh()
    }

    // MARK: 私有

    private func run(_ name: String, _ work: @MainActor () async -> Void) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        append("执行：\(name)")
        await work()
        await refresh()
    }

    private func makeSound() -> UNNotificationSound {
        if useCustomSound, customSoundAvailable {
            return UNNotificationSound(named: UNNotificationSoundName("alarm_test.wav"))
        }
        return level == .critical ? .defaultCritical : .default
    }

    // MARK: 描述

    nonisolated static func levelName(_ value: UNNotificationInterruptionLevel) -> String {
        switch value {
        case .passive:       return "passive"
        case .active:        return "active"
        case .timeSensitive: return "timeSensitive"
        case .critical:      return "critical"
        @unknown default:    return "unknown"
        }
    }

    nonisolated static func describe(_ status: UNAuthorizationStatus) -> String {
        switch status {
        case .notDetermined: return "未决定"
        case .denied:        return "已拒绝"
        case .authorized:    return "已授权"
        case .provisional:   return "临时授权"
        case .ephemeral:     return "Ephemeral"
        @unknown default:    return "未知"
        }
    }

    nonisolated static func describe(_ setting: UNNotificationSetting) -> String {
        switch setting {
        case .enabled:      return "开启"
        case .disabled:     return "关闭"
        case .notSupported: return "不支持"
        @unknown default:   return "未知"
        }
    }
}

// MARK: - 界面

@MainActor
struct LabView: View {
    @StateObject private var engine = LabEngine.shared

    var body: some View {
        NavigationStack {
            List {
                environmentSection
                permissionSection
                scheduleSection
                pendingSection
                logSection
            }
            .navigationTitle("勿扰穿透实验")
            .navigationBarTitleDisplayMode(.inline)
            .task {
                await engine.refresh()
                if engine.needsAuthorization {
                    await engine.requestBasicAuthorization()
                }
            }
        }
    }

    // MARK: 环境

    private var environmentSection: some View {
        Section {
            row("设备系统", "\(UIDevice.current.systemName) \(UIDevice.current.systemVersion)")
            row("自定义铃声", engine.customSoundAvailable ? "已打包 ✓" : "缺失 ✗ 请加入 target")
        } header: {
            Text("0 · 环境")
        }
    }

    // MARK: 权限

    private var permissionSection: some View {
        Section {
            row("授权状态", engine.authLine)
            row("通知提示", engine.alertLine)
            row("声音", engine.soundLine)
            row("时效性通知", engine.timeSensitiveLine)
            row("Critical Alerts", engine.criticalLine)
            row("定时推送摘要", engine.deliveryLine)
        } header: {
            Text("1 · 权限状态（关键）")
        } footer: {
            Text("「时效性通知」必须是「开启」，否则 timeSensitive 会被降级成 active。Critical 通常是「不支持」，除非你已向 Apple 申请到 entitlement。")
        }
    }

    // MARK: 排程

    private var scheduleSection: some View {
        Section {
            Picker("中断级别", selection: $engine.level) {
                ForEach(LabEngine.Level.allCases) { level in
                    Text(level.title).tag(level)
                }
            }

            Picker("延迟", selection: $engine.delay) {
                ForEach(LabEngine.Delay.allCases) { delay in
                    Text(delay.title).tag(delay)
                }
            }

            Toggle("使用自定义铃声（25 秒）", isOn: $engine.useCustomSound)
            Toggle("连发 3 条（间隔 6 秒，模拟闹钟）", isOn: $engine.burstMode)

            Button {
                Task { await engine.scheduleNow() }
            } label: {
                Label("立即排程", systemImage: "bell.badge")
            }
            .disabled(engine.busy)

            Button {
                Task { await engine.requestBasicAuthorization() }
            } label: {
                Label("请求基础通知权限", systemImage: "checkmark.shield")
            }
            .disabled(engine.busy)

            Button {
                Task { await engine.requestCriticalAuthorization() }
            } label: {
                Label("尝试请求 Critical 权限", systemImage: "exclamationmark.shield")
            }
            .disabled(engine.busy)

            Button {
                Task { await engine.refresh() }
            } label: {
                Label("刷新权限状态", systemImage: "arrow.clockwise")
            }

            Button {
                openSystemSettings()
            } label: {
                Label("打开系统设置（检查时效性开关）", systemImage: "gear")
            }
        } header: {
            Text("2 · 排程测试")
        } footer: {
            Text("测试前先把手机锁屏。建议分别在「勿扰开/关」「静音拨片开/关」四种组合下各跑一次，结果记在 README 的表里。")
        }
    }

    // MARK: 待处理

    private var pendingSection: some View {
        Section {
            row("待处理通知", "\(engine.pendingCount) / 64")
            Button(role: .destructive) {
                Task { await engine.clearAll() }
            } label: {
                Label("清除全部通知", systemImage: "trash")
            }
        } header: {
            Text("3 · 系统状态")
        } footer: {
            Text("iOS 每个 App 最多 64 条待处理本地通知，这是后续「滚动排程」必须绕开的坑。")
        }
    }

    // MARK: 日志

    private var logSection: some View {
        Section {
            if engine.entries.isEmpty {
                Text("还没有记录。先点「立即排程」。")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(engine.entries) { entry in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(entry.title)
                                .font(.subheadline.weight(.semibold))
                            Spacer()
                            Text(entry.time, format: .dateTime.hour().minute().second())
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        if !entry.detail.isEmpty {
                            Text(entry.detail)
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                                .textSelection(.enabled)
                        }
                    }
                    .padding(.vertical, 2)
                }
                Button(role: .destructive) {
                    engine.clearLog()
                } label: {
                    Label("清空日志", systemImage: "eraser")
                }
            }
        } header: {
            Text("4 · 日志（截图发我）")
        }
    }

    // MARK: 工具

    @ViewBuilder
    private func row(_ title: String, _ value: String) -> some View {
        HStack {
            Text(title)
            Spacer()
            Text(value)
                .foregroundStyle(.secondary)
                .monospaced()
        }
        .font(.subheadline)
    }

    private func openSystemSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }
}
