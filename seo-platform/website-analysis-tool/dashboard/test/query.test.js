// Smoke tests for the URL-grid filter language (components/query.js).
// Pure helper, no DOM / network / live API calls: synthetic rows only.
// Run with: npm test   (Node built-in test runner, no new dependency)
import test from 'node:test';
import assert from 'node:assert/strict';
import { compile, FIELDS } from '../components/query.js';

const row = (over = {}) => ({
  url: '/about/',
  title: 'About us',
  status: 200,
  depth: 1,
  inlinks: 5,
  outlinks: 3,
  word_count: 250,
  response_ms: 120,
  bytes: 12000,
  title_len: 8,
  meta_len: 120,
  h1_count: 1,
  js_words: 0,
  indexable: true,
  canonical: 'self',
  meta_robots: 'index, follow',
  template: '/about/',
  source: 'crawl',
  schema: '',
  index_reason: '',
  ...over,
});

test('empty query matches every row', () => {
  assert.equal(compile('').test(row()), true);
  assert.equal(compile('   ').test(row()), true);
});

test('status: exact, class and error forms', () => {
  assert.equal(compile('status:200').test(row({ status: 200 })), true);
  assert.equal(compile('status:200').test(row({ status: 404 })), false);
  assert.equal(compile('status:4xx').test(row({ status: 404 })), true);
  assert.equal(compile('status:4xx').test(row({ status: 500 })), false);
  assert.equal(compile('status:4xx').test(row({ status: 200 })), false);
  assert.equal(compile('status:>=400').test(row({ status: 404 })), true);
  assert.equal(compile('status:>=400').test(row({ status: 200 })), false);
  assert.equal(compile('status:error').test(row({ status: 0 })), true);
  assert.equal(compile('status:error').test(row({ status: null })), true);
  assert.equal(compile('status:error').test(row({ status: 200 })), false);
});

test('numeric fields: comparisons and ranges', () => {
  assert.equal(compile('depth:>3').test(row({ depth: 4 })), true);
  assert.equal(compile('depth:>3').test(row({ depth: 3 })), false);
  assert.equal(compile('inlinks:<=1').test(row({ inlinks: 1 })), true);
  assert.equal(compile('inlinks:<=1').test(row({ inlinks: 2 })), false);
  assert.equal(compile('words:100..300').test(row({ word_count: 150 })), true);
  assert.equal(compile('words:100..300').test(row({ word_count: 300 })), true);
  assert.equal(compile('words:100..300').test(row({ word_count: 50 })), false);
  assert.equal(compile('words:100..300').test(row({ word_count: 301 })), false);
});

test('bool field indexable: yes/no', () => {
  assert.equal(compile('indexable:no').test(row({ indexable: false })), true);
  assert.equal(compile('indexable:no').test(row({ indexable: true })), false);
  assert.equal(compile('indexable:yes').test(row({ indexable: true })), true);
});

test('text fields: substring, wildcard and quoted phrases', () => {
  assert.equal(compile('template:/blog/*').test(row({ template: '/blog/post' })), true);
  assert.equal(compile('template:/blog/*').test(row({ template: '/shop/x' })), false);
  assert.equal(compile('title:"free shipping"').test(row({ title: 'Free Shipping Guide' })), true);
  assert.equal(compile('title:"free shipping"').test(row({ title: 'Returns policy' })), false);
  assert.equal(compile('canonical:other').test(row({ canonical: 'other' })), true);
  assert.equal(compile('canonical:other').test(row({ canonical: 'self' })), false);
});

test('bare words match url or title, case-insensitively', () => {
  assert.equal(compile('shipping').test(row({ url: '/free-shipping/', title: 'X' })), true);
  assert.equal(compile('shipping').test(row({ url: '/about/', title: 'Shipping info' })), true);
  assert.equal(compile('shipping').test(row({ url: '/about/', title: 'Contact' })), false);
});

test('negation with a leading dash', () => {
  assert.equal(compile('-source:sitemap').test(row({ source: 'sitemap' })), false);
  assert.equal(compile('-source:sitemap').test(row({ source: 'crawl' })), true);
  assert.equal(compile('-status:200').test(row({ status: 200 })), false);
  assert.equal(compile('-status:200').test(row({ status: 404 })), true);
});

test('terms combine with AND', () => {
  const { test: t } = compile('status:4xx indexable:no');
  assert.equal(t(row({ status: 404, indexable: false })), true);
  assert.equal(t(row({ status: 404, indexable: true })), false);
  assert.equal(t(row({ status: 200, indexable: false })), false);
});

test('field names are case-insensitive', () => {
  assert.equal(compile('STATUS:4xx').test(row({ status: 404 })), true);
  assert.equal(compile('Indexable:no').test(row({ indexable: false })), true);
});

test('invalid queries return an error string, not a test function', () => {
  assert.match(compile('bogus:1').error, /Unknown field "bogus"/);
  assert.match(compile('depth:abc').error, /"depth" needs a number/);
  assert.match(compile('indexable:maybe').error, /"indexable" takes yes or no/);
  assert.match(compile('status:abc').error, /status takes 200, 4xx, >=400 or error/);
  assert.equal(compile('bogus:1').test, undefined);
});

test('FIELDS covers the fields CrawlView documents in its placeholder', () => {
  for (const f of ['status', 'depth', 'inlinks', 'words', 'indexable', 'canonical', 'robots', 'template', 'title']) {
    assert.ok(FIELDS[f], `missing field ${f}`);
  }
});
