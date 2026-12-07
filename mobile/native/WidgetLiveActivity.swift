// Native Mephisto layout for Expo Widgets' existing ActivityKit state contract.
// Reading ContentState directly avoids an App Group requirement on Personal Teams.
import SwiftUI
import WidgetKit
import ActivityKit

struct LiveActivityAttributes: ActivityAttributes {
  var url: String?
  public struct ContentState: Codable, Hashable {
    var name: String
    var props: String
  }
  init(url: String? = nil) { self.url = url }
}

private struct ChessActivityState {
  let data: [String: Any]
  init(_ json: String) {
    data = (try? JSONSerialization.jsonObject(with: Data(json.utf8))) as? [String: Any] ?? [:]
  }
  func text(_ key: String, _ fallback: String = "") -> String { data[key] as? String ?? fallback }
  var black: Bool { text("playerColor") == "black" }
  var showBoard: Bool { data["showBoard"] as? Bool ?? false }
  var icon: String {
    text("phase") == "error" ? "exclamationmark.triangle.fill" :
      text("turn") == "player" ? "scope" : "hourglass"
  }
  var theme: String {
    let value = text("pieceTheme", "wikipedia")
    return value.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" } ? value : "wikipedia"
  }
  var cells: [String] {
    var result: [String] = []
    for token in text("fen").split(separator: " ").first ?? "" {
      if let count = token.wholeNumberValue, (1...8).contains(count) {
        result.append(contentsOf: Array(repeating: "", count: count))
      } else if "prnbqkPRNBQK".contains(token) { result.append(String(token)) }
    }
    guard result.count == 64 else { return Array(repeating: "", count: 64) }
    return black ? Array(result.reversed()) : result
  }
}

private struct ChessActivityArrow: View {
  let move: String
  let black: Bool
  let size: CGFloat
  let response: Bool
  private func center(_ file: Character, _ rank: Character) -> CGPoint {
    let column = Int(file.asciiValue ?? 97) - 97
    let row = Int(String(rank))! - 1
    return CGPoint(x: CGFloat(black ? 7 - column : column) * size + size / 2,
                   y: CGFloat(black ? row : 7 - row) * size + size / 2)
  }
  var body: some View {
    let chars = Array(move)
    if (chars.count == 4 || chars.count == 5),
       "abcdefgh".contains(chars[0]), "12345678".contains(chars[1]),
       "abcdefgh".contains(chars[2]), "12345678".contains(chars[3]),
       (chars[0] != chars[2] || chars[1] != chars[3]) {
      let start = center(chars[0], chars[1])
      let end = center(chars[2], chars[3])
      let angle = atan2(end.y - start.y, end.x - start.x)
      let dx = cos(angle), dy = sin(angle)
      let from = CGPoint(x: start.x + dx * size * 0.1, y: start.y + dy * size * 0.1)
      let to = CGPoint(x: end.x - dx * size * 0.4, y: end.y - dy * size * 0.4)
      let stroke = size * (response ? 0.225 : 0.25)
      ZStack(alignment: .topLeading) {
        Rectangle()
          .fill(response ? Color(red: 191/255, green: 0, blue: 0) : Color(red: 0, green: 77/255, blue: 184/255))
          .frame(width: hypot(to.x - from.x, to.y - from.y), height: stroke)
          .rotationEffect(.radians(Double(angle)))
          .position(x: (from.x + to.x) / 2, y: (from.y + to.y) / 2)
        Image(response ? "chess_arrow_response" : "chess_arrow_best")
          .resizable().frame(width: stroke * 2, height: stroke * 2.5)
          .rotationEffect(.radians(Double(angle)))
          .position(x: to.x + dx * stroke, y: to.y + dy * stroke)
      }.frame(width: size * 8, height: size * 8).opacity(0.4)
    }
  }
}

