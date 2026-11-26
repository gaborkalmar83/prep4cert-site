"""Build the Prep 4 Cert exam pages (standard library only).

Reads  <SRC>/<exam-id>/exam.json and the q-*.json files named in it (the shipped content of the Android app).
Writes exams/<code>/index.html for each exam, exams/index.html (hub), exams/exam.css, not-an-exam-dump.html and sitemap.xml.

Run from the repo root:   python -I tools\\build_exams.py [exam-id ...]
Without arguments it builds the 12 exams of EXAMS, in that order. With arguments it builds only those exams
(and does not touch the hub or the sitemap). An exam whose curriculumDate year is before 2026 is refused
(exit code 2), so AZ-104 and MB-820 are blocked by rule, not by list.

Only five sample questions per exam are written, taken from the app's free 15-question preview of that exam
(the same selection as Exam.freeIds in the app: questions in file order, then question[i * n / 15] for i in 0..14,
integer division; the five samples are free-preview positions 2, 5, 8, 11 and 14 of 15, counting from 1).
The question banks are never copied as a whole.
"""
import hashlib
import html
import json
import os
import random
import re
import sys

SRC = os.environ.get('P4C_EXAMS', r'C:\dev\certprep\app\src\main\assets\exams')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = 'https://prep4cert.kalmarium.com'
PKG = 'com.kalmarium.prep4cert'
LASTMOD = '2026-11-26'
FREE_PREVIEW = 15
SAMPLE_POSITIONS = [1, 4, 7, 10, 13]  # 0-based positions inside the free preview
MIN_YEAR = 2026
FORBIDDEN = ('AZ-104', 'MB-820', 'guarantee')

EXAMS = ['az-900', 'sc-900', 'pl-300', 'dp-900', 'ai-103', 'sc-200', 'az-305', 'gh-900', 'gh-300', 'ab-731', 'ab-900', 'sc-401']

# Same families and order as the exam list on the home page (listing text of the Play store).
GROUPS = [
    ('Azure', ['AZ-900', 'AZ-104', 'AZ-305', 'AZ-400', 'AZ-700', 'AZ-140', 'AZ-802']),
    ('AI', ['AI-103', 'AI-200', 'AI-300', 'AB-100', 'AB-620', 'AB-730', 'AB-731', 'AB-900']),
    ('Security', ['SC-900', 'SC-200', 'SC-300', 'SC-401', 'SC-100']),
    ('Data and Power Platform', ['DP-900', 'DP-300', 'DP-420', 'DP-600', 'DP-700', 'DP-750', 'DP-800', 'PL-900', 'PL-300', 'AB-400', 'AB-410']),
    ('Dynamics 365', ['MB-230', 'MB-310', 'MB-330', 'MB-500', 'MB-800', 'MB-820', 'AB-210', 'AB-250']),
    ('Microsoft 365 and endpoints', ['MD-102', 'MS-700', 'MS-721']),
    ('GitHub', ['GH-900', 'GH-100', 'GH-200', 'GH-300', 'GH-500']),
]

SISTERS = [
    ('knowdrop', 'knowdrop.kalmarium.com', 'Knowdrop', 'daily trivia quiz'),
    ('mahjong365', 'mahjong365.kalmarium.com', 'Mahjong365', 'mahjong solitaire with large tiles'),
    ('tankageddon', 'tankageddon.kalmarium.com', 'Tankageddon', 'offline tank shooter'),
    ('lingua-pairs', 'lingua.kalmarium.com', 'Lingua Pairs', 'word memory game for languages'),
    ('bilingua', 'bilingua.kalmarium.com', 'Bilingua Reader', 'bilingual EPUB and PDF reader'),
    ('network-troubleshooter', 'netcheck.kalmarium.com', 'Ultimate Network Troubleshooter', 'WiFi analyzer and network tools'),
    ('lazy-intercom', 'intercom.kalmarium.com', 'Lazy Intercom', 'family intercom for Android'),
    ('crack-a-fold', 'crackafold.kalmarium.com', 'Crack A Fold', 'foldable phone prank'),
]

