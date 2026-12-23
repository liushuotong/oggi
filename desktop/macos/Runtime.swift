import Foundation

/// Both developer builds and relocatable DMGs use the same runtime lookup.
struct AppRuntime {
    let python: String
    let bin: String
    let folder: String
    let bundled: Bool

    init(_ resources: URL) throws {
        let config = try JSONDecoder().decode([String:String].self,
            from:Data(contentsOf:resources.appendingPathComponent("config.json")))
        let home = FileManager.default.homeDirectoryForCurrentUser
        bundled = config["runtime"] == "bundled"
        if bundled {
            let directory = resources.appendingPathComponent("runtime/bin")
            python = directory.appendingPathComponent("python3.11").path
            bin = [directory.path,home.appendingPathComponent(".local/bin").path,
                   "/opt/homebrew/bin","/usr/local/bin"].joined(separator:":")
            let workspace = home.appendingPathComponent("oggi",isDirectory:true)
            folder = workspace.path
        } else {
            guard let interpreter = config["python"], let directory = config["folder"],
                  let paths = config["bin"] else {throw CocoaError(.fileReadCorruptFile)}
            python = interpreter
            folder = directory
            bin = paths
        }
        guard FileManager.default.isExecutableFile(atPath:python) else {throw CocoaError(.fileNoSuchFile)}
    }
}
