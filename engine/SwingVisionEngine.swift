import Foundation
import AVFoundation
import Vision
import CoreImage
import CoreGraphics
import Accelerate

struct Point2D: Codable {
    var x: Double
    var y: Double
    var confidence: Double
}

struct ShaftObservation: Codable {
    var angleDeg: Double      // 0 = right (+x), 90 = down (+y), -90 = up (-y), +/-180 = left (-x)
    var tipX: Double
    var tipY: Double
    var lengthPx: Double
    var confidence: Double
}

struct FrameObservation: Codable {
    var index: Int
    var timestamp: Double
    var joints: [String: Point2D]
    var grip: Point2D
    var shaft: ShaftObservation
    var motionEnergy: Double
}

struct AudioImpactInfo: Codable {
    var hasAudio: Bool
    var frameIndex: Int
    var timestamp: Double
    var peakRatio: Double
    var envelopePerFrame: [Double]
}

struct BallInfo: Codable {
    var x: Double
    var y: Double
    var radiusPx: Double
    var confidence: Double
}

struct VisionAnalysisOutput: Codable {
    var videoPath: String
    var width: Int
    var height: Int
    var fps: Double
    var duration: Double
    var frameCount: Int
    var cameraView: String      // "DTL" or "FO"
    var cameraConfidence: Double
    var handedness: String      // "RH" or "LH"
    var golferROI: [Double]     // [x, y, w, h] in pixels
    var ball: BallInfo
    var audioImpact: AudioImpactInfo
    var frames: [FrameObservation]
}

// MARK: - Helpers

func clamp<T: Comparable>(_ val: T, _ lo: T, _ hi: T) -> T {
    return min(max(val, lo), hi)
}

func angleDiffDeg(_ a: Double, _ b: Double) -> Double {
    var d = (a - b).truncatingRemainder(dividingBy: 360.0)
    if d > 180.0 { d -= 360.0 }
    if d < -180.0 { d += 360.0 }
    return d
}

func normalizeAngleDeg(_ a: Double) -> Double {
    var d = a.truncatingRemainder(dividingBy: 360.0)
    if d > 180.0 { d -= 360.0 }
    if d <= -180.0 { d += 360.0 }
    return d
}

// Extract upright CGImage and half-resolution grayscale buffer for fast CV shaft/ball analysis
struct RawFrame {
    let index: Int
    let timestamp: Double
    let cgImage: CGImage
    let grayHalf: [UInt8]   // width/2 x height/2 grayscale
}

func makeGrayscale(_ cgImage: CGImage, width gw: Int, height gh: Int) -> [UInt8] {
    var buf = [UInt8](repeating: 0, count: gw * gh)
    let colorSpace = CGColorSpaceCreateDeviceGray()
    if let ctx = CGContext(
        data: &buf,
        width: gw,
        height: gh,
        bitsPerComponent: 8,
        bytesPerRow: gw,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.none.rawValue
    ) {
        ctx.interpolationQuality = .medium
        ctx.draw(cgImage, in: CGRect(x: 0, y: 0, width: gw, height: gh))
    }
    return buf
}

func extractAudioEnvelope(asset: AVAsset, frameTimestamps: [Double], fps: Double) -> AudioImpactInfo {
    let audioTracks = asset.tracks(withMediaType: .audio)
    guard let track = audioTracks.first, !frameTimestamps.isEmpty else {
        return AudioImpactInfo(hasAudio: false, frameIndex: -1, timestamp: 0, peakRatio: 0, envelopePerFrame: [])
    }
    guard let reader = try? AVAssetReader(asset: asset) else {
        return AudioImpactInfo(hasAudio: false, frameIndex: -1, timestamp: 0, peakRatio: 0, envelopePerFrame: [])
    }
    let settings: [String: Any] = [
        AVFormatIDKey: kAudioFormatLinearPCM,
        AVLinearPCMBitDepthKey: 16,
        AVLinearPCMIsFloatKey: false,
        AVLinearPCMIsBigEndianKey: false,
        AVLinearPCMIsNonInterleaved: false
    ]
    let output = AVAssetReaderTrackOutput(track: track, outputSettings: settings)
    output.alwaysCopiesSampleData = false
    guard reader.canAdd(output) else {
        return AudioImpactInfo(hasAudio: false, frameIndex: -1, timestamp: 0, peakRatio: 0, envelopePerFrame: [])
    }
    reader.add(output)
    reader.startReading()

    var sampleRate: Double = 44100.0
    var channels: Int = 1
    if let desc = track.formatDescriptions.first {
        let fmtDesc = desc as! CMAudioFormatDescription
        if let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(fmtDesc)?.pointee {
            if asbd.mSampleRate > 0 { sampleRate = asbd.mSampleRate }
            if asbd.mChannelsPerFrame > 0 { channels = Int(asbd.mChannelsPerFrame) }
        }
    }

    var highFreqEnergyPerFrame = [Double](repeating: 0.0, count: frameTimestamps.count)
    var sampleIdx = 0
    var prevSample: Double = 0.0
    var baseAudioPts: Double? = nil

    while reader.status == .reading, let sbuf = output.copyNextSampleBuffer() {
        let sbufPts = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sbuf))
        if baseAudioPts == nil && sbufPts.isFinite {
            baseAudioPts = sbufPts
        }
        guard let block = CMSampleBufferGetDataBuffer(sbuf) else { continue }
        var length = 0
        var dataPtr: UnsafeMutablePointer<Int8>?
        if CMBlockBufferGetDataPointer(block, atOffset: 0, lengthAtOffsetOut: nil, totalLengthOut: &length, dataPointerOut: &dataPtr) == kCMBlockBufferNoErr,
           let ptr = dataPtr {
            let totalInt16 = length / 2
            let bufStartT = sbufPts.isFinite ? sbufPts : ((baseAudioPts ?? 0.0) + Double(sampleIdx) / sampleRate)
            ptr.withMemoryRebound(to: Int16.self, capacity: totalInt16) { i16Ptr in
                var i = 0
                var localSample = 0
                while i + channels <= totalInt16 {
                    var mono: Double = 0
                    for c in 0..<channels {
                        mono += Double(i16Ptr[i + c]) / 32768.0
                    }
                    mono /= Double(channels)
                    // First-difference high-pass emphasizes sharp impact "crack/thwack" over low wind noise
                    let diff = mono - prevSample
                    prevSample = mono
                    // Subtract ~8ms acoustic propagation + AAC encoder priming
                    let t = max(0.0, bufStartT + Double(localSample) / sampleRate - 0.008)
                    let fIdx = clamp(Int(floor(t * fps)), 0, frameTimestamps.count - 1)
                    let e = diff * diff
                    if e > highFreqEnergyPerFrame[fIdx] {
                        highFreqEnergyPerFrame[fIdx] = e
                    }
                    sampleIdx += 1
                    localSample += 1
                    i += channels
                }
            }
        }
    }

    let sorted = highFreqEnergyPerFrame.sorted()
    let median = sorted.isEmpty ? 1e-9 : max(sorted[sorted.count / 2], 1e-9)
    // Search middle 15%..88% of clip for impact peak
    let lo = max(1, Int(Double(frameTimestamps.count) * 0.15))
    let hi = min(frameTimestamps.count - 1, Int(Double(frameTimestamps.count) * 0.88))
    var bestIdx = lo
    var bestVal = -1.0
    if lo <= hi {
        for idx in lo...hi {
            if highFreqEnergyPerFrame[idx] > bestVal {
                bestVal = highFreqEnergyPerFrame[idx]
                bestIdx = idx
            }
        }
    }
    let ratio = bestVal / median
    let normalizedEnv = highFreqEnergyPerFrame.map { sqrt($0) }
    return AudioImpactInfo(
        hasAudio: bestVal > 1e-6,
        frameIndex: bestIdx,
        timestamp: frameTimestamps[bestIdx],
        peakRatio: ratio,
        envelopePerFrame: normalizedEnv
    )
}