DISCLAIMER = ('Prep 4 Cert is an independent study aid, not affiliated with or endorsed by Microsoft. '
              'Exam names and codes are used only to identify the exam.')
TRADEMARK = ('Microsoft, Azure, Microsoft 365, Dynamics 365, Power Platform, Copilot and GitHub are trademarks of the Microsoft group of companies. '
             'Google Play and the Google Play logo are trademarks of Google LLC.')


class Refused(Exception):
    pass


def esc(s):
    return html.escape(s, quote=False)


def attr(s):
    return html.escape(s, quote=True).replace('&#x27;', "'")


# ---------------------------------------------------------------- data

def load_exam(exam_id):
    d = os.path.join(SRC, exam_id)
    if not os.path.isfile(os.path.join(d, 'exam.json')):
        raise Refused(f'{exam_id}: no exam.json under {SRC}')
    with open(os.path.join(d, 'exam.json'), encoding='utf-8') as f:
        meta = json.load(f)
    years = re.findall(r'\b(20\d\d)\b', meta.get('curriculumDate', ''))
    if not years or int(years[0]) < MIN_YEAR:
        raise Refused(f'{exam_id}: curriculumDate "{meta.get("curriculumDate")}" is older than {MIN_YEAR}; the content currency is not good enough to promote this exam')
    topics = {t['id']: t for t in meta['topics']}
    questions, seen = [], set()
    for qf in meta['questionFiles']:
        with open(os.path.join(d, qf), encoding='utf-8') as f:
            for q in json.load(f):
                # same filter and distinctBy(id) as ExamParser.parse in the app
                if q.get('t') not in topics or len(q.get('o', [])) < 2 or q['id'] in seen:
                    continue
                seen.add(q['id'])
                questions.append(q)
    meta['_questions'] = questions
    meta['_topics_with_questions'] = len({q['t'] for q in questions})
    return meta


