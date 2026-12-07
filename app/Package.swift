// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "UIAutomate",
    platforms: [.macOS("26.0")],  // SpeechAnalyzer, Apple's on-device speech-to-text, is new in macOS 26
    targets: [
        .executableTarget(
            name: "UIAutomate",
            path: "Sources/UIAutomate",
            swiftSettings: [.swiftLanguageMode(.v5)]
        ),
    ]
)