func runPoseOnImage(_ cgImage: CGImage, cropRect: CGRect, fullWidth: Double, fullHeight: Double) -> [String: Point2D] {
    let targetImg: CGImage
    let ox: Double
    let oy: Double
    let cw: Double
    let ch: Double

    if let cropped = cgImage.cropping(to: cropRect) {
        targetImg = cropped
        ox = Double(cropRect.origin.x)
        oy = Double(cropRect.origin.y)
        cw = Double(cropRect.width)
        ch = Double(cropRect.height)
    } else {
        targetImg = cgImage
        ox = 0
        oy = 0
        cw = fullWidth
        ch = fullHeight
    }

    let req = VNDetectHumanBodyPoseRequest()
    let handler = VNImageRequestHandler(cgImage: targetImg, options: [:])
    try? handler.perform([req])

    guard let observations = req.results, !observations.isEmpty else {
        return [:]
    }

    // Pick largest / most central person observation
    var bestObs: VNHumanBodyPoseObservation?
    var bestScore = -1.0
    for obs in observations {
        guard let pts = try? obs.recognizedPoints(.all) else { continue }
        var minX = 1.0, maxX = 0.0, minY = 1.0, maxY = 0.0
        var validCount = 0
        var confSum = 0.0
        for (_, p) in pts where p.confidence > 0.2 {
            minX = min(minX, Double(p.location.x))
            maxX = max(maxX, Double(p.location.x))
            minY = min(minY, Double(p.location.y))
            maxY = max(maxY, Double(p.location.y))
            validCount += 1
            confSum += Double(p.confidence)
        }
        guard validCount >= 5 else { continue }
        let area = max(0.01, (maxX - minX) * (maxY - minY))
        let centerDist = hypot(0.5 * (minX + maxX) - 0.5, 0.5 * (minY + maxY) - 0.5)
        let score = area * confSum / (0.3 + centerDist)
        if score > bestScore {
            bestScore = score
            bestObs = obs
        }
    }

    guard let chosen = bestObs, let recognized = try? chosen.recognizedPoints(.all) else {
        return [:]
    }

    let mapping: [(String, VNHumanBodyPoseObservation.JointName)] = [
        ("nose", .nose),
        ("neck", .neck),
        ("leftEye", .leftEye),
        ("rightEye", .rightEye),
        ("leftEar", .leftEar),
        ("rightEar", .rightEar),
        ("leftShoulder", .leftShoulder),
        ("rightShoulder", .rightShoulder),
        ("leftElbow", .leftElbow),
        ("rightElbow", .rightElbow),
        ("leftWrist", .leftWrist),
        ("rightWrist", .rightWrist),
        ("root", .root),
        ("leftHip", .leftHip),
        ("rightHip", .rightHip),
        ("leftKnee", .leftKnee),
        ("rightKnee", .rightKnee),
        ("leftAnkle", .leftAnkle),
        ("rightAnkle", .rightAnkle)
    ]

    var out: [String: Point2D] = [:]
    for (name, jn) in mapping {
        if let p = recognized[jn], p.confidence > 0.05 {
            let px = ox + Double(p.location.x) * cw
            let py = oy + (1.0 - Double(p.location.y)) * ch
            out[name] = Point2D(x: px, y: py, confidence: Double(p.confidence))
        }
    }
    return out
}

// Smooth noisy joints across frames using confidence-weighted local Gaussian kernel
func smoothJointTrajectories(_ rawJoints: [[String: Point2D]], jointNames: [String]) -> [[String: Point2D]] {
    let n = rawJoints.count
    guard n > 0 else { return rawJoints }
    var result = rawJoints
    for name in jointNames {
        var xs = [Double](repeating: 0, count: n)
        var ys = [Double](repeating: 0, count: n)
        var cs = [Double](repeating: 0, count: n)

        // First fill gaps by linear interpolation between confident frames
        var validIndices: [Int] = []
        for i in 0..<n {
            if let p = rawJoints[i][name], p.confidence > 0.2 {
                validIndices.append(i)
            }
        }
        guard !validIndices.isEmpty else { continue }

        for i in 0..<n {
            if let p = rawJoints[i][name], p.confidence > 0.2 {
                xs[i] = p.x
                ys[i] = p.y
                cs[i] = p.confidence
            } else {
                // Find surrounding valid frames
                var prevIdx = validIndices.first!
                var nextIdx = validIndices.last!
                for vi in validIndices {
                    if vi <= i { prevIdx = vi }
                    if vi >= i { nextIdx = vi; break }
                }
                let p0 = rawJoints[prevIdx][name]!
                let p1 = rawJoints[nextIdx][name]!
                if nextIdx == prevIdx {
                    xs[i] = p0.x
                    ys[i] = p0.y
                    cs[i] = 0.15
                } else {
                    let alpha = Double(i - prevIdx) / Double(nextIdx - prevIdx)
                    xs[i] = p0.x + alpha * (p1.x - p0.x)
                    ys[i] = p0.y + alpha * (p1.y - p0.y)
                    cs[i] = 0.18
                }
            }
        }

        // Light temporal smoothing (radius 2, sigma 1.0) so fast wrist motion isn't oversmoothed
        let isFastJoint = (name == "leftWrist" || name == "rightWrist" || name == "leftElbow" || name == "rightElbow")
        let radius = isFastJoint ? 1 : 2
        let sigma = isFastJoint ? 0.85 : 1.25

        for i in 0..<n {
            var wx = 0.0, wy = 0.0, wSum = 0.0
            for k in max(0, i - radius)...min(n - 1, i + radius) {
                let dt = Double(k - i)
                let g = exp(-0.5 * (dt * dt) / (sigma * sigma))
                let w = g * max(0.15, cs[k])
                wx += xs[k] * w
                wy += ys[k] * w
                wSum += w
            }
            if wSum > 0 {
                result[i][name] = Point2D(x: wx / wSum, y: wy / wSum, confidence: cs[i])
            }
        }
    }
    return result
}

// MARK: - Main CLI

let args = CommandLine.arguments
guard args.count >= 3 else {
    fputs("Usage: swing_vision <video_path> <output_json_path> [--handedness RH|LH] [--view AUTO|DTL|FO]\n", stderr)
    exit(1)
}

let videoPath = args[1]
let outputJsonPath = args[2]
var handedness = "RH"
var forcedView = "AUTO"

