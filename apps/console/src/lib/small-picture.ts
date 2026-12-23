/** The longest side a photo is shown at is 64 pixels, twice that on a sharp screen. */
const SIDE = 160

/** The middle of a picture as a small square, as a data: address. Throws when the file isn't a picture. */
export async function smallPicture(file: File): Promise<string> {
  const picture = await createImageBitmap(file)
  const canvas = document.createElement("canvas")
  canvas.width = canvas.height = SIDE
  const context = canvas.getContext("2d")
  if (!context) throw new Error("This browser can't draw pictures.")
  // A JPEG has no see-through parts: they would turn black.
  context.fillStyle = "#fff"
  context.fillRect(0, 0, SIDE, SIDE)
  const side = Math.min(picture.width, picture.height)
  context.imageSmoothingQuality = "high"
  context.drawImage(picture, (picture.width - side) / 2, (picture.height - side) / 2, side, side, 0, 0, SIDE, SIDE)
  picture.close()
  return canvas.toDataURL("image/jpeg", 0.85)
}
