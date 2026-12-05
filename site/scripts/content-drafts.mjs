/**
 * Draft copy edits with DeepSeek for partyprintkit pages (adapted from
 * Research/mictoo/scripts/content-drafts.mjs, 2026-12-05).
 *
 * Reads content/facts.md, content/entities.md, content/keyword-rules-ppk.md,
 * the base rules from Research/mictoo/docs/content-entities/keyword-rules.md
 * and content/briefs-keywords.json; sends each page's .astro source with its
 * tasks and writes proposed find/replace edits to output/content-drafts/.
 * Source files are NOT changed.
 *
 *   cd site && node scripts/content-drafts.mjs                  all pages
 *   cd site && node scripts/content-drafts.mjs party-hats home  some pages
 *
 * DEEPSEEK_API_KEY: environment, else site/.env.local, else
 * ../Research/mictoo/.env.local. api.deepseek.com answers from the Mac.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { transform as astroTransform } from '@astrojs/compiler-rs'
import { transformSync } from 'esbuild'

const SITE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const ROOT = path.resolve(SITE, '..')
for (const envFile of [path.join(SITE, '.env.local'), path.join(ROOT, '../Research/mictoo/.env.local')]) {
  if (process.env.DEEPSEEK_API_KEY || !fs.existsSync(envFile)) continue
  for (const line of fs.readFileSync(envFile, 'utf8').split('\n')) {
    const m = line.match(/^\s*DEEPSEEK_API_KEY\s*=\s*"?([^"\s]+)"?/)
    if (m) process.env.DEEPSEEK_API_KEY = m[1]
  }
}
const KEY = process.env.DEEPSEEK_API_KEY
if (!KEY) { console.error('DEEPSEEK_API_KEY not found (env, site/.env.local, Research/mictoo/.env.local)'); process.exit(1) }
const MODEL = process.env.DEEPSEEK_MODEL || 'deepseek-chat'

const DIR = path.join(ROOT, 'content')
const read = (p) => (fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : '')
const FACTS = read(path.join(DIR, 'facts.md'))
const ENTITIES = read(path.join(DIR, 'entities.md'))
const RULES = read(path.join(ROOT, '../Research/mictoo/docs/content-entities/keyword-rules.md'))
const RULES_PPK = read(path.join(DIR, 'keyword-rules-ppk.md'))
const BRIEFS = JSON.parse(read(path.join(DIR, 'briefs-keywords.json')))
const OUT = path.join(ROOT, 'output/content-drafts')
fs.mkdirSync(OUT, { recursive: true })

const SYSTEM = `You edit English website copy for PartyPrintKit, a free site of printable party decorations and calendars (PDF for A4 and US Letter, no editor, no account).
You get the product facts, the topic entities, keyword rules, the full source of one Astro page (.astro: a JS/TS frontmatter between --- lines, then an HTML-like template) and a list of tasks.
Return JSON: {"edits":[{"find":"...","replace":"...","why":"..."}]}.

Hard rules:
- "find" is an exact, verbatim substring of the source, long enough to occur only once. Keep each find small: one string, one FAQ item, one tag's text or one line.
- "replace" must keep the file valid. In the frontmatter, keep the quote style; inside single-quoted strings use the typographic apostrophe ’ instead of '. In the template, write & as &amp; and never break tags or attributes. To add a FAQ item, use the item before it as "find" and return that item followed by the new one.
- Never change the text of an <h2> element. Never change hrefs, imports, ids, CSS, file paths, component names or numbers.
- Every claim must follow from the facts. Never invent features, sizes, numbers, reviews or user counts. "Not available" must not be implied.
- Style: a practitioner explaining to a friend who is printing tonight. Short sentences. Concrete. US English. No marketing words (seamless, elevate, stunning, perfect, effortless, unlock). No em dash (—) or en dash (–): use a comma, colon or period.
- Keywords: lowercase inside sentences, Title Case allowed in headings. A keyword must never make a sentence awkward; if it would, use a variant or skip.`

async function ask(user) {
  for (let attempt = 1; attempt <= 3; attempt++) {
    const r = await fetch('https://api.deepseek.com/chat/completions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${KEY}` },
      body: JSON.stringify({ model: MODEL, temperature: 0.3, max_tokens: 8000,
        response_format: { type: 'json_object' },
        messages: [{ role: 'system', content: SYSTEM }, { role: 'user', content: user }] }),
    })
    if (r.ok) {
      const j = await r.json()
      try { return JSON.parse(j.choices[0].message.content) } catch { console.warn('  bad JSON, retry', attempt) }
    } else console.warn('  HTTP', r.status, (await r.text()).slice(0, 200), 'retry', attempt)
    await new Promise((res) => setTimeout(res, 3000 * attempt))
  }
  throw new Error('DeepSeek failed 3 times')
}

const count = (hay, needle) => hay.split(needle).length - 1

async function syntaxOk(text) {
  const m = text.match(/^---\n([\s\S]*?)\n---\n/)
  try {
    if (m) transformSync(m[1], { loader: 'ts', format: 'esm' })
  } catch (e) { return 'frontmatter: ' + String(e.message).slice(0, 300) }
  try {
    const r = await astroTransform(text, { filename: 'page.astro' })
    const errs = (r.diagnostics || []).filter((d) => d.severity === 'error' || d.severity === 1)
    if (errs.length) return 'template: ' + errs.map((d) => d.text).join('; ').slice(0, 300)
  } catch (e) { return 'template: ' + String(e).slice(0, 300) }
  return ''
}

const visible = (src) => src.replace(/^---\n[\s\S]*?\n---\n/, (fm) => fm.replace(/import .*\n/g, ''))
const kwCount = (text, kw) => {
  const re = new RegExp('(?<![a-z0-9])' + kw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/ /g, '[ -]') + '(?![a-z0-9])', 'gi')
  return (visible(text).match(re) || []).length
}
const h2s = (text) => [...text.matchAll(/<h2[^>]*>([\s\S]*?)<\/h2>/g)].map((m) => m[1].trim())

const only = process.argv.slice(2)
const report = []
for (const [slug, brief] of Object.entries(BRIEFS)) {
  if (only.length && !only.includes(slug)) continue
  const src = fs.readFileSync(path.join(ROOT, brief.file), 'utf8')
  console.log(`${slug}: asking ${MODEL}...`)
  const ent = ENTITIES.split(/\n(?=## )/).find((s) => s.startsWith(`## ${brief.url} `)) || ''
  const user = `# Product facts\n${FACTS}\n\n# Topic entities for this page\n${ent}\n\n# Keyword rules (base, measured on another niche: use the method, not its examples)\n${RULES}\n\n# Keyword rules for this site (override the base)\n${RULES_PPK}\n\n# Tasks for this page\n${brief.tasks.map((t, i) => `${i + 1}. ${t}`).join('\n')}\n\n# Source of ${brief.file}\n\`\`\`astro\n${src}\n\`\`\``
  const res = await ask(user)
  let patched = src
  const edits = (res.edits || []).map((e) => {
    const problems = []
    if (!e.find || count(patched, e.find) !== 1) problems.push(`find occurs ${e.find ? count(patched, e.find) : 0} times`)
    if (/[—–]/.test(e.replace || '')) problems.push('dash in replace')
    if (!problems.length) {
      const next = patched.replace(e.find, () => e.replace)
      if (JSON.stringify(h2s(next)) !== JSON.stringify(h2s(patched))) problems.push('changes an <h2>')
      else patched = next
    }
    return { ...e, ok: !problems.length, problems }
  })
  const syntax = await syntaxOk(patched)
  const counts = { keyword: brief.keyword, before: kwCount(src, brief.keyword), after: kwCount(patched, brief.keyword) }
  fs.writeFileSync(path.join(OUT, `${slug}.json`), JSON.stringify({ file: brief.file, syntax, counts, edits }, null, 2))
  fs.writeFileSync(path.join(OUT, `${slug}.patched.astro`), patched)
  const bad = edits.filter((e) => !e.ok).length
  console.log(`  ${edits.length} edits, ${bad} rejected${syntax ? ', SYNTAX ERROR' : ''}, '${counts.keyword}' ${counts.before} -> ${counts.after}`)
  report.push(`## ${slug} (${brief.file}) '${counts.keyword}': ${counts.before} -> ${counts.after}\n${syntax ? `\nSyntax: ${syntax}\n` : ''}\n` + edits.map((e) =>
    `- ${e.ok ? 'OK' : 'REJECTED: ' + e.problems.join(', ')} | ${e.why || ''}\n  - was: ${e.find}\n  - now: ${e.replace}`).join('\n'))
}
fs.writeFileSync(path.join(OUT, 'REVIEW-keywords.md'), `# DeepSeek drafts ${new Date().toISOString().slice(0, 10)}\n\n${report.join('\n\n')}\n`)
console.log('\nDone. Review: output/content-drafts/REVIEW-keywords.md')