var argIdx = 3
while argIdx < args.count {
    if args[argIdx] == "--handedness", argIdx + 1 < args.count {
        handedness = args[argIdx + 1].uppercased()
        argIdx += 2
    } else if args[argIdx] == "--view", argIdx + 1 < args.count {
        forcedView = args[argIdx + 1].uppercased()
        argIdx += 2
    } else {
        argIdx += 1
    }
}

let url = URL(fileURLWithPath: videoPath)
let asset = AVURLAsset(url: url)
guard let videoTrack = asset.tracks(withMediaType: .video).first else {
    fputs("Error: No video track found in \(videoPath)\n", stderr)
    exit(2)
}

let naturalSize = videoTrack.naturalSize
let prefTransform = videoTrack.preferredTransform
let transformedRect = CGRect(origin: .zero, size: naturalSize).applying(prefTransform)
let fullW = Int(abs(transformedRect.width).rounded())
let fullH = Int(abs(transformedRect.height).rounded())
let nominalFPS = Double(videoTrack.nominalFrameRate > 0 ? videoTrack.nominalFrameRate : 30.0)
let durationSec = CMTimeGetSeconds(asset.duration)

guard let reader = try? AVAssetReader(asset: asset) else {
    fputs("Error: Failed to create AVAssetReader\n", stderr)
    exit(3)
}

let videoSettings: [String: Any] = [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA
]
let trackOutput = AVAssetReaderTrackOutput(track: videoTrack, outputSettings: videoSettings)
trackOutput.alwaysCopiesSampleData = false
reader.add(trackOutput)
reader.startReading()

let ciContext = CIContext(options: [.useSoftwareRenderer: false])
let shiftTransform = prefTransform.concatenating(
    CGAffineTransform(translationX: -transformedRect.origin.x, y: -transformedRect.origin.y)
)
// AVAssetTrack.preferredTransform is defined in top-left (Y-down) coordinates, whereas
// CIImage uses bottom-left (Y-up) coordinates. Conjugate by vertical flips so ±90°/180°
// rotations and mirrors produce the exact upright frame shown by AVPlayer and ffmpeg.
let ciTransform = CGAffineTransform(a: 1, b: 0, c: 0, d: -1, tx: 0, ty: naturalSize.height)
    .concatenating(shiftTransform)
    .concatenating(CGAffineTransform(a: 1, b: 0, c: 0, d: -1, tx: 0, ty: CGFloat(fullH)))

let gw = fullW / 2
let gh = fullH / 2
var rawFrames: [RawFrame] = []
var fIndex = 0

while reader.status == .reading, let sbuf = trackOutput.copyNextSampleBuffer() {
    guard let pb = CMSampleBufferGetImageBuffer(sbuf) else { continue }
    let pts = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sbuf))
    var ciImg = CIImage(cvPixelBuffer: pb)
    if !prefTransform.isIdentity {
        ciImg = ciImg.transformed(by: ciTransform)
    }
    let rect = CGRect(x: 0, y: 0, width: fullW, height: fullH)
    if let cgImg = ciContext.createCGImage(ciImg, from: rect) {
        let gray = makeGrayscale(cgImg, width: gw, height: gh)
        rawFrames.append(RawFrame(index: fIndex, timestamp: pts.isFinite ? pts : Double(fIndex) / nominalFPS, cgImage: cgImg, grayHalf: gray))
        fIndex += 1
    }
}

guard rawFrames.count >= 5 else {
    fputs("Error: Too few frames decoded (\(rawFrames.count))\n", stderr)
    exit(4)
}

let actualFPS: Double
if rawFrames.count > 1 {
    let dt = rawFrames.last!.timestamp - rawFrames.first!.timestamp
    actualFPS = dt > 0.01 ? Double(rawFrames.count - 1) / dt : nominalFPS
} else {
    actualFPS = nominalFPS
}

// 1. Audio transient impact detection (refined kinematically after pose pass so range neighbors cannot hijack it)
let timestamps = rawFrames.map { $0.timestamp }
var audioImpact = extractAudioEnvelope(asset: asset, frameTimestamps: timestamps, fps: actualFPS)

// 2. Coarse pass on sample frames to determine generous Golfer + Club Swing ROI
var sampleIndices: [Int] = []
let step = max(1, rawFrames.count / 12)
for i in stride(from: 0, to: rawFrames.count, by: step) {
    sampleIndices.append(i)
}

var minPersonX = Double(fullW), maxPersonX = 0.0
var minPersonY = Double(fullH), maxPersonY = 0.0
var foundCoarse = false
let fullRect = CGRect(x: 0, y: 0, width: fullW, height: fullH)

for idx in sampleIndices {
    let pts = runPoseOnImage(rawFrames[idx].cgImage, cropRect: fullRect, fullWidth: Double(fullW), fullHeight: Double(fullH))
    for (_, p) in pts where p.confidence > 0.25 {
        minPersonX = min(minPersonX, p.x)
        maxPersonX = max(maxPersonX, p.x)
        minPersonY = min(minPersonY, p.y)
        maxPersonY = max(maxPersonY, p.y)
        foundCoarse = true
    }
}

let roiRect: CGRect
if foundCoarse {
    let pw = max(120.0, maxPersonX - minPersonX)
    let ph = max(240.0, maxPersonY - minPersonY)
    // Pad generously for full golf club arc in all directions
    let padX = max(pw * 0.95, ph * 0.45)
    let padTop = ph * 0.48
    let padBottom = ph * 0.22
    let rx = clamp(minPersonX - padX, 0.0, Double(fullW - 64))
    let ry = clamp(minPersonY - padTop, 0.0, Double(fullH - 64))
    let rw = clamp((maxPersonX + padX) - rx, 64.0, Double(fullW) - rx)
    let rh = clamp((maxPersonY + padBottom) - ry, 64.0, Double(fullH) - ry)
    roiRect = CGRect(x: rx.rounded(), y: ry.rounded(), width: rw.rounded(), height: rh.rounded())
} else {
    roiRect = fullRect
}

// 3. High-resolution Pose pass on EVERY frame within golfer ROI
var perFrameRawJoints = [[String: Point2D]](repeating: [:], count: rawFrames.count)
for i in 0..<rawFrames.count {
    perFrameRawJoints[i] = runPoseOnImage(
        rawFrames[i].cgImage,
        cropRect: roiRect,
        fullWidth: Double(fullW),
        fullHeight: Double(fullH)
    )
}

let allJointNames = [
    "nose", "neck", "leftEye", "rightEye", "leftEar", "rightEar",
    "leftShoulder", "rightShoulder", "leftElbow", "rightElbow",
    "leftWrist", "rightWrist", "root", "leftHip", "rightHip",
    "leftKnee", "rightKnee", "leftAnkle", "rightAnkle"
]
let smoothedJoints = smoothJointTrajectories(perFrameRawJoints, jointNames: allJointNames)

// 4. Auto-detect Camera View (DTL vs FO) from setup frames (first 15% of frames)
let setupEnd = max(3, min(12, rawFrames.count / 6))
var hipWidthRatios: [Double] = []
var ankleWidthRatios: [Double] = []
var shoulderWidthRatios: [Double] = []
var wristForwardOffsets: [Double] = []

