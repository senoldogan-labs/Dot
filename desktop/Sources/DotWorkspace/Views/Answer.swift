import DotEngine
import SwiftUI

struct Answer: View {
    let text: String
    @State private var parsed: GrowingMarkdown?

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            if let parsed {
                ForEach(Array(parsed.blocks.enumerated()), id: \.offset) { _, block in
                    BlockView(block: block).equatable()
                }
            } else {
                Text(text)
            }
        }
        .textSelection(.enabled)
        .onChange(of: text, initial: true) { _, value in parsed = readGrowing(parsed, value) }
        .environment(\.openURL, OpenURLAction { url in
            guard let scheme = url.scheme?.lowercased(), ["https", "http", "mailto"].contains(scheme) else { return .discarded }
            return .systemAction
        })
    }
}

private struct BlockView: View, Equatable {
    let block: MarkdownBlock

    var body: some View {
        switch block {
        case .paragraph(let value): inline(value).lineSpacing(3)
        case .heading(let level, let text):
            inline(text).font(.system(size: level < 3 ? 20 : 16, weight: .semibold)).padding(.top, 6)
        case .listItem(let depth, let number, let text):
            HStack(alignment: .firstTextBaseline, spacing: 9) {
                Text(number.map { "\($0)." } ?? "•").foregroundStyle(.secondary)
                inline(text)
            }.padding(.leading, CGFloat(depth) * 13)
        case .quote(let text):
            HStack {
                Rectangle().fill(.tertiary).frame(width: 3)
                inline(text).foregroundStyle(.secondary)
            }.fixedSize(horizontal: false, vertical: true)
        case .rule: Divider()
        case .code(let language, let text):
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text(language).foregroundStyle(.secondary)
                    Spacer()
                    Button("Copy code", systemImage: "doc.on.doc") { copyText(text) }.buttonStyle(.borderless)
                }.font(.caption)
                ScrollView(.horizontal) { Text(text).font(.body.monospaced()).fixedSize() }
            }.padding(12).background(.quaternary.opacity(0.6), in: .rect(cornerRadius: 9))
        case .table(let header, let rows):
            ScrollView(.horizontal) {
                Grid(alignment: .leading, horizontalSpacing: 20, verticalSpacing: 8) {
                    GridRow { cells(header) }.fontWeight(.semibold)
                    Divider()
                    ForEach(Array(rows.enumerated()), id: \.offset) { _, row in GridRow { cells(row) } }
                }.padding(10)
            }.background(.quaternary.opacity(0.5), in: .rect(cornerRadius: 9))
        }
    }

    private func cells(_ values: [String]) -> some View {
        ForEach(Array(values.enumerated()), id: \.offset) { _, value in inline(value) }
    }

    private func inline(_ value: String) -> Text {
        do {
            return Text(try AttributedString(markdown: value, options: .init(
                interpretedSyntax: .inlineOnlyPreservingWhitespace)))
        } catch {
            return Text(verbatim: value)
        }
    }
}
