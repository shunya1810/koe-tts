import Cocoa

final class Server {
    let base = URL(string: "http://127.0.0.1:8733/")!
    let folder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/koe-tts/models")
    private let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
    private let env = ProcessInfo.processInfo.environment
    private var child: Process?
    private var startup: Task<Bool, Never>?
    private(set) var presets: [String] = []
    private(set) var error = "サーバーを起動できません"

    private var models: URL? {
        var dirs = [folder, repo.appendingPathComponent("models")]
        if let path = env["KOE_TTS_MODELS_DIR"], !path.isEmpty {
            dirs.insert(URL(fileURLWithPath: (path as NSString).expandingTildeInPath), at: 0)
        }
        return dirs.first { dir in
            ["bf16", "q8", "policy-F"].contains { name in
                ["talker.gguf", "codec.gguf"].allSatisfy {
                    FileManager.default.isReadableFile(atPath: dir.appendingPathComponent(name + "/" + $0).path)
                }
            }
        }
    }

    private func ping() async -> Bool {
        let request = URLRequest(url: base.appendingPathComponent("ping"), timeoutInterval: 1)
        let result = try? await URLSession.shared.data(for: request)
        return result?.0 == Data("koe-tts-v1".utf8)
    }

    @MainActor private func start() async -> Bool {
        if await ping() { return true }
        guard let models else { error = "モデル未配置"; return false }
        if child?.isRunning != true {
            let files = FileManager.default
            let resources = Bundle.main.resourceURL!
            let bundled = files.fileExists(atPath: resources.appendingPathComponent("koe_tts/cli.py").path)
            let root = bundled ? resources : repo
            let engine = bundled ? resources.deletingLastPathComponent().appendingPathComponent("MacOS/koe-tts-engine")
                                 : repo.appendingPathComponent("build/koe-tts-engine")
            guard let python = ["/usr/bin/python3", "/opt/homebrew/bin/python3"].first(where: files.isExecutableFile) else {
                error = "Python 3 が必要です"
                return false
            }
            let process = Process()
            process.currentDirectoryURL = root
            process.executableURL = URL(fileURLWithPath: python)
            process.environment = env.merging(["KOE_TTS_WEB_DIR": root.appendingPathComponent("web").path,
                                               "KOE_TTS_ENGINE": engine.path]) { _, new in new }
            process.arguments = ["-E", "-B", "-m", "koe_tts.cli", "serve", "--port", "8733",
                                 "--api", "--models-dir", models.path]
            do { try process.run() } catch { return false }
            child = process
        }
        for _ in 0..<80 {
            try? await Task.sleep(nanoseconds: 150_000_000)
            if await ping() { return true }
            if child?.isRunning != true { break }
        }
        return false
    }

    @MainActor func ensure() async -> Bool {
        if let startup { return await startup.value }
        let attempt = Task { @MainActor in
            error = "サーバーを起動できません"
            presets = []
            guard await start() else { return false }
            struct Health: Decodable { let presets: [String]; let engine: Bool }
            guard let (data, _) = try? await URLSession.shared.data(from: base.appendingPathComponent("health")),
                  let health = try? JSONDecoder().decode(Health.self, from: data), health.engine else { return false }
            presets = health.presets
            if presets.isEmpty { error = "モデル未配置"; return false }
            return true
        }
        startup = attempt
        defer { startup = nil }
        return await attempt.value
    }

    func speech(_ text: String, preset: String) async throws -> Data {
        var request = URLRequest(url: base.appendingPathComponent("v1/audio/speech"), timeoutInterval: 600)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let key = env["KOE_API_KEY"], !key.isEmpty {
            request.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
        }
        request.httpBody = try JSONEncoder().encode(["input": text, "model": preset, "response_format": "wav"])
        let (data, response) = try await URLSession.shared.data(for: request)
        switch (response as? HTTPURLResponse)?.statusCode {
        case 200: return data
        case 401: throw Failure(message: "API キーを確認してください")
        case 404: throw Failure(message: "サーバーの --api が必要です")
        case 409: throw Failure(message: "別の合成が進行中です")
        case 503: throw Failure(message: "モデル・空き容量・メモリを確認してください")
        default: throw URLError(.badServerResponse)
        }
    }

    struct Failure: Error { let message: String }

    func quit() {
        guard let child, child.isRunning else { return }
        child.terminate()
        for _ in 0..<200 {
            if !child.isRunning { return }
            Thread.sleep(forTimeInterval: 0.05)
        }
        if child.isRunning { kill(child.processIdentifier, SIGKILL) }
        child.waitUntilExit()
    }
}
