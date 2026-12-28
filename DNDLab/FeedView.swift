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
    @Environment(\.openURL) private var openURL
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
                            FeedCard(item: item, isRead: store.isRead(item)) {
                                store.markRead(item)
                                if let url = item.linkURL {
                                    openURL(url)
                                }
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
                Task { await store.refreshPendingState() }
            }
            .sheet(isPresented: $showSettings) {
                FeedSettingsView(store: store, feedURL: $feedURL)
            }
        }
    }

    private var overviewCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(store.overview?.title ?? "DNDLab · 睡眠与神经 AI 资讯")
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
    let onOpen: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Text(String(format: "%.1f", item.score))
                    .font(.caption.weight(.bold).monospacedDigit())
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .foregroundStyle(scoreColor)
                    .background(scoreColor.opacity(0.14), in: Capsule())
                Text(item.categoryLabel)
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .foregroundStyle(categoryColor)
                    .background(categoryColor.opacity(0.12), in: Capsule())
                Text(item.itemTypeLabel)
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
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

            Button(action: onOpen) {
                Text(item.displayTitle)
                    .font(.headline)
                    .foregroundStyle(isRead ? .secondary : .primary)
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .buttonStyle(.plain)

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
                Button(action: onOpen) {
                    Label("原文", systemImage: "arrow.up.right.square")
                        .font(.caption2)
                }
                .buttonStyle(.borderless)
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
