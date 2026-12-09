//
//  StorageSection.swift
//  Madeira
//
//  madeira-bcd: Settings > Storage -- what the runtime keeps on the phone and a
//  way to take back the space. Frame captures (the overlay's CAP), session logs
//  and the shader caches all grow without the user ever seeing them; a phone
//  that fills up kills the game mid-session in ways that look like our bugs.
//

import SwiftUI

struct StorageItem: Identifiable {
    let id: String
    let title: String
    let detail: String
    let deletable: Bool
    let urls: () -> [URL]
}

final class StorageModel: ObservableObject {
    @Published private(set) var sizes: [String: Int64] = [:]
    @Published private(set) var busy = false
    /// madeira-doge: what iOS reports for the volume Madeira's files are on. `free` is free right now;
    /// `reclaimable` is what iOS says it can still free when space is needed (deleted files it has not
    /// given back yet, caches), i.e. volumeAvailableCapacityForImportantUsage minus the free space.
    @Published private(set) var volume: (free: Int64, reclaimable: Int64)?

    static func volumeSpace() -> (free: Int64, reclaimable: Int64)? {
        guard let docs = documents,
              let v = try? docs.resourceValues(forKeys: [.volumeAvailableCapacityKey, .volumeAvailableCapacityForImportantUsageKey]),
              let free = v.volumeAvailableCapacity else { return nil }
        let important = v.volumeAvailableCapacityForImportantUsage ?? Int64(free)
        return (Int64(free), max(0, important - Int64(free)))
    }

    static var documents: URL? { FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first }

    /// C:\users\<name>\AppData\Local\Madeira\ShaderCache for every profile.
    static func d3d12ShaderCaches() -> [URL] {
        guard let users = GameLibrary.driveC?.appendingPathComponent("users"),
              let names = try? FileManager.default.contentsOfDirectory(atPath: users.path) else { return [] }
        return names.map {
            users.appendingPathComponent($0).appendingPathComponent("AppData/Local/Madeira/ShaderCache", isDirectory: true)
        }.filter { FileManager.default.fileExists(atPath: $0.path) }
    }

    /// madeira-doge: hidden entries at the top of Documents, such as the Files app's
    /// .Trash (files deleted from "On My iPhone > Madeira" can stay there, out of sight,
    /// while still taking space). Madeira's own short-lived link temporaries are skipped.
    static func hiddenDocuments() -> [URL] {
        guard let docs = documents,
              let names = try? FileManager.default.contentsOfDirectory(atPath: docs.path) else { return [] }
        return names.filter { $0.hasPrefix(".") && !$0.hasPrefix(".madeira-link-") }
            .map { docs.appendingPathComponent($0) }
    }

    /// madeira-doge: visible entries at the top of Documents that no other row counts.
    static func otherDocuments() -> [URL] {
        guard let docs = documents,
              let names = try? FileManager.default.contentsOfDirectory(atPath: docs.path) else { return [] }
        let counted: Set<String> = ["wine", "capture", "logs", "madeira-log.prev.txt", "shadercache", "Recovered"]
        return names.filter { !$0.hasPrefix(".") && !counted.contains($0) }.map { docs.appendingPathComponent($0) }
    }

