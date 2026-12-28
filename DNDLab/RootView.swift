//
//  RootView.swift
//  DNDLab
//
//  Two-tab shell: the original DND experiment stays untouched under "实验",
//  the new AIHOT-style feed lives under "资讯".
//

import SwiftUI

struct ContentView: View {
    /// Launch with `-open-feed` to start on the 资讯 tab (used by simulator checks).
    @State private var selectedTab: Int = ProcessInfo.processInfo.arguments.contains("-open-feed") ? 1 : 0

    var body: some View {
        TabView(selection: $selectedTab) {
            LabView()
                .tag(0)
                .tabItem {
                    Label("实验", systemImage: "bell.badge")
                }
            FeedView()
                .tag(1)
                .tabItem {
                    Label("资讯", systemImage: "newspaper")
                }
        }
    }
}
