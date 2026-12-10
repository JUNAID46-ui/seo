// Company / brand research helpers — pure functions over the merged
// profile POST /api/business-lookup returns (see backend
// CompanyResearch.php). Used by the chat panel and unit-tested in Node.

/** One-line-per-field summary of a researched profile, for the chat reply. */
export function formatProfileSummary(profile) {
  if (!profile) return '';
  const lines = [];
  const name = profile.name || '';
  if (profile.description) lines.push(`${name}: ${String(profile.description).slice(0, 300)}`);
  if (profile.founded) lines.push(`Founded: ${profile.founded}`);
  if (profile.headquarters) lines.push(`Headquarters: ${profile.headquarters}`);
  if (profile.industry) lines.push(`Industry: ${profile.industry}`);
  if (profile.products_services) lines.push(`Products/services: ${String(profile.products_services).slice(0, 200)}`);
  if (profile.website) lines.push(`Website: ${profile.website}`);
  if (profile.address) lines.push(`Address: ${profile.address}`);
  if (profile.phone) lines.push(`Phone: ${profile.phone}`);
  if (profile.rating != null) lines.push(`Rating: ${profile.rating}${profile.user_rating_count ? ` (${profile.user_rating_count} reviews)` : ''}`);
  if (profile.social_links?.length) lines.push(`Social: ${profile.social_links.join(', ')}`);
  return lines.join('\n');
}

/** Profile facts → manifest evidence (each fact keeps its source). */
export function profileToEvidence(profile, facts = []) {
  const src = (s) => {
    if (s === 'places') return 'google_places'; // old payloads
    return ['user', 'google_places', 'google_knowledge_graph', 'example', 'wikipedia', 'official_website'].includes(s) ? s : 'user';
  };
  if (Array.isArray(facts) && facts.length) {
    return facts.map((f) => ({ field: f.field, value: String(f.value ?? ''), source: src(f.source) }));
  }
  const out = [];
  const push = (field, value, source) => {
    if (value === null || value === undefined || value === '') return;
    out.push({ field, value: Array.isArray(value) ? value.join(', ') : String(value), source });
  };
  push('company_name', profile.name, 'user');
  push('description', profile.description, 'wikipedia');
  push('founded', profile.founded, 'wikipedia');
  push('headquarters', profile.headquarters, 'wikipedia');
  push('industry', profile.industry, 'wikipedia');
  push('website', profile.website, 'places');
  push('address', profile.address, 'places');
  push('phone', profile.phone, 'places');
  return out;
}

/** Profile → company_details string for the document + an About section body. */
export function profileToCompanyDetails(profile) {
  if (!profile) return '';
  const parts = [];
  if (profile.address) parts.push(profile.address);
  if (profile.phone) parts.push(`Phone: ${profile.phone}`);
  if (profile.website) parts.push(`Website: ${profile.website}`);
  if (profile.headquarters) parts.push(`Headquarters: ${profile.headquarters}`);
  if (profile.founded) parts.push(`Founded: ${profile.founded}`);
  if (profile.industry) parts.push(`Industry: ${profile.industry}`);
  if (profile.rating != null) parts.push(`Rating: ${profile.rating}${profile.user_rating_count ? ` (${profile.user_rating_count} reviews)` : ''}`);
  return parts.join('\n');
}

export function profileToAboutSection(profile) {
  if (!profile?.description) return null;
  return { heading: `About ${profile.name || 'the Company'}`, body: String(profile.description).slice(0, 1500) };
}

/** Conflicts (two sources disagree) → chat-readable lines. */
export function conflictsSummary(conflicts = []) {
  return (conflicts || []).map((c) => {
    const vals = (c.values || []).map((v) => `${v.value} (${v.source})`).join(' vs ');
    return `⚠ ${c.field}: ${vals} — please confirm which is right.`;
  });
}

/** Human label for a research source. */
export function researchSourceLabel(source) {
  return {
    wikipedia: 'Wikipedia', knowledge_graph: 'Google Knowledge Graph',
    google_places: 'Google Places', places: 'Google Places',
    official_website: 'official website', user: 'you',
  }[source] || source;
}
