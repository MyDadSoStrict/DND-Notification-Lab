//
//  FeedView.swift
//  DNDLab
//
//  Lightweight AIHOT-style feed tab: daily overview, category filter, native
//  cards, read state and local notification controls.
//

import SwiftUI
import UIKit

struct FeedView: View {
    @AppStorage(FeedStorageKeys.feedURL) private var feedURL: String = ""
    @StateObject private var store = FeedStore()
    @State private var showSettings = false
    @State private var selectedItem: FeedItem?
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        NavigationStack {
            List {
                Section {
                    overviewCard
                }
                Section {
                    Picker("领域", selection: $store.selectedFilter) {
                        ForEach(FeedFilter.allCases) { filter in
                            Text(filter.title).tag(filter)
                        }
                    }
                    .pickerStyle(.segmented)
                } header: {
                    Text("筛选")
                }
                Section {
                    if store.filteredItems.isEmpty {
                        ContentUnavailableView(
                            "暂无线索",
                            systemImage: "newspaper",
                            description: Text("点右上角刷新，或在设置里配置 feed.json 地址。")
                        )
                        .listRowBackground(Color.clear)
                    } else {
                        ForEach(store.filteredItems) { item in
                            FeedCard(item: item, isRead: store.isRead(item))
                                .contentShape(Rectangle())
                                .onTapGesture {
                                    store.markRead(item)
                                    selectedItem = item
                                }
                        }
                    }
                } header: {
                    Text("资讯（\(store.filteredItems.count)）")
                } footer: {
                    Text(store.statusMessage)
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("资讯")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        showSettings = true
                    } label: {
                        Label("资讯设置", systemImage: "gearshape")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await store.refresh(feedURLString: feedURL) }
                    } label: {
                        if store.isLoading {
                            ProgressView()
                        } else {
                            Label("立即刷新", systemImage: "arrow.clockwise")
                        }
                    }
                    .disabled(store.isLoading)
                }
            }
            .refreshable {
                await store.refresh(feedURLString: feedURL)
            }
            .task {
                await store.refresh(feedURLString: feedURL)
                await store.refreshAuthorizationStatus()
                await store.runLaunchAutomationIfNeeded()
            }
            .onChange(of: scenePhase) { _, phase in
                guard phase == .active else { return }
                store.reloadReadIDs()
                Task {
                    await store.refreshIfStale(feedURLString: feedURL)
                    await store.refreshAuthorizationStatus()
                    await store.refreshPendingState()
                }
            }
            .sheet(isPresented: $showSettings) {
                FeedSettingsView(store: store, feedURL: $feedURL)
            }
            .sheet(item: $selectedItem) { item in
                FeedDetailView(item: item, store: store)
            }
            .preferredColorScheme(.dark)
        }
    }

    private var overviewCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("睡眠与神经 AI 资讯")
                    .font(.headline)
                Spacer()
                Text(store.isUsingSample ? "内置示例" : "远端 feed")
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Color.secondary.opacity(0.14), in: Capsule())
                    .foregroundStyle(.secondary)
            }
            Text(store.overview?.summary ?? store.statusMessage)
                .font(.subheadline)
                .foregroundStyle(.secondary)
            HStack(alignment: .top, spacing: 18) {
                metric("全部", store.overview?.total ?? store.items.count)
                metric("睡眠", store.overview?.counts?["sleep_anesthesia"] ?? 0)
                metric("AI + 神经", store.overview?.counts?["ai_neuro"] ?? 0)
                metric("交叉", store.overview?.counts?["both"] ?? 0)
            }
            if let tags = store.overview?.topTags, !tags.isEmpty {
                Text("热门：" + tags.prefix(4).joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if let date = store.overview?.date {
                Text("日报日期：\(date)")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(.vertical, 4)
    }

    private func metric(_ title: String, _ value: Int) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("\(value)")
                .font(.title3.weight(.semibold))
                .monospacedDigit()
            Text(title)
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }
}

private struct FeedCard: View {
    let item: FeedItem
    let isRead: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Text(String(format: "%.1f", item.score))
                    .font(.caption.weight(.bold).monospacedDigit())
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .foregroundStyle(scoreColor)
                    .background(scoreColor.opacity(0.14), in: Capsule())
                if let impact = item.impactScore {
                    Text("震动 \(String(format: "%.0f", impact))")
                        .font(.caption2.weight(.medium))
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .foregroundStyle(.red)
                        .background(.red.opacity(0.12), in: Capsule())
                }
                Text(item.categoryLabel)
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .foregroundStyle(categoryColor)
                    .background(categoryColor.opacity(0.12), in: Capsule())
                Text(item.itemTypeLabel)
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                if item.isBackfill {
                    Text("补充")
                        .font(.caption2.weight(.medium))
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .foregroundStyle(.orange)
                        .background(.orange.opacity(0.12), in: Capsule())
                }
                Spacer()
                if !isRead {
                    Circle()
                        .fill(Color.accentColor)
                        .frame(width: 7, height: 7)
                        .accessibilityLabel("未读")
                }
                if let count = item.clusterSize, count > 1 {
                    Text("\(count) 个来源")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }

            Text(item.displayTitle)
                .font(.headline)
                .foregroundStyle(isRead ? .secondary : .primary)
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)

            Text(item.scoring == "llm" ? "LLM 速览" : "速览")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.secondary)
            Text(item.displaySummary)
                .font(.subheadline)
                .foregroundStyle(isRead ? .tertiary : .secondary)
                .lineLimit(5)

            if !item.displayWhy.isEmpty {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "lightbulb.fill")
                        .font(.caption)
                        .foregroundStyle(.yellow)
                    Text(item.displayWhy)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }

            if let tags = item.tags, !tags.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(Array(tags.enumerated()), id: \.offset) { entry in
                            Text(entry.element)
                                .font(.caption2)
                                .padding(.horizontal, 7)
                                .padding(.vertical, 3)
                                .background(Color.secondary.opacity(0.12), in: Capsule())
                        }
                    }
                }
            }

            HStack(spacing: 6) {
                Text(item.sourceName)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                if let published = item.publishedDate {
                    Text("· " + FeedDate.relative(published))
                        .font(.caption2)
                        .foregroundStyle(.tertiary)
                }
                Spacer()
                Label("查看速览", systemImage: "chevron.right")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
        .opacity(isRead ? 0.72 : 1.0)
    }

    private var scoreColor: Color {
        if item.score >= 9.0 { return .orange }
        if item.score >= 8.0 { return .blue }
        return .secondary
    }

    private var categoryColor: Color {
        switch item.category {
        case "sleep_anesthesia": return .indigo
        case "ai_neuro": return .teal
        case "both": return .purple
        default: return .secondary
        }
    }
}

private struct FeedDetailView: View {
    let item: FeedItem
    @ObservedObject var store: FeedStore
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    HStack(spacing: 6) {
                        Text(String(format: "%.1f", item.score))
                            .font(.caption.weight(.bold).monospacedDigit())
                            .padding(.horizontal, 7)
                            .padding(.vertical, 3)
                            .foregroundStyle(.orange)
                            .background(.orange.opacity(0.14), in: Capsule())
                        if let impact = item.impactScore {
                            Text("学界震动 \(String(format: "%.0f", impact))/10")
                                .font(.caption2.weight(.medium))
                                .padding(.horizontal, 7)
                                .padding(.vertical, 3)
                                .foregroundStyle(.red)
                                .background(.red.opacity(0.12), in: Capsule())
                        }
                        Text(item.categoryLabel)
                            .font(.caption2.weight(.medium))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 3)
                            .foregroundStyle(.blue)
                            .background(.blue.opacity(0.12), in: Capsule())
                        Text(item.itemTypeLabel)
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                        if item.isBackfill {
                            Text("补充")
                                .font(.caption2.weight(.medium))
                                .padding(.horizontal, 7)
                                .padding(.vertical, 3)
                                .foregroundStyle(.orange)
                                .background(.orange.opacity(0.12), in: Capsule())
                        }
                        Spacer()
                        if let count = item.clusterSize, count > 1 {
                            Text("\(count) 个来源")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                    }

                    Text(item.displayTitle)
                        .font(.title2.weight(.bold))
                        .fixedSize(horizontal: false, vertical: true)

                    HStack(spacing: 6) {
                        Text(item.sourceName)
                        if let published = item.publishedDate {
                            Text("· " + FeedDate.relative(published))
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)

                    if let impact = item.impactScore {
                        VStack(alignment: .leading, spacing: 6) {
                            Label("学界震动 \(String(format: "%.0f", impact)) / 10", systemImage: "bolt.fill")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.orange)
                            if let reason = item.impactReason, !reason.isEmpty {
                                Text(reason)
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .padding(14)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(.orange.opacity(0.08), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    }

                    VStack(alignment: .leading, spacing: 8) {
                        Label(
                            item.isLLMOverview ? "LLM 深度速览 · \(item.evidenceLabel)" : "离线速览 · \(item.evidenceLabel)",
                            systemImage: item.isLLMOverview ? "sparkles" : "text.magnifyingglass"
                        )
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.secondary)
                        Text(item.displayOverview)
                            .font(.body)
                            .lineSpacing(4)
                            .fixedSize(horizontal: false, vertical: true)
                        if !item.displayKeyPoints.isEmpty {
                            VStack(alignment: .leading, spacing: 6) {
                                Text("要点")
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.secondary)
                                ForEach(Array(item.displayKeyPoints.enumerated()), id: \.offset) { entry in
                                    HStack(alignment: .top, spacing: 6) {
                                        Text("•")
                                            .foregroundStyle(.secondary)
                                        Text(entry.element)
                                            .font(.subheadline)
                                            .foregroundStyle(.secondary)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                }
                            }
                            .padding(.top, 2)
                        }
                        if !item.displayCaveat.isEmpty {
                            HStack(alignment: .top, spacing: 6) {
                                Image(systemName: "exclamationmark.triangle")
                                    .font(.caption)
                                    .foregroundStyle(.orange)
                                Text("注意：" + item.displayCaveat)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .padding(.top, 2)
                        }
                        Text(item.isLLMOverview
                             ? (item.hasFullText
                                ? "深度速览由模型基于抓取到的全文生成，请以原文为准。"
                                : "深度速览由模型基于摘要生成，未抓取到全文。")
                             : "离线模式仅做摘要提取，未生成深度速览。")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 16, style: .continuous))

                    if !item.displayWhy.isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            Label("为什么值得看", systemImage: "lightbulb.fill")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.yellow)
                            Text(item.displayWhy)
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                    }

