import { normalizeDocument } from './document.js';

const KEY = 'paperform.document.v2';
const LOGO_KEY = 'paperform.logo.v2';

export function loadSaved() {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? { doc: normalizeDocument(JSON.parse(raw)), logo: localStorage.getItem(LOGO_KEY) || '' } : null;
  } catch {
    return null;
  }
}

export function save(doc, logoDataUrl) {
  try {
    localStorage.setItem(KEY, JSON.stringify(doc));
    if (logoDataUrl) localStorage.setItem(LOGO_KEY, logoDataUrl);
    else localStorage.removeItem(LOGO_KEY);
    return true;
  } catch {
    return false; // quota exceeded or storage blocked; the editor keeps working
  }
}

export function downloadJson(doc, logoDataUrl, filename) {
  const blob = new Blob([JSON.stringify({ app: 'paperform-document-studio', ...doc, logo: logoDataUrl || undefined }, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export async function readJsonFile(file) {
  if (file.size > 8 * 1024 * 1024) throw new Error('Project files must be 8 MB or smaller.');
  const data = JSON.parse(await file.text());
  const logo = typeof data.logo === 'string' && /^data:image\/(png|jpeg);base64,/.test(data.logo) ? data.logo : '';
  delete data.logo; delete data.app;
  return { doc: normalizeDocument(data), logo };
}

export function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('Could not read the file.'));
    reader.readAsDataURL(file);
  });
}

export async function dataUrlToBlob(dataUrl) {
  return (await fetch(dataUrl)).blob();
}
