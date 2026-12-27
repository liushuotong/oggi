// Local, window-scoped image processing for oggi. All bounds use a top-left origin.
import Foundation
import Vision
import UniformTypeIdentifiers
import ImageIO

typealias Fields = [String: JSONValue]
func failure(_ code: String, _ message: String) -> NativeFailure { .init(code: code, message: message) }

extension JSONValue {
    var items: [JSONValue] { if case .array(let a) = self { return a }; return [] }
    var rect: CGRect? {
        let v = items.compactMap { $0.number }
        guard v.count == 4, v.allSatisfy({ $0.isFinite }), v[2] > 0, v[3] > 0 else { return nil }
        return CGRect(x: v[0], y: v[1], width: v[2], height: v[3])
    }
}
extension CGRect {
    var json: JSONValue { .array([minX, minY, width, height].map { .number(Double($0)) }) }
}
func protectedField(_ role: String, _ subrole: String?, _ labels: [String?]) -> Bool {
    if role.localizedCaseInsensitiveContains("secure") || subrole?.localizedCaseInsensitiveContains("secure") == true { return true }
    guard ["AXTextField","AXTextArea","AXComboBox","AXSearchField"].contains(role) else { return false }
    return labels.compactMap { $0 }.contains {
        $0.range(of: #"password|passcode|one.time.code|verification.code|api[_ -]?key|secret|密码|验证码|密钥"#, options: [.regularExpression,.caseInsensitive]) != nil
    }
}
extension AXTextNode {
    var oggiProtected: Bool { protectedField(role, subrole, [title, description, identifier, placeholder]) }
}

enum LocalVision {
    static func read(_ encoded: String, area: CGRect? = nil, region: CGRect? = nil, ocr: Bool, png: Bool) throws -> Fields {
        let invalid = failure("INVALID_IMAGE", "请提供可读取的 PNG 图片。")
        let payload = encoded.hasPrefix("data:image/png;base64,") ? String(encoded.dropFirst(22)) : encoded
        guard payload.utf8.count <= 64 * 1024 * 1024, let bytes = Data(base64Encoded: payload),
              bytes.starts(with: [137,80,78,71,13,10,26,10]),
              let source = CGImageSourceCreateWithData(bytes as CFData, nil),
              let meta = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = meta[kCGImagePropertyPixelWidth] as? Int, let height = meta[kCGImagePropertyPixelHeight] as? Int,
              (1...32000).contains(width), (1...32000).contains(height), width * height <= 84_000_000 else { throw invalid }
        let area = area ?? CGRect(x: 0,y: 0,width: width,height: height)
        let box = region ?? area
        guard area.contains(box), !box.isEmpty else { throw failure("INVALID_REGION", "截图范围超出窗口。") }
        let scaleX = CGFloat(width)/area.width, scaleY = CGFloat(height)/area.height
        let crop = CGRect(x: box.minX * scaleX, y: box.minY * scaleY,
                          width: box.width * scaleX, height: box.height * scaleY).integral
        guard let full = CGImageSourceCreateImageAtIndex(source, 0, nil),
              let view = full.cropping(to: crop) else { throw invalid }
        let scale = min(1,1600.0 / Double(max(view.width,view.height)))
        let w = max(1,Int(Double(view.width)*scale)), h = max(1,Int(Double(view.height)*scale))
        guard let ctx = CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:0,
                                  space:CGColorSpaceCreateDeviceRGB(),bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { throw invalid }
        ctx.interpolationQuality = .high
        ctx.draw(view, in: CGRect(x:0,y:0,width:w,height:h))
        guard let image = ctx.makeImage() else { throw invalid }
        var out: Fields = ["width":.number(Double(area.width)), "height":.number(Double(area.height)), "region":box.json,
                           "pixelWidth":.number(Double(w)), "pixelHeight":.number(Double(h))]
        if ocr {
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
            request.usesLanguageCorrection = false
            try VNImageRequestHandler(cgImage:image).perform([request])
            var rows: [JSONValue] = [], lines: [String] = []
            for item in (request.results ?? []).prefix(350) {
                guard let candidate = item.topCandidates(1).first else { continue }
                let b = item.boundingBox
                let rect = CGRect(x:box.minX+b.minX*box.width,y:box.minY+(1-b.maxY)*box.height,
                                  width:b.width*box.width,height:b.height*box.height)
                let name = String(candidate.string.prefix(500))
                rows.append(.object(["name":.string(name),"bounds":rect.json]))
                lines.append(name)
            }
            out["items"] = .array(rows)
            out["text"] = .string(String(lines.joined(separator:"\n").prefix(20000)))
        }
        if png {
            let data = NSMutableData()
            guard let dest = CGImageDestinationCreateWithData(data,UTType.png.identifier as CFString,1,nil) else { throw invalid }
            CGImageDestinationAddImage(dest,image,nil)
            guard CGImageDestinationFinalize(dest) else { throw invalid }
            out["png"] = .string(data.base64EncodedString())
        }
        return out
    }
}
