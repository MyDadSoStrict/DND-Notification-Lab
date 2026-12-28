#!/usr/bin/env bash
#
# 安装 Xcode（从 developer.apple.com 下载的 .xip）
# 用法： ./install-xcode.sh ~/Downloads/Xcode_26.3.xip
#
# 这个脚本只做「解压 + 放置 + 配置」，不做任何需要 Apple ID 的网络请求。
# 需要你输入一次 Mac 管理员密码（xcode-select / license 要用）。

set -euo pipefail

XIP="${1:-}"
if [[ -z "$XIP" ]]; then
    echo "用法: ./install-xcode.sh <Xcode_xx.xip 的路径>"
    exit 1
fi
XIP="${XIP/#\~/$HOME}"

[[ -f "$XIP" ]] || { echo "❌ 找不到文件: $XIP"; exit 1; }

SIZE=$(stat -f%z "$XIP")
if (( SIZE < 2000000000 )); then
    echo "❌ 文件只有 $((SIZE / 1024 / 1024)) MB，看起来没下完（正常 3–5 GB）"
    exit 1
fi
echo "✓ 文件大小 $((SIZE / 1024 / 1024)) MB"

echo
echo "→ 校验 Apple 签名……"
pkgutil --check-signature "$XIP" | sed -n '1,6p'

echo
FREE_GB=$(( $(df -k / | awk 'NR==2{print $4}') / 1024 / 1024 ))
echo "→ 当前可用空间 ${FREE_GB} GB"
if (( FREE_GB < 30 )); then
    echo "❌ 空间不足。Xcode 26 解压后约 20 GB，峰值需要 ~26 GB。"
    echo "   建议先清到 35 GB 以上再运行本脚本。"
    exit 1
fi

if [[ -d /Applications/Xcode.app ]]; then
    echo "⚠️ /Applications/Xcode.app 已存在。"
    echo "   如果要重装：sudo mv /Applications/Xcode.app /Applications/Xcode.old.app"
    exit 1
fi

echo
echo "→ 解压到 /Applications（3–10 分钟，中途不要关终端）"
ditto -x -k "$XIP" /Applications

echo "→ 去掉隔离属性"
sudo xattr -dr com.apple.quarantine /Applications/Xcode.app || true

echo "→ 切换 xcode-select 到 Xcode"
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer

echo "→ 接受许可协议"
sudo xcodebuild -license accept

echo "→ 安装首次启动组件"
sudo xcodebuild -runFirstLaunch

echo
echo "=== 验证 ==="
xcodebuild -version
xcrun --sdk iphoneos --show-sdk-version
swift --version | head -1

echo
echo "✓ 完成。可以打开 Xcode 了。"
echo "  可选：装 iOS 模拟器运行时（约 8 GB）"
echo "        xcodebuild -downloadPlatform iOS"
