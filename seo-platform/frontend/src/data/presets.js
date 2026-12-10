// Built-in starter content for each document type.
// Every figure here is an example placeholder. The editor reminds users to
// replace them with their own data before sending a document.

const s = (heading, body) => ({ heading, body });

export const PRESETS = {
  company: {
    cover_style: 'skyline-light-1',
    title: 'Company Profile',
    subtitle: 'Who we are, what we do, and the results we deliver for our clients.',
    sections: [
      s('About Us', `We are an independent studio helping growing businesses turn strategy into **measurable results**. Our team combines brand, digital and operations expertise under one roof.

::: kpis
12 | Years in business | Founded in 2014
180+ | Projects delivered | Across 9 industries
94% | Client retention | Clients who return
:::`),
      s('Mission & Values', `Our mission is to make good work simple to buy and easy to measure.

- **Clarity first.** Every engagement starts with agreed goals and success metrics.
- **Small senior teams.** The people you meet are the people who do the work.
- **Accountable delivery.** We report progress weekly against a shared plan.`),
      s('Services', `| Service | What you get | Typical timeline |
|---|---|---|
| Brand strategy | Positioning, messaging, identity | 4 to 6 weeks |
| Website design & build | UX, design, CMS development | 8 to 12 weeks |
| Growth marketing | SEO, paid media, analytics | Ongoing |
| Operations consulting | Process mapping, tooling | 3 to 8 weeks |`),
      s('How We Work', `::: timeline
Step 1 | Discover | Workshops, research and a clear brief
Step 2 | Plan | Scope, milestones and success metrics
Step 3 | Deliver | Weekly sprints with visible progress
Step 4 | Measure | Reporting and recommendations for the next phase
:::`),
      s('Client Results', `::: bar Average improvement after 6 months (example data)
Organic traffic | 64%
Lead volume | 41%
Conversion rate | 28%
:::

::: area Projects delivered per year (example data)
2021 | 18
2022 | 24
2023 | 31
2024 | 38
2025 | 46
:::

> They gave us a plan we could actually follow, and the numbers moved within a quarter.
> -- Operations Director, Retail client`),
      s('Leadership & Reach', `::: hierarchy Leadership team
Name | Reports to | Role
Managing Director | | Strategy
Creative Lead | Managing Director | Brand & design
Technology Lead | Managing Director | Web & data
Client Lead | Managing Director | Accounts
:::

::: map Clients by region (example data)
North America | 64
Europe | 48
Asia | 37
Oceania | 12
Africa | 9
South America | 10
:::`),
      s('Contact', `We would be glad to talk about your goals.

- **Email:** hello@yourcompany.com
- **Phone:** +1 (555) 010 0000
- **Website:** www.yourcompany.com`),
    ],
  },

  proposal: {
    cover_style: 'swoosh-light-1',
    title: 'Business Proposal',
    subtitle: 'A clear plan, timeline and investment to reach the goals we discussed.',
    include_signoff: true,
    sections: [
      s('Executive Summary', `Thank you for the opportunity to propose this work. Based on our conversations, your priority is to **increase qualified leads** while reducing the time your team spends on manual follow-up.

::: kpis
8 weeks | Delivery | From kickoff to launch
3 | Review rounds | Included in scope
$24,500 | Investment | Fixed fee
:::`),
      s('Understanding Your Needs', `## Current situation
- Website traffic is steady, but few visitors become enquiries
- Leads arrive through several channels and are tracked by hand
- Reporting takes the team about a day each month

## Goals
1. Double monthly qualified enquiries within six months
2. Route every lead to the right person automatically
3. Replace manual reports with a live dashboard`),
      s('Proposed Solution', `We recommend a focused programme in three parts: a conversion-led website refresh, a simple lead-routing workflow, and a reporting dashboard your team can trust.

::: callout Why this approach
Each part can be measured on its own, so you see progress after every phase rather than waiting for one large launch.
:::`),
      s('Timeline', `::: timeline
Weeks 1-2 | Discovery & planning | Workshops, analytics review, success metrics
Weeks 3-5 | Design & build | Page templates, forms and integrations
Weeks 6-7 | Automation & reporting | Lead routing and dashboard set-up
Week 8 | Launch & handover | QA, training and go-live
:::`),
      s('Investment', `| Phase | Days | Fee |
|---|---|---|
| Discovery & planning | 5 | $4,000 |
| Design & build | 15 | $12,500 |
| Automation & reporting | 6 | $5,000 |
| Launch & training | 3 | $3,000 |
| **Total** | **29** | **$24,500** |

::: donut Investment by phase
Discovery | $4,000
Design & build | $12,500
Automation | $5,000
Launch | $3,000
:::

::: warning Terms
50% due at kickoff and 50% at launch. This proposal is valid for 30 days.
:::`),
      s('Next Steps', `1. Confirm the scope and preferred start date
2. Sign the acceptance section below
3. We schedule the kickoff workshop within five working days`),
    ],
  },

  seo: {
    cover_style: 'hex-dark-1',
    title: 'SEO Audit & Report',
    subtitle: 'Technical health, content performance and a prioritised action plan.',
    sections: [
      s('Summary', `This audit reviews technical health, on-page content, backlinks and visibility for your priority keywords. Figures below are **example values**; replace them with data from your analytics and search tools.

::: kpis
68/100 | Site health score | 23 critical issues
12,400 | Monthly organic visits | Up 9% vs last quarter
41 | Keywords in top 10 | Out of 220 tracked
:::`),
      s('Technical Findings', `| Issue | Pages affected | Priority |
|---|---|---|
| Missing or duplicate title tags | 37 | High |
| Slow Largest Contentful Paint (> 2.5s) | 22 | High |
| Broken internal links (404) | 14 | Medium |
| Images without alt text | 96 | Medium |
| Missing structured data | All templates | Low |

::: gauge Core scores (example data)
Performance | 64
Accessibility | 88
Best practices | 92
SEO | 79
:::

::: callout Quick win
Fixing title tags and broken links can be done in under a week and usually improves click-through rate quickly.
:::`),
      s('Content & Keywords', `::: line Organic sessions, last 6 months (example data)
May | 9,800
Jun | 10,400
Jul | 10,100
Aug | 11,200
Sep | 11,900
Oct | 12,400
:::

::: column Organic clicks by page group (example data)
Blog | 5,200
Service pages | 3,900
Home page | 2,100
Case studies | 1,200
:::

## Opportunities
- Expand the five service pages that rank between positions 11 and 20
- Merge overlapping blog posts that compete for the same query
- Add FAQ sections that answer common questions from search results`),
      s('Backlink Profile', `Your site has links from a healthy mix of industry sites, but growth has slowed. We recommend a steady outreach plan built on useful resources rather than volume.

- Referring domains: **310** (example)
- New referring domains last 90 days: **14** (example)
- Toxic or spam links to review: **8** (example)`),
      s('Action Plan', `::: timeline
Month 1 | Technical fixes | Titles, broken links, image optimisation
Month 2 | Content upgrades | Improve 5 service pages, merge overlaps
Month 3 | Authority building | Outreach and digital PR campaign
Ongoing | Monitoring | Monthly ranking and traffic report
:::`),
    ],
  },

  social_media: {
    cover_style: 'glow-dark-1',
    title: 'Social Media Plan',
    subtitle: 'Channels, content pillars and a posting calendar for the next quarter.',
    sections: [
      s('Objectives', `This plan focuses on three goals for the quarter:

1. Grow engaged followers on the two channels that drive the most enquiries
2. Publish consistently with a clear content mix
3. Turn social traffic into measurable leads

::: kpis
+25% | Follower growth | Quarter target
4.5% | Engagement rate | Target average
150 | Social leads | Quarter target
:::`),
      s('Audience', `| Segment | What they care about | Best channel |
|---|---|---|
| Decision makers | Results, case studies, ROI | LinkedIn |
| Practitioners | How-to tips and tools | Instagram, YouTube |
| Local community | Events, team, behind the scenes | Facebook |`),
      s('Content Pillars', `- **Educate:** quick tips, explainers and checklists (40%)
- **Prove:** case studies, testimonials and results (25%)
- **Connect:** team stories, events and culture (20%)
- **Convert:** offers, webinars and lead magnets (15%)

::: donut Content mix
Educate | 40%
Prove | 25%
Connect | 20%
Convert | 15%
:::`),
      s('Channel Plan', `::: column Posts per week by channel
Channel | Organic | Boosted
LinkedIn | 4 | 1
Instagram | 5 | 2
Facebook | 3 | 1
YouTube | 1 | 0
:::`),
      s('Monthly Calendar', `::: timeline
Week 1 | Launch theme | Educational carousel series and a short video
Week 2 | Proof | Case study post and client testimonial
Week 3 | Community | Behind the scenes and team spotlight
Week 4 | Conversion | Webinar invite and lead magnet promotion
:::`),
      s('Measurement', `We will report monthly on reach, engagement rate, link clicks and leads, with one clear recommendation for the following month.`),
    ],
  },

  marketing: {
    cover_style: 'overlay-light-1',
    title: 'Marketing Strategy',
    subtitle: 'Positioning, audience, channels and budget for the year ahead.',
    sections: [
      s('Executive Summary', `This strategy sets out how we will reach the right buyers, communicate a clear difference, and invest the budget where it has the strongest return.

::: kpis
$120k | Annual budget | Example figure
3.5x | Target return | Pipeline vs spend
600 | Qualified leads | Annual target
:::`),
      s('Market & Positioning', `## Positioning statement
For growing mid-sized businesses that need dependable results, we are the partner that pairs senior expertise with transparent reporting.

## Key differentiators
- Senior team on every account
- Fixed-scope packages with clear outcomes
- Monthly reporting tied to revenue, not vanity metrics`),
      s('Target Audience', `| Persona | Role | Main challenge | Message |
|---|---|---|---|
| Growth lead | Marketing manager | Proving ROI | Reporting you can take to the board |
| Owner | Founder or CEO | Limited time | One partner, clear plan |
| Operator | Operations head | Scattered tools | Simple systems that connect |`),
      s('Channel Mix & Budget', `::: pie Budget allocation (example)
Search ads | $36,000
SEO & content | $30,000
LinkedIn | $24,000
Email & automation | $12,000
Events | $18,000
:::`),
      s('Roadmap', `::: timeline
Q1 | Foundations | Messaging, website updates, tracking
Q2 | Demand | Search, LinkedIn and content programme
Q3 | Scale | Double down on best channels, add events
Q4 | Optimise | Retention campaigns and next-year planning
:::`),
      s('KPIs & Reporting', `- Cost per qualified lead
- Lead to opportunity conversion rate
- Pipeline value influenced by marketing
- Return on ad spend by channel

::: funnel Demand funnel targets (example)
Website visitors | 120,000
Marketing qualified leads | 3,600
Sales qualified leads | 1,100
Opportunities | 420
Customers | 140
:::

::: progress Year-one targets (example)
Qualified leads | 420 | 600
Pipeline influenced | $1.1M | $1.5M
Website conversion | 2.6% | 3.5%
:::`),
    ],
  },

  development: {
    cover_style: 'network-dark-3',
    title: 'Development Proposal',
    subtitle: 'Requirements, architecture, delivery plan and cost for your application.',
    include_signoff: true,
    sections: [
      s('Project Overview', `You need a secure customer portal where clients can view orders, download invoices and raise support requests. This proposal describes how we will design, build and launch it.

::: kpis
12 weeks | Delivery | Including QA
6 | Sprints | Two weeks each
$48,000 | Estimate | Fixed scope
:::`),
      s('Requirements', `## Functional
- Secure sign-in with email and two-factor authentication
- Order history with search and filters
- Invoice downloads as PDF
- Support tickets with file attachments and status tracking

## Non-functional
- Page loads under 2 seconds on 4G
- WCAG 2.1 AA accessibility
- Daily backups and audit logging`),
      s('Architecture', `| Layer | Technology | Purpose |
|---|---|---|
| Frontend | React | Fast, accessible user interface |
| API | Laravel | Business logic and integrations |
| Database | PostgreSQL | Reliable relational storage |
| Hosting | Managed cloud | Autoscaling and monitoring |

::: callout Security
All data is encrypted in transit and at rest. Access is role-based and every change is logged.
:::`),
      s('Delivery Plan', `::: gantt Delivery schedule
Phase | Start week | End week
Foundations | 1 | 2
Core features | 3 | 6
Support module | 7 | 10
Launch | 11 | 12
:::

::: timeline
Sprint 1 | Foundations | Architecture, design system, authentication
Sprints 2-3 | Core features | Orders, invoices and search
Sprints 4-5 | Support module | Tickets, attachments, notifications
Sprint 6 | Launch | QA, performance tuning, deployment
:::`),
      s('Cost Estimate', `| Workstream | Hours | Cost |
|---|---|---|
| UX & UI design | 80 | $8,000 |
| Frontend development | 140 | $14,000 |
| Backend & integrations | 160 | $16,000 |
| QA & launch | 100 | $10,000 |
| **Total** | **480** | **$48,000** |

::: donut Effort by workstream (hours)
Design | 80
Frontend | 140
Backend | 160
QA & launch | 100
:::`),
      s('Support & Maintenance', `After launch we offer a monthly plan covering security updates, monitoring and up to 10 hours of improvements.`),
    ],
  },

  report: {
    cover_style: 'slabs-dark-1',
    title: 'Quarterly Business Report',
    subtitle: 'Performance, insights and recommendations for the quarter.',
    // Annual / Business Report writing method (see lib/aiChat.js
    // REPORT_METHODS): Executive Summary → Performance → Financials →
    // Challenges → Outlook. Same content as before, redistributed into
    // that structure, nothing was dropped.
    sections: [
      s('Executive Summary', `The quarter closed ahead of plan on revenue, with strong customer retention and a clear opportunity to improve margins. All numbers below are **example values**.

::: kpis
$1.24M | Revenue | +12% vs last quarter
31% | Gross margin | -2 pts vs target
96% | Customer retention | Best quarter this year
:::`),
      s('Performance', `::: column Revenue by month ($k, example)
Month | Last year | This year
July | $340k | $380k
August | $355k | $410k
September | $372k | $450k
:::

| Segment | Revenue | Change |
|---|---|---|
| Enterprise | $620,000 | +18% |
| Mid-market | $430,000 | +9% |
| Small business | $190,000 | +2% |

- Average delivery time improved from 9 to 7 days
- Support tickets resolved within SLA: **92%**
- Two new hires joined the delivery team

::: gauge Service levels (example)
On-time delivery | 91
Tickets in SLA | 92
Customer satisfaction | 88
:::`),
      s('Financials', `::: waterfall Profit bridge ($k, example)
Revenue | 1,240
Cost of sales | -560
Salaries | -290
Overheads | -84
Net profit | =
:::

| Line | Amount | Share |
|---|---|---|
| Revenue | $1,240,000 | 100% |
| Cost of sales | $560,000 | 45% |
| Salaries | $290,000 | 23% |
| Overheads | $84,000 | 7% |
| **Net profit** | **$306,000** | **25%** |

All figures above are **example data** — replace them with the real numbers before sending.`),
      s('Challenges', `::: warning Margin pressure
Supplier costs rose during the quarter. Without action, gross margin may fall a further 1 to 2 points.
:::

- Dependence on two enterprise clients for 35% of revenue
- Hiring for senior roles is taking longer than planned`),
      s('Outlook', `The outlook is positive if the three actions below are taken in the next quarter.

1. Renegotiate the two largest supplier contracts before renewal
2. Launch a mid-market referral programme to diversify revenue
3. Introduce quarterly pricing reviews for enterprise accounts

Next review: end of next quarter, against the same measures used in this report.`),
    ],
  },

  // ------------------------------------------------------------------
  // Modern report types (taught to the chatbot — see lib/aiChat.js
  // REPORT_TYPES). Every figure below is an EXAMPLE placeholder: the
  // chatbot marks starter figures as source "example" in the manifest,
  // and the editor reminds users to replace them with real audit data
  // before sending. Category mapping (backend only accepts 8 categories):
  //   website_audit -> seo, social_media_report -> social_media,
  //   business_proposal -> proposal, audit_report -> report.
  // ------------------------------------------------------------------
  website_audit: {
    cover_style: 'network-dark-1',
    title: 'Website Technical Audit',
    subtitle: 'Performance, SEO, security, accessibility and content — with a prioritised action plan.',
    sections: [
      s('Executive Summary', `This audit reviews the website the way a visitor and a search engine see it — and, for the internal part, the way the team that runs it sees it. Overall health is **moderate**: the site is solid on accessibility and best practices, but page speed and SEO basics are holding it back. All scores and figures below are **example values**; replace them with the results of a real audit before sending.\n\n::: kpis\n68/100 | Overall health score | 6 findings need action\n64/100 | Performance | Weakest score — fix first\n79/100 | SEO | Titles and structured data\n:::`),
      s('Scope & Method', `Internal and external audit — the site was reviewed both from inside (code, CMS, analytics, hosting) and from outside, exactly as a visitor and a search engine see it.\n\n- **Tools:** page-speed and accessibility checks, search-engine crawl, security-header scan, manual review on desktop and mobile\n- **Coverage:** home page, service pages, blog, forms and checkout where present\n- **Period:** the audit reflects the site as found on the audit date; fixes are listed in priority order`),
      s('Performance', `::: gauge Core scores (example data)\nPerformance | 64\nAccessibility | 88\nBest practices | 92\nSEO | 79\n:::\n\n- **Performance 64/100** — the weakest score; page speed is the first fix\n- **Accessibility 88/100** — good, with alt-text and contrast gaps to close\n- **Best practices 92/100** — strong; HTTPS and console errors need a check\n- **SEO 79/100** — titles and structured data are holding the score down`),
      s('SEO', `Search visibility is held back by basics, not by content quality.\n\n- 37 pages have missing or duplicate title tags\n- 14 broken internal links (404) waste crawl budget and trust\n- Structured data is missing on all key templates, so no rich results appear\n- The blog ranks for 41 keywords in the top 10 out of 220 tracked (example)`),
      s('Security', `- **HTTPS:** force it on every page — no mixed content\n- **Headers:** set a content-security policy, X-Frame-Options and HSTS\n- **Forms:** validate on the server, add spam protection and rate limits\n- **Software:** update the CMS, plugins and dependencies; remove unused ones\n- **Backups:** daily automatic backups, tested restores every quarter`),
      s('Accessibility', `The site is usable with a keyboard and a screen reader, with gaps to close:\n\n- 96 images have no alt text\n- Colour contrast fails on 8 buttons and links\n- Two forms have fields without labels\n- Focus order is logical on all tested pages`),
      s('Mobile & UX', `Most visitors arrive on a phone. The layout adapts well, but the mobile menu is slow to open and the contact form is hard to complete on a small screen. Tap targets on the home page are below the recommended size on 6 elements.`),
      s('Content & Structure', `Content is clear and well written. Structure needs work: three service pages overlap and compete for the same search query, and the blog has 12 posts with no internal links pointing to them.`),
      s('Findings', `| Issue | Severity | Impact | Recommendation |\n|---|---|---|---|\n| Slow Largest Contentful Paint on key pages | High | Visitors leave before the page loads | Optimise images and defer non-critical scripts |\n| Missing or duplicate title tags | High | Lower click-through from search | Rewrite titles, one unique title per page |\n| No HTTPS on some pages | High | Browser warnings and lost trust | Force HTTPS everywhere |\n| Broken internal links (404) | Medium | Dead ends for visitors and search engines | Fix or redirect every broken link |\n| Images without alt text | Medium | Screen-reader users miss the content | Add descriptive alt text to every image |\n| Missing structured data | Low | No rich results in search | Add schema markup to key templates |\n\nAll rows above are **example findings** — replace them with the results of a real audit before sending.`),
      s('Priority Action Plan', `::: timeline\nWeek 1 | Critical fixes | HTTPS everywhere, image optimisation, title tags\nWeek 2 | High priority | Broken links, alt text, structured data\nWeek 3 | Medium priority | Contrast fixes, form labels, menu speed\nWeek 4 | Review | Re-run the audit and confirm every score improved\n:::`),
      s('Conclusion', `The website is in reasonable shape, but the three High-severity findings — page speed, titles and HTTPS — should be fixed in the next two weeks. After that, the medium-priority work is mostly content and accessibility polish. A re-audit in one month will confirm the scores moved.`),
    ],
  },

  social_media_report: {
    cover_style: 'glow-dark-1',
    title: 'Social Media Report',
    subtitle: 'Platforms, audience growth, content performance and what to do next.',
    sections: [
      s('Executive Summary', `Social media is growing, and video is doing the heavy lifting. TikTok grew fastest this quarter and has the highest engagement; Facebook is flat and needs a decision. All figures below are **example values**; replace them with the real numbers from each platform before sending.\n\n::: kpis\n51,400 | Total followers | +19% in 90 days\n4.6% | Average engagement rate | TikTok leads at 7.2%\n1,240 | Social leads | This quarter\n:::`),
      s('Platforms Overview', `| Platform | Followers | Engagement | Growth (90 days) |\n|---|---|---|---|\n| Instagram | 12,400 | 4.8% | +18% |\n| Facebook | 8,900 | 2.1% | +6% |\n| LinkedIn | 5,600 | 3.4% | +22% |\n| TikTok | 21,300 | 7.2% | +41% |\n| X | 3,200 | 1.4% | +3% |\n\n::: column Followers by platform (example data)\nInstagram | 12400\nFacebook | 8900\nLinkedIn | 5600\nTikTok | 21300\nX | 3200\n:::`),
      s('Audience & Growth', `The audience is mostly 25–44, split between decision makers on LinkedIn and practitioners on Instagram and TikTok. Growth came from short video: 8 of the 10 fastest-growing posts this quarter were videos under 60 seconds.\n\n::: line Followers, last 6 months (example data)\nMonth | Followers\nMay | 38,200\nJune | 40,100\nJuly | 42,800\nAugust | 45,900\nSeptember | 48,600\nOctober | 51,400\n:::`),
      s('Content Performance', `| Content type | Posts | Avg engagement | Best post |\n|---|---|---|---|\n| Short video | 24 | 7.8% | Behind-the-scenes tour |\n| Carousel | 18 | 5.1% | Pricing explainer |\n| Single image | 20 | 2.4% | Team photo |\n| Text / link | 16 | 1.9% | Blog announcement |\n\nVideo outperforms every other format by a wide margin — the content mix should follow it.`),
      s('Engagement Analysis', `Engagement is highest on TikTok (7.2%) and Instagram (4.8%), lowest on X (1.4%). Posts published between 6pm and 9pm perform best, and posts that ask a question get roughly twice the comments of announcements. Response time to comments and messages averages 5 hours — the goal is under 2 hours.`),
      s('Competitor Snapshot', `| Competitor | Followers | Posting | What they do well |\n|---|---|---|---|\n| Competitor A | 48,000 | Daily | Short video, every day |\n| Competitor B | 31,000 | 4x/week | Customer stories and reviews |\n| Competitor C | 19,000 | 3x/week | Educational carousels |\n\nWe post less often than the leaders and rarely in video — that is the gap to close first.`),
      s('Findings & Recommendations', `1. **Post video 4 times a week** — it is the only format growing fast\n2. **Cut X to 2 posts a week** and move that time to TikTok and Instagram\n3. **Answer comments within 2 hours** — engagement compounds when replies are fast\n4. **Repurpose the top 5 videos** as carousels for LinkedIn\n5. **Review Facebook in one quarter** — if growth stays flat, stop posting there and keep the page for support only`),
    ],
  },

  business_proposal: {
    cover_style: 'swoosh-light-1',
    title: 'Business Proposal',
    subtitle: 'A clear plan, timeline and investment to reach the goals we discussed.',
    include_signoff: true,
    sections: [
      s('Executive Summary', `Thank you for the opportunity to propose this work. Based on our conversations, your priority is to **increase qualified leads** while reducing the time your team spends on manual follow-up. This proposal sets out what we will do, when, and what it costs. All figures below are **example values**.\n\n::: kpis\n8 weeks | Delivery | From kickoff to launch\n3 | Review rounds | Included in scope\n$24,500 | Investment | Fixed fee\n:::`),
      s('About Us', `We are an independent studio helping growing businesses turn strategy into **measurable results**. Our team combines brand, digital and operations expertise under one roof.\n\n- **Clarity first.** Every engagement starts with agreed goals and success metrics.\n- **Small senior teams.** The people you meet are the people who do the work.\n- **Accountable delivery.** We report progress weekly against a shared plan.`),
      s('Problem / Opportunity', `## Current situation\n- Website traffic is steady, but few visitors become enquiries\n- Leads arrive through several channels and are tracked by hand\n- Reporting takes the team about a day each month\n\n## Opportunity\nA conversion-led refresh plus simple automation can double qualified enquiries within six months, without adding headcount.`),
      s('Proposed Solution', `We recommend a focused programme in three parts: a conversion-led website refresh, a simple lead-routing workflow, and a reporting dashboard your team can trust.\n\n::: callout Why this approach\nEach part can be measured on its own, so you see progress after every phase rather than waiting for one large launch.\n:::`),
      s('Scope of Work', `- Website refresh: home page, service pages, forms and blog templates\n- Lead routing: every enquiry routed to the right person automatically\n- Dashboard: live view of traffic, leads and conversions\n- Training: two sessions for your team, plus written guides\n\nOut of scope: paid advertising spend, CRM licence costs, and content writing beyond the pages listed above.`),
      s('Timeline', `::: timeline\nWeeks 1-2 | Discovery & planning | Workshops, analytics review, success metrics\nWeeks 3-5 | Design & build | Page templates, forms and integrations\nWeeks 6-7 | Automation & reporting | Lead routing and dashboard set-up\nWeek 8 | Launch & handover | QA, training and go-live\n:::`),
      s('Investment / Pricing', `| Phase | Days | Fee |\n|---|---|---|\n| Discovery & planning | 5 | $4,000 |\n| Design & build | 15 | $12,500 |\n| Automation & reporting | 6 | $5,000 |\n| Launch & training | 3 | $3,000 |\n| **Total** | **29** | **$24,500** |\n\n::: donut Investment by phase\nDiscovery | $4,000\nDesign & build | $12,500\nAutomation | $5,000\nLaunch | $3,000\n:::`),
      s('Why Us', `- **12 years** in business, 180+ projects delivered\n- **94% client retention** — clients come back\n- Senior people only: the team you meet does the work\n- Fixed fee, fixed timeline, weekly reporting`),
      s('Terms', `50% due at kickoff and 50% at launch. This proposal is valid for 30 days. Changes to scope are quoted separately before work starts.`),
      s('Next Steps', `1. Confirm the scope and preferred start date\n2. Sign the acceptance section below\n3. We schedule the kickoff workshop within five working days`),
    ],
  },

  audit_report: {
    cover_style: 'slabs-dark-1',
    title: 'Audit Report',
    subtitle: 'Scope, findings, risk ratings and a prioritised action plan.',
    sections: [
      s('Executive Summary', `This audit reviewed the area in scope, found **6 findings** (1 critical, 3 high, 2 medium), and lists what to fix first. The overall position is manageable: nothing stops the business from operating, but the critical finding should be fixed within two weeks. All figures below are **example values**; replace them with the results of a real audit before sending.\n\n::: kpis\n6 | Findings | 1 critical, 3 high, 2 medium\n2 weeks | Critical fix deadline | See Action Plan\n88/100 | Control score | After fixes, target 95+\n:::`),
      s('Scope', `What was reviewed, and what was not:\n\n- **In scope:** the processes, systems and records listed in the Methodology\n- **Out of scope:** areas not listed here were not reviewed and no opinion is given on them\n- **Period:** the audit reflects the position on the audit date`),
      s('Methodology', `- Reviewed documents, records and system settings\n- Interviewed the people who run the process day to day\n- Tested a sample of transactions end to end\n- Compared what we found against good practice and the organisation's own policies`),
      s('Findings', `| Finding | Severity | Impact | Recommendation |\n|---|---|---|---|\n| Slow key pages lose visitors | High | Revenue at risk | Optimise images and defer scripts |\n| Missing or duplicate titles | High | Lower search visibility | Rewrite titles, one per page |\n| Broken links on key pages | Medium | Dead ends for visitors | Fix or redirect every broken link |\n| No HTTPS on some pages | High | Browser warnings, lost trust | Force HTTPS everywhere |\n| Images without alt text | Medium | Accessibility gap | Add descriptive alt text |\n| Missing structured data | Low | No rich search results | Add schema markup |\n\nAll rows above are **example findings** — replace them with the results of a real audit before sending.`),
      s('Risk Rating', `| Risk | Likelihood | Impact | Rating |\n|---|---|---|---|\n| Slow pages lose visitors | High | High | Critical |\n| Broken links damage trust | Medium | Medium | High |\n| Missing HTTPS on some pages | Low | High | High |\n| Outdated plugins | Medium | High | High |\n| Thin content on service pages | High | Medium | Medium |\n\nFix Critical and High risks first — they are listed in the Action Plan.`),
      s('Recommendations', `1. Fix the critical finding within two weeks and confirm it is resolved\n2. Clear the three high-severity findings within one month\n3. Add the two medium findings to the next quarterly plan\n4. Re-audit in one month to confirm the scores moved`),
      s('Action Plan', `::: timeline\nWeek 1 | Critical fixes | HTTPS everywhere, image optimisation, title tags\nWeek 2 | High priority | Broken links, alt text, structured data\nWeek 3 | Medium priority | Contrast fixes, form labels, menu speed\nWeek 4 | Review | Re-run the audit and confirm every score improved\n:::`),
    ],
  },

  invoice: {
    title: 'Invoice',
    subtitle: '',
    include_cover: false,
    include_toc: false,
    sections: [
      s('Terms & Conditions', `- Payment is due within 30 days of the invoice date
- Late payments may incur interest as stated in the agreement
- Please include the invoice number as your payment reference`),
    ],
    invoice: {
      number: 'INV-0001',
      currency: 'USD',
      tax_label: 'Tax',
      tax_rate: '0',
      discount: '0',
      amount_paid: '0',
      payment_details: 'Bank name: Your Bank\nAccount name: Your Company\nAccount number: 0000 0000 0000',
      notes: 'Thank you for your business.',
      items: [
        { description: 'Strategy workshop', details: 'Half-day session with your team', quantity: '1', unit_price: '1200' },
        { description: 'Design services', details: 'Billed per day', quantity: '5', unit_price: '650' },
        { description: 'Project management', details: '', quantity: '1', unit_price: '400' },
      ],
    },
  },
};