def free_preview(questions):
    n = len(questions)
    if n <= FREE_PREVIEW:
        return list(questions)
    return [questions[i * n // FREE_PREVIEW] for i in range(FREE_PREVIEW)]


def render_question_text(q):
    return ' '.join([q['q'], *q['o'], q.get('s', ''), q.get('l', ''), q.get('area', '')])


def pick_samples(meta):
    free = free_preview(meta['_questions'])
    chosen, used = [], set()
    for pos in SAMPLE_POSITIONS:
        # first candidate is the planned position; when its text contains a forbidden word, take the next unused free question
        for k in range(len(free)):
            i = (pos + k) % len(free)
            if i in used:
                continue
            if any(w.lower() in render_question_text(free[i]).lower() for w in FORBIDDEN):
                continue
            used.add(i)
            chosen.append(free[i])
            break
    if len(chosen) != 5:
        raise Refused(f'{meta["id"]}: could not find 5 usable sample questions')
    return chosen


def shuffled(exam_id, q):
    opts = list(enumerate(q['o']))  # index 0 is the correct one (file format rule)
    seed = int(hashlib.sha256(f'{exam_id}/{q["id"]}'.encode('utf-8')).hexdigest()[:12], 16)
    random.Random(seed).shuffle(opts)
    return opts


# ---------------------------------------------------------------- html parts

def badge_file():
    p = os.path.join(ROOT, 'img', 'google-play-badge.png')
    return '/img/google-play-badge.png' if os.path.isfile(p) else None


def play_url(medium):
    return f'https://play.google.com/store/apps/details?id={PKG}&amp;referrer=utm_source%3Dwebsite%26utm_medium%3D{medium}'


def play_button(medium, lazy=False):
    href = play_url(medium)
    f = badge_file()
    if f:
        lz = ' loading="lazy"' if lazy else ''
        return (f'<a class="play-badge" href="{href}" rel="noopener" aria-label="Get it on Google Play: Prep 4 Cert">'
                f'<img src="{f}" alt="Get it on Google Play" width="646" height="250" style="width:200px;height:auto"{lz}></a>')
    return f'<a class="play-text" href="{href}" rel="noopener" aria-label="Get it on Google Play: Prep 4 Cert">Get it on Google Play</a>'


def ld(obj):
    return '<script type="application/ld+json">\n' + json.dumps(obj, ensure_ascii=False, indent=2) + '\n</script>'


def faq_ld(faq):
    return {'@type': 'FAQPage', 'mainEntity': [
        {'@type': 'Question', 'name': q, 'acceptedAnswer': {'@type': 'Answer', 'text': a}} for q, a in faq]}


def faq_html(faq):
    return '\n'.join(f'<details><summary>{esc(q)}</summary><p>{esc(a)}</p></details>' for q, a in faq)


def head(title, meta, path, jsonld, og_title=None):
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{attr(meta)}">
<link rel="canonical" href="{HOST}{path}">
<meta name="theme-color" content="#0f1a1c">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Prep 4 Cert">
<meta property="og:title" content="{attr(og_title or title)}">
<meta property="og:description" content="{attr(meta)}">
<meta property="og:url" content="{HOST}{path}">
<meta property="og:locale" content="en_US">
<meta property="og:image" content="{HOST}/img/og.jpg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Prep 4 Cert, Microsoft exam practice questions, not an exam dump">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{attr(og_title or title)}">
<meta name="twitter:description" content="{attr(meta)}">
<meta name="twitter:image" content="{HOST}/img/og.jpg">
<link rel="icon" href="/img/icon.png">
<link rel="apple-touch-icon" href="/img/icon.png">
<link rel="stylesheet" href="/exams/exam.css">
{jsonld}
<script defer src="https://overwatch.kalmarium.com/h.js" data-app="prep4cert"></script>
</head>
'''


def site_header():
    return ('<header class="top"><div class="wrap"><a class="brand" href="/"><img src="/img/icon.png" width="44" height="44" alt="Prep 4 Cert app icon"> Prep 4 Cert</a>'
            '<a class="byline" href="https://apps.kalmarium.com/?utm_source=prep4cert&amp;utm_medium=byline">By Kalmarium Services</a></div></header>\n')


def site_footer(play_medium):
    lis = ['    <li><a href="https://apps.kalmarium.com/?utm_source=prep4cert&amp;utm_medium=footer">All Kalmarium apps</a></li>']
    for _id, host, name, desc in SISTERS:
        lis.append(f'    <li><a href="https://{host}/?utm_source=prep4cert&amp;utm_medium=footer&amp;utm_campaign=sister">{esc(name)}: {esc(desc)}</a></li>')
    return ('<footer><div class="wrap">\n'
            '  <p><a href="/privacy-policy.html">Privacy policy</a> - Support: <a href="mailto:kalmariumservices@gmail.com">kalmariumservices@gmail.com</a></p>\n'
            '  <strong>More from Kalmarium Services</strong>\n  <ul>\n' + '\n'.join(lis) + '\n  </ul>\n'
            f'  <p>&copy; 2026 Kalmarium Services B.V., Almere, the Netherlands. {esc(DISCLAIMER)} {esc(TRADEMARK)}</p>\n'
            '</div></footer>\n</body>\n</html>\n')


CSS = """:root { --bg:#0f1a1c; --panel:#152326; --text:#e6efef; --muted:#9fb4b4; --line:#26393c; --accent:#3ed6b8; --link:#5fd4c4; --good:#1d4a3f; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:17px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
a { color:var(--link); overflow-wrap:anywhere; }
.wrap { max-width:860px; margin:0 auto; padding:0 16px; }
header.top { border-bottom:1px solid var(--line); padding:14px 0; }
header.top .wrap { display:flex; align-items:center; gap:14px; flex-wrap:wrap; }
.brand { display:flex; align-items:center; gap:12px; color:var(--accent); font-weight:700; letter-spacing:.14em; text-transform:uppercase; font-size:.85rem; text-decoration:none; }
.brand img { width:44px; height:44px; border-radius:10px; }
.byline { color:var(--muted); font-size:.85rem; }
h1 { font-size:clamp(1.7rem,5.5vw,2.5rem); line-height:1.2; margin:22px 0 12px; }
h2 { font-size:1.4rem; line-height:1.25; margin:38px 0 12px; }
h3 { font-size:1.05rem; margin:0 0 8px; }
.crumbs { color:var(--muted); font-size:.92rem; margin:18px 0 0; }
.lead { font-size:1.12rem; }
.meta-line { display:inline-block; background:var(--panel); border:1px solid var(--line); border-radius:999px; padding:4px 14px; font-size:.92rem; color:var(--muted); }
table { border-collapse:collapse; width:100%; max-width:640px; }
td, th { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); }
article.q { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:16px 18px; margin:16px 0; }
article.q p { margin:.4em 0; }
ol.opts { list-style:upper-alpha; padding-left:1.6em; margin:.6em 0; }
ol.opts li { margin:.3em 0; padding:2px 6px; border-radius:6px; }
ol.opts li.ok { background:var(--good); border:1px solid var(--accent); }
.tag { color:var(--accent); font-weight:700; font-size:.85rem; }
.ex { color:var(--text); }
.ex b { color:var(--accent); }
details { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:10px 16px; margin:10px 0; }
summary { cursor:pointer; font-weight:600; }
.cta { margin:26px 0 8px; }
.play-badge { display:inline-block; line-height:0; }
.play-text { display:inline-block; background:var(--accent); color:#06231d; font-weight:700; text-decoration:none; padding:12px 22px; border-radius:10px; min-height:44px; }
.note { color:var(--muted); font-size:.92rem; }
ul.links { padding-left:20px; }
ul.links li { margin:.25em 0; }
ul.codes { padding-left:20px; columns:1; }
.disc { color:var(--muted); font-size:.92rem; border-top:1px solid var(--line); margin-top:30px; padding-top:14px; }
footer { color:var(--muted); font-size:.92rem; border-top:1px solid var(--line); margin-top:36px; padding:20px 0 48px; }
footer ul { list-style:none; padding:0; margin:6px 0 16px; display:grid; gap:4px; }
@media (min-width:700px) { ul.codes { columns:2; } }
"""


# ---------------------------------------------------------------- pages

def exam_page(meta, all_metas):
    code = meta['code']
    slug = meta['id']
    path = f'/exams/{slug}/'
    qs = meta['_questions']
    n, t = len(qs), meta['_topics_with_questions']
    title = f'{code} Practice Questions with Explanations - Prep 4 Cert'
    description = (f'Original {code} practice questions: {n} questions in {t} topics, each with a short and long explanation. '
                   f'{FREE_PREVIEW} are free in the Android app.')
    h1 = f'{code} practice questions: {meta["title"]}'
    samples = pick_samples(meta)
    topic_name = {x['id']: x['short'] if x.get('short') else x['name'] for x in meta['topics']}

    faq = [
        (f'Are these the real {code} exam questions?',
         'No. Every question is original, written from the official skills outline, and nothing is copied from a real exam. '
         "Use the questions together with Microsoft Learn and Microsoft's own free practice assessment."),
        (f'How many {code} questions are free?',
         f'The Android app is free to install and every exam has a free preview of {FREE_PREVIEW} questions. '
         f'The full {code} bank has {n} questions in {t} topics and is a one-time purchase with no subscription.'),
        (f'How current are the {code} questions?',
         f'They follow the skills outline dated in the line near the top of this page: {meta["curriculumDate"]}. '
         'Microsoft updates skills outlines from time to time, so check the official study guide for the latest version.'),
    ]

    dom_rows = ''.join(f'<tr><td>{esc(d["name"])}</td><td>{esc(d.get("weight", ""))}</td></tr>\n' for d in meta['domains'])
    qhtml = ''
    for i, q in enumerate(samples, 1):
        opts = shuffled(slug, q)
        letters = 'ABCDEFGH'
        tag = ' <span class="tag">(correct answer)</span>'
        li = ''.join('<li%s>%s%s</li>\n' % (' class="ok"' if idx == 0 else '', esc(text), tag if idx == 0 else '')
                     for idx, text in opts)
        correct_letter = letters[[idx for idx, _ in opts].index(0)]
        qhtml += (f'<article class="q">\n<h3>Sample question {i} <span class="note">({esc(topic_name[q["t"]])})</span></h3>\n'
                  f'<p>{esc(q["q"])}</p>\n<ol class="opts">\n{li}</ol>\n'
                  f'<p class="ex"><b>Correct answer: {correct_letter}.</b> {esc(q.get("s", ""))}</p>\n'
                  f'<p class="ex"><b>In more detail:</b> {esc(q.get("l", ""))}</p>\n</article>\n')
    s1 = samples[0]
    study = (f'<p>When you answer a question wrongly, the app shows a "Study next" pointer: the exact area to revisit, with a link to the matching '
             f'Microsoft Learn page. For sample question 1 above it would read: <strong>{esc(s1.get("area", ""))}</strong>, with the Microsoft Learn page '
             f'<a href="{attr(s1.get("u") or meta["studyGuideUrl"])}" rel="noopener">{esc(s1.get("u") or meta["studyGuideUrl"])}</a>.</p>')

    order = [m['id'] for m in all_metas]
    sibs = []
    if slug in order:
        k = order.index(slug)
        sibs = [all_metas[(k + j) % len(all_metas)] for j in (1, 2, 3)]
    else:
        sibs = [m for m in all_metas if m['id'] != slug][:3]
    sib_html = ''.join(f'<li><a href="/exams/{m["id"]}/">{esc(m["code"])}: {esc(m["title"])}</a></li>' for m in sibs)

    graph = [
        {'@type': 'LearningResource', '@id': HOST + path + '#resource', 'name': h1, 'url': HOST + path,
         'description': meta['summary'], 'about': {'@type': 'Thing', 'name': code}, 'educationalLevel': meta.get('level', ''),
         'inLanguage': 'en', 'provider': {'@id': 'https://apps.kalmarium.com/#org'}},
        {'@type': 'BreadcrumbList', 'itemListElement': [
            {'@type': 'ListItem', 'position': 1, 'name': 'Home', 'item': HOST + '/'},
            {'@type': 'ListItem', 'position': 2, 'name': 'Exams', 'item': HOST + '/exams/'},
            {'@type': 'ListItem', 'position': 3, 'name': code, 'item': HOST + path}]},
        faq_ld(faq),
    ]
    jl = ld({'@context': 'https://schema.org', '@graph': graph})
    body = f'''<body>
{site_header()}<main class="wrap">
<p class="crumbs"><a href="/">Home</a> &gt; <a href="/exams/">Exams</a> &gt; {esc(code)}</p>
<h1>{esc(h1)}</h1>
<p class="lead">{esc(meta['summary'])}</p>
<p><span class="meta-line">{esc(meta['curriculumDate'])}</span> <span class="meta-line">Level: {esc(meta.get('level', ''))}</span></p>

<h2>What the exam measures</h2>
<table>
<tr><th>Skill area (from the official skills outline)</th><th>Weight</th></tr>
{dom_rows}</table>
<p>Official study guide: <a href="{attr(meta['studyGuideUrl'])}" rel="noopener">{esc(code)} study guide on Microsoft Learn</a>.</p>

<h2>Five sample questions with answers</h2>
<p>These come from the free preview of the {esc(code)} bank in the Android app. Each question in the app has a short and a long explanation, like the ones below.</p>
{qhtml}
<h2>Study next: what to revisit after a mistake</h2>
{study}

<div class="cta">{play_button('exam-' + slug)}</div>
<p class="note">The free preview has {FREE_PREVIEW} {esc(code)} questions. Free to install, Android 8.0 or newer.</p>

<h2>Questions about {esc(code)} practice</h2>
{faq_html(faq)}

<h2>More exams</h2>
<ul class="links">
<li><a href="/exams/">All Microsoft exams in Prep 4 Cert</a></li>
{sib_html}
</ul>
<p class="disc">{esc(DISCLAIMER)}</p>
</main>
{site_footer('exam-' + slug)}'''
    return head(title, description, path, jl) + body, title, description


def hub_page(metas, all_codes):
    path = '/exams/'
    title = 'Microsoft Exam Practice Questions by Exam Code - Prep 4 Cert'
    description = ('Practice questions with explanations for Microsoft exams, by exam code: AZ-900, SC-900, PL-300, DP-900, AI-103 and more. '
                   'Five free sample questions per exam.')
    by_code = {m['code']: m for m in metas}
    all_titles = {}
    for c in all_codes:
        eid = c.lower()
        with open(os.path.join(SRC, eid, 'exam.json'), encoding='utf-8') as f:
            all_titles[c] = json.load(f)['title']
    groups = ''
    for name, codes in GROUPS:
        items = ''
        for c in codes:
            if c in by_code:
                items += f'<li><a href="/exams/{c.lower()}/">{esc(c)}</a>: {esc(all_titles[c])}</li>\n'
            else:
                items += f'<li>{esc(c)}: {esc(all_titles[c])}</li>\n'
        groups += f'<h3>{esc(name)}</h3>\n<ul class="codes">\n{items}</ul>\n'
    item_list = {'@type': 'ItemList', 'name': 'Microsoft exam practice question pages', 'itemListElement': [
        {'@type': 'ListItem', 'position': i, 'name': f'{m["code"]} practice questions', 'url': f'{HOST}/exams/{m["id"]}/'}
        for i, m in enumerate(metas, 1)]}
    crumb = {'@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': 1, 'name': 'Home', 'item': HOST + '/'},
        {'@type': 'ListItem', 'position': 2, 'name': 'Exams', 'item': HOST + path}]}
    jl = ld({'@context': 'https://schema.org', '@graph': [item_list, crumb]})
    body = f'''<body>
{site_header()}<main class="wrap">
<p class="crumbs"><a href="/">Home</a> &gt; Exams</p>
<h1>Microsoft exam practice questions by exam code</h1>
<p class="lead">Prep 4 Cert has original practice questions for {len(all_codes)} Microsoft exams. The exams below with a link have their own page with five free sample questions, answers and explanations from the app. Read <a href="/not-an-exam-dump.html">how the questions are written</a>.</p>
{groups}
<p class="note">Every exam in the Android app has a free preview of {FREE_PREVIEW} questions. A full question bank is a one-time purchase with no subscription.</p>
<div class="cta">{play_button('exams')}</div>
<p class="disc">{esc(DISCLAIMER)}</p>
</main>
{site_footer('exams')}'''
    return head(title, description, path, jl) + body, title, description


def dump_page():
    path = '/not-an-exam-dump.html'
    title = 'Not an Exam Dump: How Prep 4 Cert Questions Are Written'
    description = ('Every Prep 4 Cert question is written from the official skills outline, drafted with AI help and reviewed by a Microsoft Certified Trainer. '
                   'Nothing is copied.')
    crumb = {'@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': 1, 'name': 'Home', 'item': HOST + '/'},
        {'@type': 'ListItem', 'position': 2, 'name': 'Not an exam dump', 'item': HOST + path}]}
    jl = ld({'@context': 'https://schema.org', '@graph': [crumb]})
    body = f'''<body>
{site_header()}<main class="wrap">
<p class="crumbs"><a href="/">Home</a> &gt; Not an exam dump</p>
<h1>Practice questions, not an exam dump</h1>
<p class="lead">Prep 4 Cert is built to teach the subject of a Microsoft exam. It does not contain, and does not try to reproduce, the questions of the real exam.</p>

<h2>How the questions are written</h2>
<ul class="links">
<li>Every question is written fresh from the official skills outline of the exam. Nothing is copied from a real exam, and you will not see these exact questions on exam day.</li>
<li>Questions are drafted with AI assistance, checked against Microsoft's official documentation and reviewed by the author, a Microsoft Certified Trainer (MCT) with 25 years in technology.</li>
<li>The goal is to learn the subject, not to memorize answers. Each answer has a short and a long explanation, including why the tempting wrong options are wrong, and a "Study next" pointer to the exact topic and the official Microsoft Learn page.</li>
<li>The skills outline date of each exam is shown on its page, so you can see which version of the outline the questions follow.</li>
</ul>

<h2>What practice questions cannot do</h2>
<p>No honest practice product can tell you what will be on your exam, and Prep 4 Cert does not try. Use it to find the topics you still need to study, then go back to the official material.</p>

<h2>Use Microsoft's own free practice assessments as well</h2>
<p>Microsoft publishes free practice assessments for many of its certification exams. They are made by Microsoft and are a good second opinion on how ready you are. See <a href="https://learn.microsoft.com/en-us/credentials/certifications/practice-assessments-for-microsoft-certifications" rel="noopener">Practice Assessments for Microsoft Certifications</a> on Microsoft Learn, and the study guide of your exam for the official skills outline.</p>

<h2>Exam rules are Microsoft's to define</h2>
<p>Using leaked exam content to prepare can put a certification at risk. Read Microsoft's current rules on its page <a href="https://learn.microsoft.com/en-us/credentials/support/exam-and-assessment-lab-security-policies" rel="noopener">Exam and assessment security policies</a> rather than relying on a summary here.</p>

<h2>Try it</h2>
<p>Every exam has a free preview of {FREE_PREVIEW} questions in the Android app, and the <a href="/exams/">exam pages</a> show five of them with answers and explanations.</p>
<div class="cta">{play_button('not-an-exam-dump')}</div>
<p class="disc">{esc(DISCLAIMER)}</p>
</main>
{site_footer('not-an-exam-dump')}'''
    return head(title, description, path, jl) + body, title, description


def sitemap(metas):
    urls = ['/', '/privacy-policy.html', '/exams/'] + [f'/exams/{m["id"]}/' for m in metas] + ['/not-an-exam-dump.html']
    s = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u in urls:
        s += f'  <url><loc>{HOST}{u}</loc><lastmod>{LASTMOD}</lastmod></url>\n'
    return s + '</urlset>\n'


def write(rel, text):
    p = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def main(argv):
    full = not argv
    ids = argv or EXAMS
    try:
        metas = [load_exam(i) for i in ids]
    except Refused as e:
        print('REFUSED:', e, file=sys.stderr)
        return 2
    codes = []
    for _, cs in GROUPS:
        codes += cs
    on_disk = sorted(d.upper() for d in os.listdir(SRC) if not d.startswith('int-') and os.path.isfile(os.path.join(SRC, d, 'exam.json')))
    if full and sorted(codes) != on_disk:
        print('WARNING: family list and exam folders differ:', sorted(set(codes) ^ set(on_disk)), file=sys.stderr)
    write('exams/exam.css', CSS)
    for m in metas:
        page, title, desc = exam_page(m, metas)
        assert len(title) == 57, title
        for w in FORBIDDEN:
            assert w.lower() not in page.lower(), (m['id'], w)
        write(f'exams/{m["id"]}/index.html', page)
        print(f'{m["code"]}: {len(m["_questions"])} questions, {m["_topics_with_questions"]} topics (exam.json lists {len(m["topics"])}), meta {len(desc)} chars')
    if full:
        write('exams/index.html', hub_page(metas, codes)[0])
        write('not-an-exam-dump.html', dump_page()[0])
        write('sitemap.xml', sitemap(metas))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