    static let items: [StorageItem] = [
        StorageItem(id: "hidden", title: "Hidden files in Madeira's folder",
                    detail: "Files deleted in the Files app that stay hidden here (.Trash) and other hidden items; games and saves are not touched. The arrow moves them to a Recovered folder instead of deleting them", deletable: true,
                    urls: { StorageModel.hiddenDocuments() }),
        StorageItem(id: "capture", title: "Frame captures",
                    detail: "Written by the overlay's CAP button", deletable: true,
                    urls: { [StorageModel.documents?.appendingPathComponent("capture", isDirectory: true)].compactMap { $0 } }),
        StorageItem(id: "logs", title: "Session logs",
                    detail: "Earlier games' logs (the newest 40 are kept)", deletable: true,
                    urls: { [StorageModel.documents?.appendingPathComponent("logs", isDirectory: true),
                             StorageModel.documents?.appendingPathComponent("madeira-log.prev.txt")].compactMap { $0 } }),
        StorageItem(id: "sc12", title: "D3D12 shader cache",
                    detail: "Converted shaders; deleting it makes the next start convert them again", deletable: true,
                    urls: { StorageModel.d3d12ShaderCaches() }),
        StorageItem(id: "sc11", title: "D3D11 shader cache",
                    detail: "DXMT's compiled shaders", deletable: true,
                    urls: { [StorageModel.documents?.appendingPathComponent("shadercache", isDirectory: true)].compactMap { $0 } }),
        StorageItem(id: "pack", title: "Update pack",
                    detail: "Settings > Updates", deletable: false,
                    urls: { [UpdatePacks.baseDir].compactMap { $0 } }),
        StorageItem(id: "drive", title: "Windows drive (C:)",
                    detail: "Games, saves and the Windows files", deletable: false,
                    urls: { [GameLibrary.driveC].compactMap { $0 } }),
        // madeira-doge: the rest of the app's container, so that nothing Madeira holds is left out of this list.
        StorageItem(id: "recovered", title: "Recovered folder",
                    detail: "Files brought back with the arrow above (Files > On My iPhone > Madeira > Recovered)", deletable: false,
                    urls: { [StorageModel.documents?.appendingPathComponent("Recovered", isDirectory: true)].compactMap { $0 } }),
        StorageItem(id: "otherdocs", title: "Other items in Madeira's folder",
                    detail: "Everything else at the top of On My iPhone > Madeira, outside the Windows drive", deletable: false,
                    urls: { StorageModel.otherDocuments() }),
        StorageItem(id: "library", title: "App data outside Madeira's folder",
                    detail: "The app's Library folder (settings, update packs, caches); not visible in the Files app", deletable: false,
                    urls: { [URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library", isDirectory: true)] }),
        StorageItem(id: "tmp", title: "Temporary files",
                    detail: "The app's tmp folder; not visible in the Files app", deletable: false,
                    urls: { [URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("tmp", isDirectory: true)] }),
    ]

    func refresh() {
        guard !busy else { return }
        busy = true
        DispatchQueue.global(qos: .utility).async {
            var out: [String: Int64] = [:]
            for item in StorageModel.items {
                out[item.id] = item.urls().reduce(Int64(0)) { $0 + StorageModel.size(of: $1) }
            }
            let space = StorageModel.volumeSpace()
            if let space { fputs("[storage] volume free=\(space.free) reclaimable=\(space.reclaimable)\n", stderr) }
            DispatchQueue.main.async {
                self.volume = space
                self.sizes = out
                self.busy = false
            }
        }
    }

    func clear(_ item: StorageItem) {
        guard item.deletable else { return }
        DispatchQueue.global(qos: .utility).async {
            for u in item.urls() { try? FileManager.default.removeItem(at: u) }
            DispatchQueue.main.async { self.refresh() }
        }
    }

    /// madeira-doge: moves the hidden entries out to Documents/Recovered, where the Files app
    /// shows them. The contents of .Trash (what the Files app deleted) are moved one by one under
    /// their own names; any other hidden entry is moved whole, without its leading dot. A move
    /// inside Documents is a rename: nothing is copied and nothing is deleted. A name that is
    /// taken gets " 2", " 3", ... Returns how many entries were moved and how many could not be.
    static func recoverHidden(documents docs: URL, fm: FileManager = .default) -> (moved: Int, failed: Int) {
        let out = docs.appendingPathComponent("Recovered", isDirectory: true)
        var sources: [(URL, String)] = []
        let names = (try? fm.contentsOfDirectory(atPath: docs.path)) ?? []
        for name in names.sorted() where name.hasPrefix(".") && !name.hasPrefix(".madeira-link-") {
            let url = docs.appendingPathComponent(name)
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: url.path, isDirectory: &isDir) else { continue }
            if name == ".Trash", isDir.boolValue {
                for child in ((try? fm.contentsOfDirectory(atPath: url.path)) ?? []).sorted() {
                    sources.append((url.appendingPathComponent(child), child))
                }
            } else {
                let bare = String(name.drop(while: { $0 == "." }))
                sources.append((url, bare.isEmpty ? "hidden" : bare))
            }
        }
        guard !sources.isEmpty, (try? fm.createDirectory(at: out, withIntermediateDirectories: true)) != nil else {
            return (0, sources.count)
        }
        var moved = 0, failed = 0
        for (from, name) in sources {
            let visible = name.hasPrefix(".") ? String(name.drop(while: { $0 == "." })) : name
            let base = visible.isEmpty ? "hidden" : visible
            var to = out.appendingPathComponent(base)
            var n = 2
            while fm.fileExists(atPath: to.path), n < 1000 { to = out.appendingPathComponent(base + " \(n)"); n += 1 }
            do { try fm.moveItem(at: from, to: to); moved += 1 } catch { failed += 1 }
        }
        return (moved, failed)
    }

    func recover(done: @escaping (String) -> Void) {
        guard let docs = StorageModel.documents else { return }
        DispatchQueue.global(qos: .utility).async {
            let r = StorageModel.recoverHidden(documents: docs)
            fputs("[storage] recover hidden: moved=\(r.moved) failed=\(r.failed)\n", stderr)
            DispatchQueue.main.async {
                done(r.moved == 0 && r.failed == 0 ? "There was nothing to move."
                     : "Moved \(r.moved) item\(r.moved == 1 ? "" : "s") to the Recovered folder (Files > On My iPhone > Madeira > Recovered)."
                       + (r.failed > 0 ? " \(r.failed) could not be moved and stay hidden." : ""))
                self.refresh()
            }
        }
    }

    /// Allocated bytes under `url` (a file or a directory; symlinks are not followed).
    static func size(of url: URL) -> Int64 {
        let fm = FileManager.default
        let keys: [URLResourceKey] = [.isRegularFileKey, .totalFileAllocatedSizeKey, .fileAllocatedSizeKey]
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: url.path, isDirectory: &isDir) else { return 0 }
        if !isDir.boolValue {
            let v = try? url.resourceValues(forKeys: Set(keys))
            return Int64(v?.totalFileAllocatedSize ?? v?.fileAllocatedSize ?? 0)
        }
        var total: Int64 = 0
        if let e = fm.enumerator(at: url, includingPropertiesForKeys: keys, options: [], errorHandler: { _, _ in true }) {
            for case let f as URL in e {
                guard let v = try? f.resourceValues(forKeys: Set(keys)), v.isRegularFile == true else { continue }
                total += Int64(v.totalFileAllocatedSize ?? v.fileAllocatedSize ?? 0)
            }
        }
        return total
    }
}

struct StorageSection: View {
    @StateObject private var model = StorageModel()
    @State private var confirm: StorageItem?
    @State private var confirmRecover = false
    @State private var recoverResult: String?