for i in 0..<setupEnd {
    let j = smoothedJoints[i]
    guard let ls = j["leftShoulder"], let rs = j["rightShoulder"],
          let lh = j["leftHip"], let rh = j["rightHip"],
          let la = j["leftAnkle"], let ra = j["rightAnkle"] else { continue }
    let shoulderMidY = 0.5 * (ls.y + rs.y)
    let ankleMidY = 0.5 * (la.y + ra.y)
    let bodyH = max(80.0, ankleMidY - shoulderMidY)
    hipWidthRatios.append(abs(lh.x - rh.x) / bodyH)
    ankleWidthRatios.append(abs(la.x - ra.x) / bodyH)
    shoulderWidthRatios.append(abs(ls.x - rs.x) / bodyH)
    if let lw = j["leftWrist"], let rw = j["rightWrist"] {
        let wristX = 0.5 * (lw.x + rw.x)
        let hipX = 0.5 * (lh.x + rh.x)
        wristForwardOffsets.append((wristX - hipX) / bodyH)
    }
}

func medianOf(_ arr: [Double], defaultVal: Double = 0.0) -> Double {
    guard !arr.isEmpty else { return defaultVal }
    let s = arr.sorted()
    return s[s.count / 2]
}

let medHipW = medianOf(hipWidthRatios, defaultVal: 0.15)
let medAnkleW = medianOf(ankleWidthRatios, defaultVal: 0.15)
let medShoulderW = medianOf(shoulderWidthRatios, defaultVal: 0.20)
let medWristOffset = medianOf(wristForwardOffsets, defaultVal: 0.0)

let detectedView: String
let cameraConf: Double
if forcedView == "DTL" || forcedView == "FO" {
    detectedView = forcedView
    cameraConf = 1.0
} else {
    // In Face-On, stance width (ankles) and shoulder/hip horizontal separation are wide, and wrists sit centered between hips
    let foScore = (medAnkleW - 0.16) * 2.2 + (medShoulderW - 0.24) * 1.8 + (medHipW - 0.14) * 1.5 - abs(medWristOffset) * 2.0
    if foScore > 0.0 {
        detectedView = "FO"
        cameraConf = clamp(0.65 + foScore * 1.2, 0.55, 0.99)
    } else {
        detectedView = "DTL"
        cameraConf = clamp(0.65 - foScore * 1.2, 0.55, 0.99)
    }
}

// 5. Background Median Grayscale + Pre-Swing vs Post-Swing Median for Golf Ball Detection!
let pixelCount = gw * gh
var bgMedian = [UInt8](repeating: 0, count: pixelCount)
var preMedian = [UInt8](repeating: 0, count: pixelCount)
var postMedian = [UInt8](repeating: 0, count: pixelCount)

let bgSampleIdxs: [Int] = (0..<9).map { clamp(($0 * (rawFrames.count - 1)) / 8, 0, rawFrames.count - 1) }
let preIdxs: [Int] = Array(0..<min(7, rawFrames.count))
let postIdxs: [Int] = Array(max(0, rawFrames.count - 7)..<rawFrames.count)

for p in 0..<pixelCount {
    var vals = [UInt8]()
    vals.reserveCapacity(9)
    for idx in bgSampleIdxs { vals.append(rawFrames[idx].grayHalf[p]) }
    vals.sort()
    bgMedian[p] = vals[vals.count / 2]

    var pvals = [UInt8]()
    for idx in preIdxs { pvals.append(rawFrames[idx].grayHalf[p]) }
    pvals.sort()
    preMedian[p] = pvals[pvals.count / 2]

    var qvals = [UInt8]()
    for idx in postIdxs { qvals.append(rawFrames[idx].grayHalf[p]) }
    qvals.sort()
    postMedian[p] = qvals[qvals.count / 2]
}

// Compute Grip position per frame
var grips = [Point2D](repeating: Point2D(x: Double(fullW) * 0.5, y: Double(fullH) * 0.5, confidence: 0.1), count: rawFrames.count)
for i in 0..<rawFrames.count {
    let j = smoothedJoints[i]
    if let lw = j["leftWrist"], let rw = j["rightWrist"] {
        let wsum = max(1e-4, lw.confidence + rw.confidence)
        // Extend slightly past wrist joint center toward knuckles/grip (+12% along forearm)
        var gx = (lw.x * lw.confidence + rw.x * rw.confidence) / wsum
        var gy = (lw.y * lw.confidence + rw.y * rw.confidence) / wsum
        if let le = j["leftElbow"], let re = j["rightElbow"] {
            let ex = 0.5 * (le.x + re.x)
            let ey = 0.5 * (le.y + re.y)
            gx += 0.12 * (gx - ex)
            gy += 0.12 * (gy - ey)
        }
        grips[i] = Point2D(x: gx, y: gy, confidence: 0.5 * (lw.confidence + rw.confidence))
    } else if let lw = j["leftWrist"] {
        grips[i] = lw
    } else if let rw = j["rightWrist"] {
        grips[i] = rw
    }
}

// Reference golfer scale in full pixels from setup frames
var setupScaleHeights: [Double] = []
var setupFootYs: [Double] = []
var setupAnkleLeftX: [Double] = []
var setupAnkleRightX: [Double] = []
for i in 0..<setupEnd {
    let j = smoothedJoints[i]
    if let ls = j["leftShoulder"], let rs = j["rightShoulder"],
       let la = j["leftAnkle"], let ra = j["rightAnkle"] {
        let sy = 0.5 * (ls.y + rs.y)
        let ay = max(la.y, ra.y)
        setupScaleHeights.append(max(100.0, ay - sy))
        setupFootYs.append(ay)
        setupAnkleLeftX.append(la.x)
        setupAnkleRightX.append(ra.x)
    }
}
let torsoLegH = medianOf(setupScaleHeights, defaultVal: Double(fullH) * 0.25)
let footGroundY = medianOf(setupFootYs, defaultVal: Double(fullH) * 0.65)
let setupGripX = medianOf((0..<setupEnd).map { grips[$0].x }, defaultVal: Double(fullW) * 0.5)
let setupGripY = medianOf((0..<setupEnd).map { grips[$0].y }, defaultVal: Double(fullH) * 0.5)
let setupLAx = medianOf(setupAnkleLeftX, defaultVal: setupGripX)
let setupRAx = medianOf(setupAnkleRightX, defaultVal: setupGripX)

// 5b. Kinematic (Top -> Impact) estimate used both to filter out-of-window neighbor audio clacks
//     and to anchor Viterbi shaft tracking on visual impact (immune to Bluetooth/OnForm audio lag).
let nFramesAll = rawFrames.count
let minDownFr = max(3, Int((0.15 * actualFPS).rounded()))
let maxDownFr = max(10, Int((0.55 * actualFPS).rounded()))
var kinTopIdx = max(2, nFramesAll / 3)
var kinImpactIdx = max(kinTopIdx + minDownFr, nFramesAll / 2)
var bestKinScore = -1e18

