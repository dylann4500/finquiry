// PDFKit fallback for paper-check when poppler (pdftotext, pdftoppm) is not installed.
//
//   swift pdfkit_helper.swift pages PDF
//   swift pdfkit_helper.swift text PDF OUT.txt
//   swift pdfkit_helper.swift render PDF OUTDIR FIRST LAST [SCALE]
//
// `text` writes every page's text, pages separated by form feeds (like pdftotext).
// `render` writes OUTDIR/p-NN.png for pages FIRST..LAST (1-based, clipped to the page count).
import AppKit
import Foundation
import PDFKit

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write((msg + "\n").data(using: .utf8)!)
    exit(1)
}

let args = CommandLine.arguments
guard args.count >= 3 else { fail("usage: pdfkit_helper.swift pages|text|render PDF ...") }
guard let doc = PDFDocument(url: URL(fileURLWithPath: args[2])) else { fail("cannot open \(args[2])") }

switch args[1] {
case "pages":
    print(doc.pageCount)
case "text":
    guard args.count >= 4 else { fail("usage: text PDF OUT.txt") }
    var out = ""
    for i in 0..<doc.pageCount {
        out += (doc.page(at: i)?.string ?? "") + "\u{0C}"
    }
    do { try out.write(toFile: args[3], atomically: true, encoding: .utf8) } catch { fail("write failed: \(error)") }
case "render":
    guard args.count >= 6, let first = Int(args[4]), let lastArg = Int(args[5]) else {
        fail("usage: render PDF OUTDIR FIRST LAST [SCALE]")
    }
    let scale = CGFloat(args.count >= 7 ? (Double(args[6]) ?? 1.6) : 1.6)
    let last = min(lastArg, doc.pageCount)
    if first < 1 || first > last { fail("page range \(first)-\(lastArg) outside 1-\(doc.pageCount)") }
    let width = String(doc.pageCount).count
    for i in first...last {
        guard let page = doc.page(at: i - 1) else { continue }
        let r = page.bounds(for: .mediaBox)
        let img = NSImage(size: NSSize(width: r.width * scale, height: r.height * scale))
        img.lockFocus()
        NSColor.white.set()
        NSRect(x: 0, y: 0, width: r.width * scale, height: r.height * scale).fill()
        let ctx = NSGraphicsContext.current!.cgContext
        ctx.scaleBy(x: scale, y: scale)
        page.draw(with: .mediaBox, to: ctx)
        img.unlockFocus()
        guard let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { fail("render failed on page \(i)") }
        let name = String(format: "%@/p-%0\(width)d.png", args[3], i)
        do { try png.write(to: URL(fileURLWithPath: name)) } catch { fail("write failed: \(error)") }
        print(name)
    }
default:
    fail("unknown mode \(args[1])")
}
