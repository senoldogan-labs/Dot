import CoreGraphics

/// What the side of a frame may miss. A screen draws on whole pixels, three to a point on the phones the tests run on: a
/// row of 30 pt that was scrolled comes out as 29.67, and one of 44 pt as 43.999….
let pixelSlack: CGFloat = 0.34