let impLo = max(minDownFr + 2, Int(Double(nFramesAll) * 0.18))
let impHi = min(nFramesAll - 3, Int(Double(nFramesAll) * 0.90))
if impLo <= impHi {
    for idx in impLo...impHi {
        let topLo = max(1, idx - maxDownFr)
        let topHi = max(1, idx - minDownFr)
        guard topLo <= topHi else { continue }
        // Find highest hands (smallest y) in the prior backswing window
        var bestPriorIdx = topLo
        var minPriorY = grips[topLo].y
        for j in topLo...topHi {
            if grips[j].y < minPriorY {
                minPriorY = grips[j].y
                bestPriorIdx = j
            }
        }
        let rise = setupGripY - minPriorY
        let drop = grips[idx].y - minPriorY
        guard rise > torsoLegH * 0.22 && drop > rise * 0.45 else { continue }
        // At true impact, hands reach their lowest point (local max y) of the downswing arc
        let nextY = grips[min(nFramesAll - 1, idx + 1)].y
        let prevY = grips[max(0, idx - 1)].y
        let bottomBonus = (grips[idx].y >= prevY && grips[idx].y >= nextY) ? 55.0 : 0.0
        let riseAfter = max(0.0, grips[idx].y - grips[min(nFramesAll - 1, idx + max(1, Int((0.08 * actualFPS).rounded())))].y)
        let speedNow = hypot(grips[idx].x - grips[max(0, idx - 1)].x, grips[idx].y - prevY) * actualFPS
        let nearSetup = -abs(grips[idx].y - setupGripY) * 1.1 - abs(grips[idx].x - setupGripX) * (detectedView == "FO" ? 0.85 : 0.45)
        let score = drop * 1.9 + min(riseAfter, torsoLegH * 0.45) * 1.2 + bottomBonus + min(speedNow, 4000.0) * 0.03 + nearSetup
        if score > bestKinScore {
            bestKinScore = score
            kinTopIdx = bestPriorIdx
            kinImpactIdx = idx
        }
    }
}

// Re-select audioImpact.frameIndex inside the kinematically valid impact window [-0.07s .. +0.18s]
// so off-camera range neighbors hitting mid-backswing (or before address) never hijack impact!
if audioImpact.hasAudio && !audioImpact.envelopePerFrame.isEmpty {
    let envSq = audioImpact.envelopePerFrame.map { $0 * $0 }
    let sortedE = envSq.sorted()
    let medE = max(sortedE[sortedE.count / 2], 1e-9)
    let winLo = clamp(kinImpactIdx - max(2, Int((0.07 * actualFPS).rounded())), 0, nFramesAll - 1)
    let winHi = clamp(kinImpactIdx + max(5, Int((0.18 * actualFPS).rounded())), 0, nFramesAll - 1)
    var bestWinIdx = winLo
    var bestWinVal = -1.0
    if winLo <= winHi {
        for idx in winLo...winHi {
            if envSq[idx] > bestWinVal {
                bestWinVal = envSq[idx]
                bestWinIdx = idx
            }
        }
    }
    let winRatio = bestWinVal / medE
    if bestWinVal > 1e-6 && winRatio >= 8.0 {
        audioImpact = AudioImpactInfo(
            hasAudio: true,
            frameIndex: bestWinIdx,
            timestamp: timestamps[bestWinIdx],
            peakRatio: winRatio,
            envelopePerFrame: audioImpact.envelopePerFrame
        )
    } else {
        // No audio transient aligns with the actual swing; mark unreliable so analyzer uses kinematics
        audioImpact = AudioImpactInfo(
            hasAudio: false,
            frameIndex: kinImpactIdx,
            timestamp: timestamps[kinImpactIdx],
            peakRatio: winRatio,
            envelopePerFrame: audioImpact.envelopePerFrame
        )
    }
}

// 6. Detect Golf Ball at Address using (preMedian - postMedian) + 2D compact bright spot!
// In half-res coordinates:
let hGripX = setupGripX * 0.5
let hGripY = setupGripY * 0.5
let hGroundY = footGroundY * 0.5
let hScale = torsoLegH * 0.5

let searchXMin: Int
let searchXMax: Int
let searchYMin: Int
let searchYMax: Int

if detectedView == "DTL" {
    searchYMin = clamp(Int((hGroundY - hScale * 0.16).rounded()), 10, gh - 11)
    searchYMax = clamp(Int((hGroundY + hScale * 0.18).rounded()), 11, gh - 10)
    if handedness == "RH" {
        // Golfer stands left of ball, facing right; ball is to the right (+x) of grip
        searchXMin = clamp(Int((hGripX + hScale * 0.08).rounded()), 10, gw - 11)
        searchXMax = clamp(Int((hGripX + hScale * 0.72).rounded()), 11, gw - 10)
    } else {
        searchXMin = clamp(Int((hGripX - hScale * 0.72).rounded()), 10, gw - 11)
        searchXMax = clamp(Int((hGripX - hScale * 0.08).rounded()), 11, gw - 10)
    }
} else {
    // Face-On: ball sits closer to camera than golfer's feet, so in perspective it is AT or BELOW footGroundY
    // (never 50-80px above ankles where white range bay-divider blocks lie!).
    let minFoot = min(setupLAx, setupRAx) * 0.5
    let maxFoot = max(setupLAx, setupRAx) * 0.5
    searchXMin = clamp(Int((minFoot - hScale * 0.15).rounded()), 10, gw - 11)
    searchXMax = clamp(Int((maxFoot + hScale * 0.28).rounded()), 11, gw - 10)
    searchYMin = clamp(Int((hGroundY - hScale * 0.04).rounded()), 10, gh - 11)
    searchYMax = clamp(Int((hGroundY + hScale * 0.65).rounded()), 11, gh - 10)
}

var bestBallScore = -1.0
var bestBallHX = Int(hGripX)
var bestBallHY = Int(hGroundY)

