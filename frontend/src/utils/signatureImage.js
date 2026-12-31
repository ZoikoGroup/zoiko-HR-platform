// A picture of a signature, made ready to upload: any format the browser can open becomes a PNG or JPG of a sensible size, so
// a large phone photo uploads quickly. The server cuts it out of its paper.
const MAX_PX = 1800;
const SEND_AS_IS = ["image/png", "image/jpeg", "image/webp"];
export const SIGNATURE_MAX_MB = 25;

export async function signatureFile(file) {
  if (!file) return null;
  if (file.size > SIGNATURE_MAX_MB * 1024 * 1024) throw new Error(`The picture must be ${SIGNATURE_MAX_MB} MB or smaller.`);
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    await new Promise((resolve, reject) => { img.onload = resolve; img.onerror = reject; img.src = url; });
    const w = img.naturalWidth || 600;
    const h = img.naturalHeight || 200;
    const scale = Math.min(1, MAX_PX / Math.max(w, h));
    if (scale === 1 && file.size < 900 * 1024 && SEND_AS_IS.includes(file.type)) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(w * scale));
    canvas.height = Math.max(1, Math.round(h * scale));
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob = (type, quality) => new Promise((resolve) => canvas.toBlob(resolve, type, quality));
    const photo = file.type === "image/jpeg";
    const out = await blob(photo ? "image/jpeg" : "image/png", 0.9);
    if (!out) throw new Error("unreadable");
    return out;
  } catch {
    throw new Error("This picture could not be opened. Use a PNG or JPG picture of the signature.");
  } finally {
    URL.revokeObjectURL(url);
  }
}
