import Foundation
import Vision
import CoreGraphics
import ImageIO

struct OCRLine: Codable {
    let bbox: [Int] // [ymin, xmin, ymax, xmax] normalized 0..1000, top-left origin
    let text: String
    let confidence: Float
}

struct OCRResult: Codable {
    let image_path: String
    let raw_width: Int
    let raw_height: Int
    let rotation_cw: Int
    let rotated_width: Int
    let rotated_height: Int
    let orientation_scores: [String: Double]
    let line_count: Int
    let char_count: Int
    let avg_confidence: Double
    let elapsed_ms: Int
    let lines: [OCRLine]
}

func loadCGImage(path: String) -> CGImage? {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    // Apply EXIF orientation if present via thumbnail/transform? No: read raw pixel buffer so
    // Python/PIL and Swift agree 100% on raw_width/raw_height and rotation_cw.
    return CGImageSourceCreateImageAtIndex(src, 0, nil)
}

func resizeImage(_ image: CGImage, maxDim: Int) -> CGImage {
    let w = image.width
    let h = image.height
    let maxSide = max(w, h)
    if maxSide <= maxDim { return image }
    let scale = Double(maxDim) / Double(maxSide)
    let nw = max(1, Int(Double(w) * scale))
    let nh = max(1, Int(Double(h) * scale))
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil, width: nw, height: nh, bitsPerComponent: 8, bytesPerRow: 0,
        space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else { return image }
    ctx.interpolationQuality = .high
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: nw, height: nh))
    return ctx.makeImage() ?? image
}

func rotateCGImage(_ image: CGImage, degreesCW: Int) -> CGImage {
    let deg = ((degreesCW % 360) + 360) % 360
    if deg == 0 { return image }
    let w = image.width
    let h = image.height
    let outW = (deg == 90 || deg == 270) ? h : w
    let outH = (deg == 90 || deg == 270) ? w : h
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil, width: outW, height: outH, bitsPerComponent: 8, bytesPerRow: 0,
        space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else { return image }

    // CoreGraphics uses bottom-left origin, positive angle = counter-clockwise
    switch deg {
    case 90:
        ctx.translateBy(x: 0, y: CGFloat(outH))
        ctx.rotate(by: -CGFloat.pi / 2)
    case 180:
        ctx.translateBy(x: CGFloat(outW), y: CGFloat(outH))
        ctx.rotate(by: CGFloat.pi)
    case 270:
        ctx.translateBy(x: CGFloat(outW), y: 0)
        ctx.rotate(by: CGFloat.pi / 2)
    default:
        break
    }
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    return ctx.makeImage() ?? image
}

func runVisionOCR(_ image: CGImage, accurate: Bool) -> [OCRLine] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = accurate ? .accurate : .fast
    request.recognitionLanguages = ["en-US"]
    request.usesLanguageCorrection = accurate

    let handler = VNImageRequestHandler(cgImage: image, orientation: .up, options: [:])
    do {
        try handler.perform([request])
    } catch {
        return []
    }
    guard let observations = request.results else { return [] }
    var out: [OCRLine] = []
    out.reserveCapacity(observations.count)
    for obs in observations {
        guard let cand = obs.topCandidates(1).first else { continue }
        let text = cand.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { continue }
        let bb = obs.boundingBox // Vision: bottom-left origin, normalized 0..1
        let xmin = max(0, min(1000, Int(round(bb.minX * 1000.0))))
        let xmax = max(0, min(1000, Int(round(bb.maxX * 1000.0))))
        let ymin = max(0, min(1000, Int(round((1.0 - bb.maxY) * 1000.0))))
        let ymax = max(0, min(1000, Int(round((1.0 - bb.minY) * 1000.0))))
        out.append(OCRLine(bbox: [ymin, xmin, ymax, xmax], text: text, confidence: cand.confidence))
    }
    return out
}

func scoreOrientation(_ lines: [OCRLine]) -> Double {
    var score: Double = 0.0
    for l in lines {
        let letters = l.text.unicodeScalars.filter { CharacterSet.letters.contains($0) }.count
        if letters < 3 { continue }
        let bw = max(1, l.bbox[3] - l.bbox[1])
        let bh = max(1, l.bbox[2] - l.bbox[0])
        // Reward horizontal multi-letter lines strongly; Vision upright lines have bw > bh
        let aspectBonus = (bw > bh) ? 1.0 : 0.15
        score += Double(letters) * Double(l.confidence) * aspectBonus
    }
    return score
}

func detectRotationCW(_ image: CGImage) -> (Int, [String: Double]) {
    let thumb = resizeImage(image, maxDim: 1100)
    var scores: [String: Double] = [:]
    var bestDeg = 0
    var bestScore = -1.0
    // Test 0 first; if portrait and 0 already has strong clear score, still check 180?
    // Checking all 4 on a 1100px thumb with .fast takes ~120ms total and catches upside-down pages too!
    for deg in [0, 90, 270, 180] {
        let rotated = rotateCGImage(thumb, degreesCW: deg)
        let lines = runVisionOCR(rotated, accurate: false)
        let sc = scoreOrientation(lines)
        scores["\(deg)"] = (sc * 100).rounded() / 100
        // Slight preference for 0° if scores are virtually tied (within 5%)
        let effective = (deg == 0) ? sc * 1.05 : sc
        if effective > bestScore {
            bestScore = effective
            bestDeg = deg
        }
    }
    return (bestDeg, scores)
}

guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: vision_ocr <image_path>\n", stderr)
    exit(2)
}

let path = CommandLine.arguments[1]
let t0 = DispatchTime.now()

guard let rawImg = loadCGImage(path: path) else {
    fputs("Failed to load image: \(path)\n", stderr)
    exit(1)
}

let (rotCW, scores) = detectRotationCW(rawImg)
let upright = rotateCGImage(rawImg, degreesCW: rotCW)
let lines = runVisionOCR(upright, accurate: true)

let elapsedMs = Int((DispatchTime.now().uptimeNanoseconds - t0.uptimeNanoseconds) / 1_000_000)
let charCount = lines.reduce(0) { $0 + $1.text.count }
let avgConf: Double = lines.isEmpty ? 0.0 : (lines.reduce(0.0) { $0 + Double($1.confidence) } / Double(lines.count))

let result = OCRResult(
    image_path: path,
    raw_width: rawImg.width,
    raw_height: rawImg.height,
    rotation_cw: rotCW,
    rotated_width: upright.width,
    rotated_height: upright.height,
    orientation_scores: scores,
    line_count: lines.count,
    char_count: charCount,
    avg_confidence: (avgConf * 10000).rounded() / 10000,
    elapsed_ms: elapsedMs,
    lines: lines
)

let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
let data = try encoder.encode(result)
FileHandle.standardOutput.write(data)
FileHandle.standardOutput.write(Data([0x0A]))