                    if let tags = item.tags, !tags.isEmpty {
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 6) {
                                ForEach(Array(tags.enumerated()), id: \.offset) { entry in
                                    Text(entry.element)
                                        .font(.caption)
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 4)
                                        .background(.secondary.opacity(0.12), in: Capsule())
                                }
                            }
                        }
                    }

                    if let sources = item.sources, sources.count > 1 {
                        VStack(alignment: .leading, spacing: 6) {
                            Label("同事件报道", systemImage: "link")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.secondary)
                            ForEach(sources, id: \.stableID) { source in
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(source.name ?? "来源")
                                        .font(.caption.weight(.semibold))
                                    Text(source.title ?? "")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .lineLimit(2)
                                }
                            }
                        }
                    }

                    if let original = item.summaryOriginal, !original.isEmpty {
                        DisclosureGroup("原始摘要 / 来源文本") {
                            Text(original)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineSpacing(3)
                                .padding(.top, 6)
                        }
                        .font(.subheadline)
                    }

                    if let url = item.linkURL {
                        Button {
                            store.markRead(item)
                            openURL(url)
                        } label: {
                            Label("打开原文", systemImage: "arrow.up.right.square")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.large)
                        .padding(.top, 4)
                    }
                }
                .padding(20)
            }
            .navigationTitle("资讯速览")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("关闭") { dismiss() }
                }
            }
        }
        .preferredColorScheme(.dark)
        .onAppear {
            store.markRead(item)
        }
    }
}

private struct FeedSettingsView: View {
    @ObservedObject var store: FeedStore
    @Binding var feedURL: String
    @Environment(\.dismiss) private var dismiss
    @State private var draftURL: String = ""

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("https://…/feed.json", text: $draftURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button {
                        let trimmed = draftURL.trimmingCharacters(in: .whitespacesAndNewlines)
                        feedURL = trimmed
                        Task { await store.refresh(feedURLString: trimmed) }
                    } label: {
                        Label("保存并刷新", systemImage: "arrow.clockwise")
                    }
                    Button(role: .destructive) {
                        draftURL = ""
                        feedURL = ""
                        Task { await store.refresh(feedURLString: "") }
                    } label: {
                        Label("清空并恢复内置示例", systemImage: "arrow.uturn.backward")
                    }
                } header: {
                    Text("feedURL（静态 feed.json）")
                } footer: {
                    Text("留空或拉取失败时显示 App 内置的 sample_feed.json。可填入 GitHub Actions 生成文件的 raw 地址。")
                }

                Section {
                    Button {
                        Task { @MainActor in
                            _ = await store.scheduleHighScoreUnread()
                        }
                    } label: {
                        Label("排程高分未读（≥8.0）", systemImage: "bell.badge")
                    }
                    Button {
                        Task { @MainActor in
                            await store.sendTestNotification()
                        }
                    } label: {
                        Label("测试推送一条资讯通知", systemImage: "bell")
                    }
                    LabeledContent("高分未读", value: "\(store.highScoreUnreadCount) 条")
                    LabeledContent("待触发资讯通知", value: "\(store.scheduledCount) 条")
                } header: {
                    Text("本地通知（复用 UNUserNotificationCenter）")
                } footer: {
                    Text("只用普通 active 通知，不依赖 APNs，也不申请 timeSensitive。每轮最多排 4 条、间隔 6 秒；点击通知会打开原文。")
                }

                Section {
                    LabeledContent("当前数据", value: store.isUsingSample ? "内置示例" : "远端 feed")
                    LabeledContent("状态", value: store.statusMessage)
                    if let updated = store.lastUpdated {
                        LabeledContent("上次刷新", value: updated.formatted(date: .abbreviated, time: .shortened))
                    }
                    Button {
                        store.markAllRead()
                    } label: {
                        Label("全部标为已读", systemImage: "checkmark.circle")
                    }
                } header: {
                    Text("状态")
                }
            }
            .navigationTitle("资讯设置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                }
            }
            .onAppear {
                draftURL = feedURL
            }
        }
    }
}