private struct ChessActivityBoard: View {
  let state: ChessActivityState
  let size: CGFloat
  var body: some View {
    let cells = state.cells
    ZStack {
      VStack(spacing: 0) {
        ForEach(0..<8, id: \.self) { row in
          HStack(spacing: 0) {
            ForEach(0..<8, id: \.self) { column in
              let piece = cells[row * 8 + column]
              ZStack {
                ((row + column) % 2 == 0 ? Color(red: 231/255, green: 212/255, blue: 181/255) :
                  Color(red: 168/255, green: 121/255, blue: 88/255))
                if !piece.isEmpty {
                  let color = piece == piece.uppercased() ? "w" : "b"
                  Image("chess_\(state.theme)_\(color)\(piece.lowercased())")
                    .resizable().scaledToFit().frame(width: size - 1, height: size - 1)
                }
              }.frame(width: size, height: size)
            }
          }
        }
      }
      ChessActivityArrow(move: state.text("responseMove"), black: state.black, size: size, response: true)
      ChessActivityArrow(move: state.text("bestMove"), black: state.black, size: size, response: false)
    }.frame(width: size * 8, height: size * 8).clipShape(RoundedRectangle(cornerRadius: 4))
  }
}

private struct ChessActivityDetails: View {
  let state: ChessActivityState
  var body: some View {
    VStack(alignment: .leading, spacing: 4) {
      Text(state.text("bestMoveLabel")).font(.system(size: 10)).foregroundStyle(.gray).lineLimit(1)
      Text(state.text("bestMove", "…")).font(.system(size: 19, weight: .bold)).foregroundStyle(.white)
      if !state.text("responseMove").isEmpty {
        Text(state.text("responseLabel")).font(.system(size: 9)).foregroundStyle(.gray).lineLimit(1)
        Text(state.text("responseMove")).font(.system(size: 13, weight: .semibold))
          .foregroundStyle(Color(red: 252/255, green: 165/255, blue: 165/255))
      }
    }
  }
}

@available(iOS 16.1, *)
public struct WidgetLiveActivity: Widget {
  public init() {}
  public var body: some WidgetConfiguration {
    ActivityConfiguration(for: LiveActivityAttributes.self) { context in
      let state = ChessActivityState(context.state.props)
      VStack(alignment: .leading, spacing: 12) {
        HStack {
          Image(systemName: state.icon).foregroundStyle(.cyan)
          Text(state.text("status")).font(.system(size: 13, weight: .semibold)).foregroundStyle(.white)
          Spacer()
          Text("Game \(state.text("gameId"))").font(.system(size: 11)).foregroundStyle(.gray)
        }
        if state.showBoard {
          HStack(spacing: 14) {
            ChessActivityBoard(state: state, size: 15)
            ChessActivityDetails(state: state)
            Spacer()
          }
        } else {
          Text(state.text("status")).font(.system(size: 14)).foregroundStyle(.gray)
        }
      }.padding(16).activityBackgroundTint(Color(red: 8/255, green: 17/255, blue: 31/255))
        .widgetURL(context.attributes.url.flatMap(URL.init(string:)))
    } dynamicIsland: { context in
      let state = ChessActivityState(context.state.props)
      return DynamicIsland {
        DynamicIslandExpandedRegion(.leading) {
          Label(state.text("status"), systemImage: state.icon)
            .font(.system(size: 12, weight: .semibold)).foregroundStyle(.cyan)
        }
        DynamicIslandExpandedRegion(.trailing) {
          Text(state.text("bestMove", "…")).font(.system(size: 17, weight: .bold)).foregroundStyle(.white)
        }
        DynamicIslandExpandedRegion(.bottom) {
          if state.showBoard {
            HStack(spacing: 12) {
              ChessActivityBoard(state: state, size: 11)
              ChessActivityDetails(state: state)
              Spacer()
            }.padding(.horizontal, 8).padding(.top, 4)
          } else {
            Text(state.text("status")).font(.system(size: 13)).foregroundStyle(.gray).padding(10)
          }
        }
      } compactLeading: {
        Image(systemName: state.icon).foregroundStyle(.cyan)
      } compactTrailing: {
        Text(state.text("bestMove", "…")).font(.system(size: 13, weight: .bold)).foregroundStyle(.white)
      } minimal: {
        Image(systemName: state.icon).foregroundStyle(.cyan)
      }.widgetURL(context.attributes.url.flatMap(URL.init(string:)))
    }
  }
}
