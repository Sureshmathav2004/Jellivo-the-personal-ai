import Foundation
import Security

/// Where the laptop is and the secret that lets this phone in. Kept in the iPhone's keychain.
struct Pairing: Codable, Equatable {
    let host: String
    let token: String

    /// Reads the link in the laptop's code: https://laptop.tailnet.ts.net/#token
    init?(link: String) {
        guard let url = URL(string: link.trimmingCharacters(in: .whitespacesAndNewlines)), url.scheme == "https",
              let host = url.host(), let token = url.fragment(), token.count > 20 else { return nil }
        self.host = host
        self.token = token
    }

    var socket: URL? { URL(string: "wss://\(host)/ws") }

    private static let query: [CFString: Any] = [
        kSecClass: kSecClassGenericPassword, kSecAttrService: "personal-ai", kSecAttrAccount: "laptop",
    ]

    static func load() -> Pairing? {
        var found: CFTypeRef?
        let wanted = query.merging([kSecReturnData: true]) { $1 }
        guard SecItemCopyMatching(wanted as CFDictionary, &found) == errSecSuccess, let data = found as? Data else { return nil }
        return try? JSONDecoder().decode(Pairing.self, from: data)
    }

    func save() {
        guard let data = try? JSONEncoder().encode(self) else { return }
        Pairing.erase()
        let item = Pairing.query.merging([
            kSecValueData: data, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]) { $1 }
        SecItemAdd(item as CFDictionary, nil)
    }

    static func erase() { SecItemDelete(query as CFDictionary) }
}
