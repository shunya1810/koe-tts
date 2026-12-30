import Cocoa
import Carbon
import ApplicationServices
import AVFoundation

let app = NSApplication.shared
let prefs = UserDefaults.standard
let delegate = Reader()

final class Reader: NSObject, NSApplicationDelegate, NSMenuDelegate, AVAudioPlayerDelegate {
    let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    let hud = HUD()
    let server = Server()
    var hotkey: EventHotKeyRef?
    var request: Task<Void, Never>?
    var player: AVAudioPlayer?
    var prompted = false
    var state = "準備中"
    var shortcut: String { prefs.bool(forKey: "control") ? "⌃⇧Space" : "⌥⇧Space" }
    var preset: String {
        let saved = prefs.string(forKey: "preset") ?? ""
        return server.presets.contains(saved) ? saved : server.presets.first ?? ""
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        menu.autoenablesItems = false
        menu.delegate = self
        status.menu = menu
        update(state)
        var event = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
            delegate.toggle()
            return noErr
        }, 1, &event, nil, nil)
        bind()
        hud.show("Koe TTS を起動中…", brief: false)
        Task { @MainActor in
            let ready = await server.ensure()
            if request == nil { update(ready ? "待機中" : server.error) }
            hud.show(ready ? "Koe TTS 待機中 · メニューバー / " + shortcut : server.error, brief: true)
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        studio()
        return true
    }

    func refresh() {
        Task { @MainActor in
            let ready = await server.ensure()
            if request == nil { update(ready ? "待機中" : server.error) }
        }
    }

    func bind() {
        if let hotkey { UnregisterEventHotKey(hotkey) }
        hotkey = nil
        let flags = prefs.bool(forKey: "control") ? controlKey : optionKey
        let id = EventHotKeyID(signature: 0x4B4F4554, id: 1)
        if RegisterEventHotKey(UInt32(kVK_Space), UInt32(flags | shiftKey), id,
                               GetApplicationEventTarget(), 0, &hotkey) != noErr {
            hud.show("ショートカットを登録できません", brief: true)
        }
    }

    var toggleTitle: String {
        (request == nil ? "選択テキストを読み上げ" : "停止") + "   " + shortcut
    }

    func update(_ title: String) {
        state = title
        status.button?.image = waveform([6, 18, 12])
        status.button?.toolTip = "Koe TTS · " + title
        if let menu = status.menu, menu.numberOfItems >= 3 {
            menu.item(at: 0)?.title = title + " · " + (hotkey == nil ? "登録失敗" : shortcut)
            menu.item(at: 1)?.title = toggleTitle
            menu.item(at: 2)?.isEnabled = request == nil
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        @discardableResult
        func item(_ title: String, _ action: Selector?, in parent: NSMenu) -> NSMenuItem {
            let entry = parent.addItem(withTitle: title, action: action, keyEquivalent: "")
            entry.target = self
            entry.isEnabled = action != nil
            return entry
        }
        item(state + " · " + (hotkey == nil ? "登録失敗" : shortcut), nil, in: menu)
        item(toggleTitle, #selector(toggle), in: menu)
        item("クリップボードを読み上げ", #selector(clipboard), in: menu).isEnabled = request == nil
        item("スタジオ Web UI を開く", #selector(studio), in: menu)
        menu.addItem(.separator())
        func submenu(_ title: String) -> NSMenu {
            let entry = item(title, nil, in: menu)
            entry.isEnabled = true
            let sub = NSMenu()
            sub.autoenablesItems = false
            entry.submenu = sub
            return sub
        }
        let precision = submenu("合成精度")
        for key in ["BF16", "Q8", "F"] {
            let choice = item(key, #selector(choose), in: precision)
            choice.isEnabled = server.presets.contains(key)
            choice.state = key == preset ? .on : .off
        }
        let keys = submenu("ショートカット")
        for (index, name) in ["Option", "Control"].enumerated() {
            let choice = item(name + " + Shift + Space", #selector(change), in: keys)
            choice.tag = index
            choice.state = prefs.bool(forKey: "control") == (index == 1) ? .on : .off
        }
        item("モデルフォルダを開く", #selector(folder), in: menu)
        menu.addItem(.separator())
        item("Koe TTS を終了", #selector(quit), in: menu)
        if request == nil { refresh() }
    }

    @objc func choose(_ sender: NSMenuItem) { prefs.set(sender.title, forKey: "preset") }

    @objc func change(_ sender: NSMenuItem) {
        prefs.set(sender.tag == 1, forKey: "control")
        bind()
    }

    @objc func folder() {
        try? FileManager.default.createDirectory(at: server.folder, withIntermediateDirectories: true)
        NSWorkspace.shared.open(server.folder)
    }

    @objc func studio() {
        Task { @MainActor in
            if await server.ensure() { NSWorkspace.shared.open(server.base) }
            else { hud.show(server.error, brief: true) }
        }
    }

    func selection() async -> String {
        let board = NSPasteboard.general
        let previous = board.string(forType: .string)
        guard AXIsProcessTrusted() else {
            if !prompted {
                prompted = true
                let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
                _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
            }
            return previous ?? ""
        }
        guard let down = CGEvent(keyboardEventSource: nil, virtualKey: 8, keyDown: true),
              let up = CGEvent(keyboardEventSource: nil, virtualKey: 8, keyDown: false) else {
            return previous ?? ""
        }
        let saved: [NSPasteboardItem] = board.pasteboardItems?.map { item in
            let copy = NSPasteboardItem()
            for type in item.types {
                if let data = item.data(forType: type) { copy.setData(data, forType: type) }
            }
            return copy
        } ?? []
        let count = board.changeCount
        down.flags = .maskCommand
        up.flags = .maskCommand
        down.post(tap: .cghidEventTap)
        up.post(tap: .cghidEventTap)
        // Finish restoring the clipboard even when the user stops during copy.
        await withCheckedContinuation { continuation in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) { continuation.resume() }
        }
        guard board.changeCount != count else { return previous ?? "" }
        let copied = board.string(forType: .string) ?? ""
        board.clearContents()
        if !saved.isEmpty { board.writeObjects(saved as [NSPasteboardWriting]) }
        return copied.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? previous ?? "" : copied
    }

    @objc func toggle() {
        if request != nil { finish("停止"); return }
        read(selectionOnly: true)
    }

    @objc func clipboard() { read(selectionOnly: false) }

    func read(selectionOnly: Bool) {
        guard request == nil else { return }
        request = Task { @MainActor in
            let raw = selectionOnly ? await selection() : NSPasteboard.general.string(forType: .string) ?? ""
            guard !Task.isCancelled else { return }
            let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { finish("テキストがありません"); return }
            let ready = await server.ensure()
            guard !Task.isCancelled else { return }
            guard ready else { finish(server.error, status: server.error); return }
            do {
                let data = try await server.speech(String(text.unicodeScalars.prefix(1500)), preset: preset)
                try Task.checkCancellation()
                let audio = try AVAudioPlayer(data: data)
                audio.delegate = self
                guard audio.play() else { finish("再生できません"); return }
                player = audio
                update("読み上げ中...")
                hud.show(state, speaking: true)
            } catch {
                if !Task.isCancelled { finish((error as? Server.Failure)?.message ?? "合成に失敗しました") }
            }
        }
        update("生成中...")
        hud.show(state)
    }

    func finish(_ message: String, status: String = "待機中") {
        player?.stop()
        player = nil
        request?.cancel()
        request = nil
        update(status)
        hud.show(message, brief: true)
    }

    func audioPlayerDidFinishPlaying(_ audio: AVAudioPlayer, successfully flag: Bool) {
        if audio === player { finish(flag ? "停止" : "再生できません") }
    }

    func audioPlayerDecodeErrorDidOccur(_ audio: AVAudioPlayer, error: Error?) {
        if audio === player { finish("再生できません") }
    }

    @objc func quit() { NSApp.terminate(nil) }
    func applicationWillTerminate(_ notification: Notification) {
        if let hotkey { UnregisterEventHotKey(hotkey) }
        player?.stop()
        request?.cancel()
        server.quit()
    }
}

app.delegate = delegate
app.run()