    var body: some View {
        Section {
            ForEach(StorageModel.items) { item in
                HStack(spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.title)
                        Text(item.detail).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text(sizeText(item))
                        .font(.footnote.monospacedDigit())
                        .foregroundStyle(.secondary)
                    if item.id == "hidden" {   // madeira-doge: bring deleted files back instead of deleting them
                        Button { confirmRecover = true } label: { Image(systemName: "arrow.uturn.backward") }
                            .buttonStyle(.borderless)
                            .disabled((model.sizes[item.id] ?? 0) == 0)
                            .accessibilityLabel("Move hidden files to the Recovered folder")
                    }
                    if item.deletable {
                        Button(role: .destructive) { confirm = item } label: { Image(systemName: "trash") }
                            .buttonStyle(.borderless)
                            .disabled((model.sizes[item.id] ?? 0) == 0)
                    }
                }
            }
            if let space = model.volume {   // madeira-doge: free space as iOS reports it to the app
                HStack(spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Free space on this iPhone")
                        Text("Free right now, as iOS reports it").font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text(ByteCountFormatter.string(fromByteCount: space.free, countStyle: .file))
                        .font(.footnote.monospacedDigit()).foregroundStyle(.secondary)
                }
                HStack(spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("iOS can free up when needed")
                        Text("Space iOS still holds (deleted files it has not given back, caches) and releases when something needs it; counted under System Data in iPhone Storage").font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text(ByteCountFormatter.string(fromByteCount: space.reclaimable, countStyle: .file))
                        .font(.footnote.monospacedDigit()).foregroundStyle(.secondary)
                }
            }
        } header: {
            HStack {
                Text("Storage")
                if model.busy { Spacer(); ProgressView() }
            }
        } footer: {
            Text("Sizes are what each item takes on this phone. Nothing here touches games or saves.")
        }
        .onAppear { model.refresh() }
        .confirmationDialog("Move the hidden files to a Recovered folder?", isPresented: $confirmRecover, titleVisibility: .visible) {
            Button("Move to Recovered") { model.recover { recoverResult = $0 } }
        } message: {
            Text("Files deleted in the Files app are moved to On My iPhone > Madeira > Recovered, where you can open them and move them back. Nothing is deleted and no extra space is used.")
        }
        .alert("Hidden files", isPresented: Binding(get: { recoverResult != nil }, set: { if !$0 { recoverResult = nil } })) {
            Button("OK", role: .cancel) { }
        } message: { Text(recoverResult ?? "") }
        .confirmationDialog(confirm.map { "Delete \($0.title.lowercased())?" } ?? "",
                            isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } }),
                            titleVisibility: .visible,
                            presenting: confirm) { item in
            Button("Delete", role: .destructive) { model.clear(item) }
        } message: { item in
            Text(item.detail)
        }
    }

    private func sizeText(_ item: StorageItem) -> String {
        guard let s = model.sizes[item.id] else { return "…" }
        return ByteCountFormatter.string(fromByteCount: s, countStyle: .file)
    }
}