if searchXMin < searchXMax && searchYMin < searchYMax {
    // Check both small (r=5, distant/DTL) and medium (r=9, close/FO teed ball) surround rings
    let ringRadii: [Int] = detectedView == "FO" ? [9, 6] : [5, 7]
    for y in searchYMin...searchYMax {
        for x in searchXMin...searchXMax {
            // Exclude pixels right on the ankles/shoes
            let dLeftShoe = hypot(Double(x) - setupLAx * 0.5, Double(y) - hGroundY)
            let dRightShoe = hypot(Double(x) - setupRAx * 0.5, Double(y) - hGroundY)
            if dLeftShoe < hScale * 0.12 || dRightShoe < hScale * 0.12 { continue }

            // In DTL, golf ball MUST lie along a realistic golf shaft setup plane (38°..65° from horizontal)
            if detectedView == "DTL" {
                let dxG = abs(Double(x) - hGripX)
                let dyG = Double(y) - hGripY
                if dyG <= hScale * 0.15 || dxG <= hScale * 0.14 { continue }
                let planeDeg = atan2(dyG, dxG) * 180.0 / .pi
                if planeDeg < 38.0 || planeDeg > 65.0 { continue }
            }

            // Center 3x3 average in preMedian vs postMedian
            var preCenter = 0.0
            var postCenter = 0.0
            for dy in -1...1 {
                for dx in -1...1 {
                    let idx = (y + dy) * gw + (x + dx)
                    preCenter += Double(preMedian[idx])
                    postCenter += Double(postMedian[idx])
                }
            }
            preCenter /= 9.0
            postCenter /= 9.0

            let disappearedDiff = preCenter - postCenter
            let minDisappear = detectedView == "FO" ? 18.0 : 12.0
            let minBright = detectedView == "FO" ? 120.0 : 95.0
            guard disappearedDiff > minDisappear && preCenter > minBright else { continue }

            // 2D compactness check: BOTH horizontal and vertical neighbors must be darker than the ball
            // (immediately rejects horizontal white range bay-divider beams, ropes, and vertical posts!).
            var bestLocalContrast = -1e9
            var bestRingChange = 1e9
            for r in ringRadii {
                if x - r < 0 || x + r >= gw || y - r < 0 || y + r >= gh { continue }
                let d = Int((Double(r) * 0.72).rounded())
                let pts = [(-r, 0), (r, 0), (0, -r), (0, r), (-d, -d), (d, -d), (-d, d), (d, d)]
                var rPre = 0.0
                var rPost = 0.0
                var darkerCount = 0
                for (ox, oy) in pts {
                    let pv = Double(preMedian[(y + oy) * gw + (x + ox)])
                    rPre += pv
                    rPost += Double(postMedian[(y + oy) * gw + (x + ox)])
                    if preCenter - pv > 8.0 { darkerCount += 1 }
                }
                let hPre = 0.5 * (Double(preMedian[y * gw + (x - r)]) + Double(preMedian[y * gw + (x + r)]))
                let vPre = 0.5 * (Double(preMedian[(y - r) * gw + x]) + Double(preMedian[(y + r) * gw + x]))
                let horizContrast = preCenter - hPre
                let vertContrast = preCenter - vPre
                // Must be compact in BOTH axes (not an elongated white bar)
                guard horizContrast > 8.0 && vertContrast > 8.0 && darkerCount >= 6 else { continue }
                let ringAvg = rPre / 8.0
                let ringPostAvg = rPost / 8.0
                let lc = preCenter - ringAvg
                if lc > bestLocalContrast {
                    bestLocalContrast = lc
                    bestRingChange = abs(ringAvg - ringPostAvg)
                }
            }
            guard bestLocalContrast > 10.0 else { continue }

            // Mild preference in FO for balls cleanly below footGroundY (foreground perspective)
            let foPosBonus = (detectedView == "FO" && Double(y) >= hGroundY) ? 8.0 : 0.0
            let score = disappearedDiff * 1.4 + bestLocalContrast * 1.25 - bestRingChange * 0.95 + foPosBonus
            if score > bestBallScore {
                bestBallScore = score
                bestBallHX = x
                bestBallHY = y
            }
        }
    }
}

let ballInfo: BallInfo
if bestBallScore > 24.0 {
    ballInfo = BallInfo(
        x: Double(bestBallHX) * 2.0 + 1.0,
        y: Double(bestBallHY) * 2.0 + 1.0,
        radiusPx: max(5.0, torsoLegH * 0.014),
        confidence: clamp(bestBallScore / 95.0, 0.35, 0.98)
    )
} else {
    // Fallback geometric estimate from setup posture
    let estX = detectedView == "DTL"
        ? setupGripX + (handedness == "RH" ? torsoLegH * 0.34 : -torsoLegH * 0.34)
        : setupGripX + (handedness == "RH" ? torsoLegH * 0.06 : -torsoLegH * 0.06)
    let estY = detectedView == "FO" ? footGroundY + torsoLegH * 0.20 : footGroundY + torsoLegH * 0.02
    ballInfo = BallInfo(x: estX, y: estY, radiusPx: max(5.0, torsoLegH * 0.014), confidence: 0.25)
}

// Reference shaft length at setup (from grip to ball) — FO driver perspective can exceed 0.78*torsoLegH
let maxShaftFrac = detectedView == "FO" ? 1.18 : 0.82
let setupShaftLenFull = clamp(hypot(ballInfo.x - setupGripX, ballInfo.y - setupGripY), torsoLegH * 0.38, torsoLegH * maxShaftFrac)
let setupShaftAngleDeg = atan2(ballInfo.y - setupGripY, ballInfo.x - setupGripX) * 180.0 / .pi

// 7. Per-Frame Radial Thin-Shaft Ridge + Motion Detector (360 degrees in 2-deg bins = 180 angles)
let numBins = 180
let binStepDeg = 2.0
var rayScoreGrid = [[Double]](repeating: [Double](repeating: 0.0, count: numBins), count: rawFrames.count)
var rayLengthGrid = [[Double]](repeating: [Double](repeating: setupShaftLenFull, count: numBins), count: rawFrames.count)
var frameMotionEnergies = [Double](repeating: 0.0, count: rawFrames.count)

let cosTable = (0..<numBins).map { cos(Double($0) * binStepDeg * .pi / 180.0 - .pi) }
let sinTable = (0..<numBins).map { sin(Double($0) * binStepDeg * .pi / 180.0 - .pi) }
let binAnglesDeg = (0..<numBins).map { Double($0) * binStepDeg - 180.0 }

let minRHalf = max(8.0, setupShaftLenFull * 0.5 * 0.20)
let maxRHalf = max(28.0, setupShaftLenFull * 0.5 * 1.18)

