'use client';
// Dashboard language: English or Roman Urdu. The choice is kept in the
// browser (localStorage 'wb-lang'). Problem titles and fixes come from the
// crawl checks and stay in English; menus, buttons and the new views are
// translated.
import { useEffect, useState } from 'react';

const UR = {
  'All sites': 'Sab sites',
  'New audit': 'Naya audit',
  'Compare': 'Muqabla',
  'Settings': 'Settings',
  'Users': 'Users',
  'SEO Spider': 'SEO Spider',
  'PDF Studio': 'PDF Studio',
  'Log out': 'Log out',
  'Menu': 'Menu',
  'This week': 'Is hafte',
  'Progress': 'Taraqqi',
  'AI fixes': 'AI fixes',
  'AI visibility': 'AI mein nazar',
  'Automation': 'Automation',
  'Overview': 'Khulasa',
  'Ask AI': 'AI se poochein',
  'AI review': 'AI review',
  'Root causes': 'Asal wajah',
  'Problems': 'Masle',
  'Done': 'Ho gaya',
  'Undo': 'Wapas',
  'Fix first': 'Pehle ye theek karein',
  'Why': 'Kyun',
  'How to fix': 'Kaise theek karein',
  'Marked done': 'Done mark kiye',
  'Waiting for the next crawl': 'Agle crawl ka intezar',
  'Verified fixed': 'Theek ho gaya (tasdeeq)',
  'Still found': 'Abhi bhi mojood',
  'Health': 'Health',
  'Pages': 'Pages',
  'Errors': 'Errors',
  'Save': 'Save karein',
  'Saved': 'Save ho gaya',
  'Test connection': 'Connection test karein',
  'Start crawl': 'Crawl shuru karein',
  'Only posts and pages from the sitemap': 'Sirf sitemap ke posts aur pages',
  'Skips tags, categories, authors, date archives and everything else, and does not follow links. Untick for a full crawl.': 'Tags, categories, authors, date archives aur baaqi sab chhod deta hai, aur links follow nahi karta. Poora crawl chahiye to tick hata dein.',
  'Advanced': 'Advanced',
  'Quick': 'Jaldi',
  'Normal': 'Normal',
  'Full': 'Poora',
  'Log in': 'Log in',
  'Email': 'Email',
  'Password': 'Password',
  'Language': 'Zabaan',
  'Generate drafts': 'Drafts banayein',
  'Approve': 'Manzoor',
  'Reject': 'Radd',
  'Push approved to WordPress': 'Manzoor shuda WordPress par bhejein',
  'Run check': 'Check chalayein',
  'Mentioned': 'Zikr hua',
  'Not mentioned': 'Zikr nahi',
};

export function getLang() {
  try { return localStorage.getItem('wb-lang') || 'en'; } catch { return 'en'; }
}

export function setLang(lang) {
  try { localStorage.setItem('wb-lang', lang); } catch {}
  window.dispatchEvent(new Event('wb-lang'));
}

export function translate(lang, text) {
  return lang === 'ur' ? (UR[text] || text) : text;
}

// Starts in English on the server render and switches after mount, so
// hydration never differs.
export function useLang() {
  const [lang, set] = useState('en');
  useEffect(() => {
    const sync = () => set(getLang());
    sync();
    window.addEventListener('wb-lang', sync);
    return () => window.removeEventListener('wb-lang', sync);
  }, []);
  return [lang, (text) => translate(lang, text)];
}

export function LangToggle() {
  const [lang] = useLang();
  return (
    <button className="btn" title="English / Roman Urdu" aria-label="Switch language"
      onClick={() => setLang(lang === 'ur' ? 'en' : 'ur')}>{lang === 'ur' ? 'English' : 'Urdu'}</button>
  );
}