for fIdx in 0..<rawFrames.count {
    let gray = rawFrames[fIdx].grayHalf
    let j = smoothedJoints[fIdx]
    let g = grips[fIdx]
    let gx = g.x * 0.5
    let gy = g.y * 0.5

    // Compute overall motion energy inside golfer ROI
    let rx0 = clamp(Int(roiRect.minX * 0.5), 2, gw - 3)
    let rx1 = clamp(Int(roiRect.maxX * 0.5), 3, gw - 2)
    let ry0 = clamp(Int(roiRect.minY * 0.5), 2, gh - 3)
    let ry1 = clamp(Int(roiRect.maxY * 0.5), 3, gh - 2)
    var mSum = 0.0
    var mCount = 0
    if fIdx > 0 {
        let prevGray = rawFrames[fIdx - 1].grayHalf
        for y in stride(from: ry0, to: ry1, by: 2) {
            let row = y * gw
            for x in stride(from: rx0, to: rx1, by: 2) {
                mSum += abs(Double(gray[row + x]) - Double(prevGray[row + x]))
                mCount += 1
            }
        }
    }
    let motionE = mCount > 0 ? mSum / Double(mCount) : 0.0
    frameMotionEnergies[fIdx] = motionE

    // Forearm & upper-arm / torso segments in half-res coordinates so rays passing through the body are penalized
    var forearmAngles: [Double] = []
    if let le = j["leftElbow"] {
        forearmAngles.append(atan2(le.y - g.y, le.x - g.x) * 180.0 / .pi)
    }
    if let re = j["rightElbow"] {
        forearmAngles.append(atan2(re.y - g.y, re.x - g.x) * 180.0 / .pi)
    }

    var bodySegmentsHalf: [(Double, Double, Double, Double, Double)] = [] // (x1, y1, x2, y2, radiusHalf)
    if let ls = j["leftShoulder"], let rs = j["rightShoulder"], let lh = j["leftHip"], let rh = j["rightHip"] {
        let smx = 0.25 * (ls.x + rs.x), smy = 0.25 * (ls.y + rs.y)
        let hmx = 0.25 * (lh.x + rh.x), hmy = 0.25 * (lh.y + rh.y)
        bodySegmentsHalf.append((smx, smy, hmx, hmy, max(12.0, hScale * 0.18)))
    }
    if let ls = j["leftShoulder"], let le = j["leftElbow"] {
        bodySegmentsHalf.append((ls.x * 0.5, ls.y * 0.5, le.x * 0.5, le.y * 0.5, max(7.0, hScale * 0.08)))
    }
    if let rs = j["rightShoulder"], let re = j["rightElbow"] {
        bodySegmentsHalf.append((rs.x * 0.5, rs.y * 0.5, re.x * 0.5, re.y * 0.5, max(7.0, hScale * 0.08)))
    }
    if let nose = j["nose"], let neck = j["neck"] {
        bodySegmentsHalf.append((nose.x * 0.5, nose.y * 0.5, neck.x * 0.5, neck.y * 0.5, max(9.0, hScale * 0.10)))
    }

    func distToSeg(_ px: Double, _ py: Double, _ x1: Double, _ y1: Double, _ x2: Double, _ y2: Double) -> Double {
        let vx = x2 - x1, vy = y2 - y1
        let l2 = vx * vx + vy * vy
        if l2 < 1e-4 { return hypot(px - x1, py - y1) }
        let t = clamp(((px - x1) * vx + (py - y1) * vy) / l2, 0.0, 1.0)
        return hypot(px - (x1 + t * vx), py - (y1 + t * vy))
    }

    let isMovingPhase = motionE > 1.8

    for b in 0..<numBins {
        let ang = binAnglesDeg[b]
        var armPenalty = 1.0
        for fa in forearmAngles {
            let d = abs(angleDiffDeg(ang, fa))
            if d < 24.0 {
                armPenalty = min(armPenalty, 0.06 + 0.94 * (d / 24.0))
            }
        }

        let ca = cosTable[b]
        let sa = sinTable[b]
        // Perpendicular normal for thin shaft ridge filter
        let nx = -sa
        let ny = ca

        var cumulativeRidge = 0.0
        var activeSamples = 0
        var bodyHits = 0
        var totalSamples = 0
        var bestTipR = setupShaftLenFull * 0.5 * 0.88
        var bestPrefixScore = 0.0

        var r = minRHalf
        while r <= maxRHalf {
            let fpx = gx + ca * r
            let fpy = gy + sa * r
            let px = Int(fpx.rounded())
            let py = Int(fpy.rounded())
            if px < 4 || px >= gw - 4 || py < 4 || py >= gh - 4 {
                break
            }

            var insideBody = false
            for (sx1, sy1, sx2, sy2, rad) in bodySegmentsHalf {
                if distToSeg(fpx, fpy, sx1, sy1, sx2, sy2) < rad {
                    insideBody = true
                    break
                }
            }
            if insideBody { bodyHits += 1 }

            let cVal = Double(gray[py * gw + px])
            let bgVal = Double(bgMedian[py * gw + px])

            // Symmetrical 1D top-hat at offsets d=2 and d=3.5 in half-res (4px and 7px in full-res)
            let p1x = Int((Double(px) + nx * 2.2).rounded())
            let p1y = Int((Double(py) + ny * 2.2).rounded())
            let m1x = Int((Double(px) - nx * 2.2).rounded())
            let m1y = Int((Double(py) - ny * 2.2).rounded())

            let p2x = Int((Double(px) + nx * 3.6).rounded())
            let p2y = Int((Double(py) + ny * 3.6).rounded())
            let m2x = Int((Double(px) - nx * 3.6).rounded())
            let m2y = Int((Double(py) - ny * 3.6).rounded())

            let s1 = 0.5 * (Double(gray[p1y * gw + p1x]) + Double(gray[m1y * gw + m1x]))
            let s2 = 0.5 * (Double(gray[p2y * gw + p2x]) + Double(gray[m2y * gw + m2x]))
            let ridge = max(abs(cVal - s1), abs(cVal - s2))
            // Penalize step edges (like horizon, body silhouette, or cloud boundary)
            let asymmetry = abs(Double(gray[p2y * gw + p2x]) - Double(gray[m2y * gw + m2x]))
            let pureThinLine = insideBody ? 0.0 : max(0.0, ridge - 0.48 * asymmetry)

            let bgDiff = abs(cVal - bgVal)
            let motionWeight = isMovingPhase ? (0.25 + 0.75 * clamp(bgDiff / 15.0, 0.0, 1.0)) : 0.75
            let sampleScore = pureThinLine * motionWeight

            cumulativeRidge += sampleScore
            totalSamples += 1
            if pureThinLine > 5.0 { activeSamples += 1 }

            if r >= setupShaftLenFull * 0.5 * 0.52 && totalSamples >= 4 {
                let tipBgDiff = insideBody ? 0.0 : bgDiff
                let coherence = Double(activeSamples) / Double(totalSamples)
                let bodyFrac = Double(bodyHits) / Double(totalSamples)
                let bodyMult = max(0.12, 1.0 - 1.35 * bodyFrac)
                let candidate = ((cumulativeRidge / Double(totalSamples)) * (0.45 + 0.55 * coherence) + 0.12 * tipBgDiff) * bodyMult
                if candidate > bestPrefixScore {
                    bestPrefixScore = candidate
                    bestTipR = r
                }
            }

            r += 2.0
        }

        var finalScore = bestPrefixScore * armPenalty

        // During early static setup frames when club is still on ground, gently guide toward grip->ball ray
        if fIdx < setupEnd && motionE < 2.2 && ballInfo.confidence > 0.3 {
            let dSetup = abs(angleDiffDeg(ang, setupShaftAngleDeg))
            if dSetup < 16.0 {
                finalScore += (16.0 - dSetup) * 0.65
                bestTipR = hypot(ballInfo.x - g.x, ballInfo.y - g.y) * 0.5
            }
        }

        rayScoreGrid[fIdx][b] = finalScore
        rayLengthGrid[fIdx][b] = bestTipR * 2.0
    }
}

// 8. Viterbi Dynamic Programming to recover globally coherent shaft trajectory across the swing
let nFrames = rawFrames.count
var dp = [[Double]](repeating: [Double](repeating: -1e12, count: numBins), count: nFrames)
var backptr = [[Int]](repeating: [Int](repeating: 0, count: numBins), count: nFrames)

for b in 0..<numBins {
    let d0 = abs(angleDiffDeg(binAnglesDeg[b], setupShaftAngleDeg))
    let prior0 = ballInfo.confidence > 0.3 ? -0.18 * d0 : 0.0
    dp[0][b] = rayScoreGrid[0][b] + prior0
}

// Target horizontal direction in FO (+1 for RH golfer swinging left->right, -1 for LH)
let foTargetDir: Double = (setupLAx >= setupRAx) ? 1.0 : -1.0

for t in 1..<nFrames {
    // Anchor downswing fast-sweep and impact prior on VISUAL/kinematic impact (immune to audio latency!)
    let inDownswing = (t >= kinTopIdx + 1 && t <= kinImpactIdx + 3)
    let maxStepDeg = inDownswing
        ? (actualFPS >= 90.0 ? 52.0 : 126.0)
        : (actualFPS >= 90.0 ? 34.0 : 72.0)
    let stepPenalty = inDownswing ? 0.030 : 0.090
    let quadPenalty = inDownswing ? 0.00035 : 0.0012

    for b in 0..<numBins {
        let angB = binAnglesDeg[b]
        var bestPrevVal = -1e12
        var bestPrevIdx = b

        for pb in 0..<numBins {
            let signedDiff = angleDiffDeg(angB, binAnglesDeg[pb])
            let diff = abs(signedDiff)
            if diff > maxStepDeg { continue }
            var trans = -stepPenalty * diff - quadPenalty * diff * diff
            // In Face-On downswing, RH club unwinds counter-clockwise (signedDiff < 0, foTargetDir=+1),
            // LH club unwinds clockwise (signedDiff > 0, foTargetDir=-1). Strongly penalize wrong-way
            // shortcuts through the golfer's torso/groin!
            if detectedView == "FO" && inDownswing {
                let wrongWay = signedDiff * foTargetDir
                if wrongWay > 14.0 {
                    trans -= (wrongWay - 14.0) * 0.65
                }
            }
            let cand = dp[t - 1][pb] + trans
            if cand > bestPrevVal {
                bestPrevVal = cand
                bestPrevIdx = pb
            }
        }

        var obsBonus = rayScoreGrid[t][b]
        // At visual impact frame (when grip is near setup height), club shaft points from grip toward the golf ball!
        if t == kinImpactIdx && ballInfo.confidence >= 0.35 {
            let g = grips[t]
            let impAng = atan2(ballInfo.y - g.y, ballInfo.x - g.x) * 180.0 / .pi
            let dImp = abs(angleDiffDeg(angB, impAng))
            if dImp < 26.0 {
                obsBonus += (26.0 - dImp) * 0.90
            }
        }
        // In FO downswing before impact (P5..P6), club shaft must point AWAY from target (upper-left / left for RH),
        // not forward through the torso/legs.
        if detectedView == "FO" && t >= kinTopIdx + 2 && t <= kinImpactIdx - 1 {
            // Away from target is cos(ang)*foTargetDir < 0 (left half-plane for RH); downward-forward is bad
            let rad = angB * .pi / 180.0
            let pointingForwardDown = (cos(rad) * foTargetDir > 0.15) && (sin(rad) > 0.15)
            if pointingForwardDown {
                obsBonus -= 14.0
            }
        }

        dp[t][b] = bestPrevVal + obsBonus
        backptr[t][b] = bestPrevIdx
    }
}

var chosenBins = [Int](repeating: 0, count: nFrames)
var bestFinal = -1e12
for b in 0..<numBins {
    if dp[nFrames - 1][b] > bestFinal {
        bestFinal = dp[nFrames - 1][b]
        chosenBins[nFrames - 1] = b
    }
}
for t in stride(from: nFrames - 2, through: 0, by: -1) {
    chosenBins[t] = backptr[t + 1][chosenBins[t + 1]]
}

// Assemble per-frame observations with circular-smoothed shaft angles
var frameObservations: [FrameObservation] = []
frameObservations.reserveCapacity(nFrames)

for t in 0..<nFrames {
    // Sub-bin quadratic / weighted circular refinement over +/-1 neighbors
    let b = chosenBins[t]
    let bm = (b - 1 + numBins) % numBins
    let bp = (b + 1) % numBins
    let w0 = max(0.1, rayScoreGrid[t][bm])
    let w1 = max(0.2, rayScoreGrid[t][b] * 1.5)
    let w2 = max(0.1, rayScoreGrid[t][bp])
    let a0 = binAnglesDeg[bm] * .pi / 180.0
    let a1 = binAnglesDeg[b] * .pi / 180.0
    let a2 = binAnglesDeg[bp] * .pi / 180.0

    var sinSum = w0 * sin(a0) + w1 * sin(a1) + w2 * sin(a2)
    var cosSum = w0 * cos(a0) + w1 * cos(a1) + w2 * cos(a2)
    if t > 0 && t < nFrames - 1 {
        let ap = binAnglesDeg[chosenBins[t - 1]] * .pi / 180.0
        let an = binAnglesDeg[chosenBins[t + 1]] * .pi / 180.0
        sinSum += 0.25 * w1 * (sin(ap) + sin(an))
        cosSum += 0.25 * w1 * (cos(ap) + cos(an))
    }

    let refinedRad = atan2(sinSum, cosSum)
    let refinedDeg = refinedRad * 180.0 / .pi

    var shaftLen = rayLengthGrid[t][b]
    if t == kinImpactIdx && ballInfo.confidence >= 0.35 {
        shaftLen = hypot(ballInfo.x - grips[t].x, ballInfo.y - grips[t].y)
    } else if t > 0 && t < nFrames - 1 {
        shaftLen = 0.25 * rayLengthGrid[t - 1][chosenBins[t - 1]] + 0.5 * shaftLen + 0.25 * rayLengthGrid[t + 1][chosenBins[t + 1]]
    }

    let g = grips[t]
    let tipX = g.x + cos(refinedRad) * shaftLen
    let tipY = g.y + sin(refinedRad) * shaftLen
    let conf = clamp(rayScoreGrid[t][b] / 18.0, 0.20, 0.98)

    frameObservations.append(FrameObservation(
        index: t,
        timestamp: rawFrames[t].timestamp,
        joints: smoothedJoints[t],
        grip: g,
        shaft: ShaftObservation(
            angleDeg: refinedDeg,
            tipX: tipX,
            tipY: tipY,
            lengthPx: shaftLen,
            confidence: conf
        ),
        motionEnergy: frameMotionEnergies[t]
    ))
}

let output = VisionAnalysisOutput(
    videoPath: videoPath,
    width: fullW,
    height: fullH,
    fps: actualFPS,
    duration: durationSec,
    frameCount: nFrames,
    cameraView: detectedView,
    cameraConfidence: cameraConf,
    handedness: handedness,
    golferROI: [Double(roiRect.origin.x), Double(roiRect.origin.y), Double(roiRect.width), Double(roiRect.height)],
    ball: ballInfo,
    audioImpact: audioImpact,
    frames: frameObservations
)

let encoder = JSONEncoder()
if let data = try? encoder.encode(output) {
    try data.write(to: URL(fileURLWithPath: outputJsonPath))
    print("OK frames=\(nFrames) view=\(detectedView) ball=(\(Int(ballInfo.x)),\(Int(ballInfo.y)),conf=\(String(format: "%.2f", ballInfo.confidence))) impactFrame=\(audioImpact.frameIndex) peakRatio=\(String(format: "%.1f", audioImpact.peakRatio))")
} else {
    fputs("Error: Failed to encode JSON output\n", stderr)
    exit(5)
}
