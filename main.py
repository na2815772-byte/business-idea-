"""Explore AI: one-file business & cross-category synthesis assistant (stdlib only).
Run: python main.py   |  Render start command: python main.py
Optional local model: install llama-cpp-python and set MODEL_PATH=/path/model.gguf
"""
import ast, difflib, json, math, mimetypes, operator, os, re, secrets, sqlite3, threading, time, unicodedata
from collections import Counter, defaultdict, deque
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", "explore.db")
FRAME_PARENT = os.getenv("FRAME_PARENT", "")
EXPLORE_HTML_FILES = ("exploreai.html", "explore-ai.html")
HOME_HTML_FILES = ("index.html", "homepage.html", "exploreai.html", "explore-ai.html")
STATIC_EXTS = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "application/javascript",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain",
}
nfc = lambda t: unicodedata.normalize("NFC", t)
has = lambda rx, t: re.search(nfc(rx), t)
BN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def safe_json(raw, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


# ---------------- 1. Knowledge ----------------

DATA_FILES = ("data_business.txt", "data_education_tech.txt", "data_science.txt",
              "data_life.txt", "data_farming.txt")


def data_error(message):
    raise SystemExit("[ডেটা ত্রুটি] " + message)


def load_data():
    """পাঁচটি বাধ্যতামূলক ফাইল একসঙ্গে লোড করে একটি সমন্বিত Knowledge Base বানায়।"""
    missing = [f for f in DATA_FILES if not os.path.isfile(os.path.join(BASE_DIR, f))]
    if missing:
        data_error(f"অনুপস্থিত ফাইল: {', '.join(missing)}\n"
                   f"যুক্ত করার উপায়: ফাইলগুলো হুবহু এই নামে এখানে রাখুন: {BASE_DIR}\n"
                   f"Render হলে: git add {' '.join(missing)} && git commit -m \"add data\" && git push")
    categories, qa, seen, problems = {}, [], set(), []
    print("[Knowledge Base] লোড শুরু...", flush=True)
    for fname in DATA_FILES:
        try:
            with open(os.path.join(BASE_DIR, fname), encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
        except (OSError, UnicodeDecodeError) as e:
            data_error(f"{fname} পড়া যায়নি ({e})। ফাইলটি UTF-8 হিসেবে সেভ করুন।")
        current, names = None, set()
        count = Counter()
        for no, line in enumerate(lines, 1):
            line = line.strip()
            if line.startswith("## "):
                parts = [x.strip() for x in line[3:].split("|", 2)]
                if len(parts) != 3 or not parts[0]:
                    data_error(f"{fname}, লাইন {no}: ফরম্যাট হবে '## নাম | শিরোনাম | কীওয়ার্ড'")
                name, label, keys = parts
                names.add(name)
                if name in categories:  # একই ক্যাটাগরি আবার এলে মুছে না দিয়ে জুড়ে দেয়
                    old = categories[name]
                    merged = " ".join(dict.fromkeys((old[1] + " " + keys).split()))
                    categories[name] = (old[0], merged, old[2], old[3])
                else:
                    categories[name] = (label, keys, [], [])
                current = categories[name]
            elif line.startswith(("F:", "P:")):
                value = line[2:].strip()
                if not current or not value:
                    problems.append(f"{fname}:{no}")
                    continue
                target = current[2] if line[0] == "F" else current[3]
                if value in target:
                    count["dup"] += 1
                else:
                    target.append(value)
                    count[line[0]] += 1
            elif line.startswith("Q:"):
                value = line[2:].strip()
                parts = value.split("|")
                if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
                    problems.append(f"{fname}:{no}")
                elif value in seen:
                    count["dup"] += 1
                else:
                    seen.add(value)
                    qa.append(value)
                    count["Q"] += 1
        total = count["F"] + count["P"] + count["Q"]
        if not total:
            data_error(f"{fname}-এ কোনো বৈধ F:, P: বা Q: এন্ট্রি নেই।")
        print(f"  ✔ {fname}: {total} এন্ট্রি (F={count['F']}, P={count['P']}, Q={count['Q']}), "
              f"{len(names)} ক্যাটাগরি, ডুপ্লিকেট বাদ {count['dup']}", flush=True)
    if not any(c[2] for c in categories.values()):
        data_error("কোনো ক্যাটাগরিতে F: তথ্য নেই।")
    if problems:
        print(f"  ⚠ {len(problems)}টি লাইন বাদ গেছে (ফাইল:লাইন): {', '.join(problems[:10])}", flush=True)
    facts = sum(len(c[2]) for c in categories.values())
    topics = sum(len(c[3]) for c in categories.values())
    print(f"[Knowledge Base] প্রস্তুত: {len(DATA_FILES)}/{len(DATA_FILES)} ফাইল, "
          f"{len(categories)} ক্যাটাগরি, F={facts}, P={topics}, Q={len(qa)}", flush=True)
    return categories, "\n".join(qa)


CATEGORIES, DATA_QA = load_data()

RULES = [
    ("sales", [r"বিক্রি|বিক্রয়|সেল|sales", r"কম|নেই|হচ্ছে না|হয় না|low|drop"],
     "বিক্রি কমলে ধাপে ধাপে দেখুন:\n১. ক্রেতা কম আসছে? তাহলে প্রচার বা অবস্থান দেখুন।\n২. আসছে কিন্তু কিনছে না? দাম, মান বা পণ্যের বৈচিত্র্য দেখুন।\n৩. পুরনো ক্রেতা ফিরছে না? সেবা বা অভিযোগ দেখুন।",
     "আপনার ক্ষেত্রে এই তিনটির কোনটি ঘটছে?"),
    ("finance", [r"লাভ|টাকা|ক্যাশ|profit|cash", r"থাকে না|থাকছে না|টান|আটকে"],
     "বিক্রি হলেও টাকা না থাকার সাধারণ কারণ: বাকি আদায় না হওয়া, বেশি স্টক, ব্যবসার টাকা সংসারে খরচ, অথবা অলক্ষ্য ছোট খরচ। এক সপ্তাহ প্রতিটি টাকার আসা-যাওয়া লিখলে কারণটি ধরা পড়বে।",
     "বাকিতে আপনার কত টাকা পড়ে আছে?"),
    ("customer", [r"ক্রেতা|কাস্টমার|গ্রাহক|customer", r"রাগ|অভিযোগ|খারাপ|ফেরত|angry|complain"],
     "আগে তর্ক না করে পুরো কথা শুনুন, অসুবিধার জন্য দুঃখ প্রকাশ করুন, তারপর বদল, ফেরত বা মেরামতের মধ্যে কী করবেন এবং কবে করবেন তা পরিষ্কার বলুন।",
     "অভিযোগটি কী নিয়ে?"),
    ("", [r"পড়া|পড়তে|পড়াশোনা|study", r"মনে থাকে না|মন বসে না|মনোযোগ|ভুলে"],
     "২৫ মিনিট ফোন দূরে রেখে পড়ুন, ৫ মিনিট বিরতি নিন। পড়া শেষে বই বন্ধ করে নিজের ভাষায় বলুন বা লিখুন, আর পরদিন ও এক সপ্তাহ পরে আবার ঝালাই করুন।",
     "কোন বিষয়ে সবচেয়ে বেশি সমস্যা হয়?"),
    ("", [r"চাকরি|ইন্টারভিউ|job|interview"],
     "প্রথমে কোন ধরনের কাজ চান তা ঠিক করুন, সেই কাজের বিজ্ঞপ্তিতে চাওয়া দক্ষতাগুলো মিলিয়ে দেখুন, সিভি সেই অনুযায়ী সাজান এবং নিজের পরিচয় ও অভিজ্ঞতা জোরে বলে অনুশীলন করুন।",
     "আপনি কোন ধরনের কাজ খুঁজছেন?"),
    ("", [r"দুশ্চিন্তা|টেনশন|হতাশ|মন খারাপ|ভালো লাগছে না|stress"],
     "শুনে খারাপ লাগল। কোন বিষয়টা সবচেয়ে ভাবাচ্ছে তা বললে একসঙ্গে ছোট ছোট ভাগে দেখতে পারি। কষ্টটা অনেক দিন থাকলে বা অসহ্য লাগলে বিশ্বস্ত কাউকে বা একজন চিকিৎসককে জানান।",
     "কী নিয়ে সবচেয়ে বেশি চিন্তা হচ্ছে?"),
]

CRISIS = r"আত্মহত্যা|মরে যেতে|মরতে চাই|বাঁচতে (চাই না|ইচ্ছে করে না|ইচ্ছা করে না)|suicide|kill myself"
CRISIS_REPLY = ("আপনি এত কষ্টে আছেন জেনে আমি চিন্তিত। আপনি নিরাপদ থাকুন, এটাই এখন সবচেয়ে জরুরি। "
                "এখনই বিশ্বস্ত কাউকে ফোন করুন বা কাছে ডাকুন, একা থাকবেন না। "
                "তাৎক্ষণিক বিপদে বাংলাদেশে ৯৯৯, ভারতে ১১২ নম্বরে কল করুন।")

FIELDS = {"income": (r"আয়|বিক্রি|বিক্রয়|sales|income|revenue", "মাসিক বিক্রি/আয়"),
          "expense": (r"খরচ|ব্যয়|expenses?|cost", "মাসিক খরচ"),
          "capital": (r"পুঁজি|মূলধন|বাজেট|capital|budget", "পুঁজি"),
          "savings": (r"জমা|সঞ্চয়|savings?|saved", "জমার পরিমাণ"),
          "debt": (r"ঋণ|লোন|কিস্তি|loan|debt", "ঋণ/কিস্তি")}
EXPENSE_ITEMS = {"ভাড়া": r"ভাড়া|rent", "বেতন": r"বেতন|salary", "কাঁচামাল": r"কাঁচামাল|material",
                 "বিদ্যুৎ বিল": r"বিদ্যুৎ|কারেন্ট বিল|electric", "যাতায়াত": r"যাতায়াত|পরিবহন|transport"}
FIELD_Q = {k: nfc(f"আপনার {FIELDS[k][1]} কত?") for k in FIELDS}
STOP = set(nfc("আমি আমার আপনি কি কী কেন কিভাবে কীভাবে করব করবো করে করা করতে করি পারি পারেন চাই হবে না এবং the a an is are i my how what why to do of").split())

# ---------------- 2. Language foundation ----------------

LEXICON = {
    "ব্যক্তি": "আমি তুমি আপনি আমরা তোমরা আপনারা তারা সে তিনি আমার তোমার আপনার আমাদের তাদের তার",
    "স্থান": "এখানে সেখানে ওখানে কোথায় বাইরে ভিতরে সামনে পেছনে উপরে নিচে পাশে বাড়ি বাজার স্কুল কলেজ অফিস দোকান অনলাইন গ্রাম শহর",
    "সময়": "এখন আজ কাল আগামীকাল গতকাল সকাল দুপুর বিকেল সন্ধ্যা রাত প্রতিদিন পরে আগে এখনই সবসময় কখন সপ্তাহ মাস বছর",
    "প্রশ্ন": "কী কেন কীভাবে কোথায় কখন কে কার কাকে কোনটি কত কেমন",
    "সম্পর্ক": "এবং অথবা কিন্তু কারণ তাই যদি তাহলে সঙ্গে জন্য থেকে পর্যন্ত দিয়ে ছাড়া নিয়ে",
    "অনুভূতি": "ভালো খারাপ খুশি দুঃখ ভয় চিন্তা সমস্যা ইচ্ছা প্রয়োজন পছন্দ অপছন্দ ব্যস্ত ক্লান্ত",
    "পরিমাণ": "শূন্য এক দুই তিন চার পাঁচ দশ শত হাজার লাখ কোটি টাকা শতাংশ বেশি কম সমান অর্ধেক সম্পূর্ণ কয়েকটি অনেক অল্প",
    "বস্তু": "ভাত পানি খাবার বই পোশাক কাপড় জুতা পণ্য সেবা ব্যবসা গ্রাহক মোবাইল ভাষা ইংরেজি বাংলা গণিত কাজ চাকরি কলম পাতা গাছ",
    "নির্দেশ": "না নয় নি নেই অবশ্যই উচিত নিষেধ",
}
VERBS = {
    "খাওয়া": "খাই খাও খায় খাচ্ছি খাচ্ছ খাচ্ছে খাব খাবে খেয়েছি খেতে খেলাম",
    "যাওয়া": "যাই যাও যায় যাচ্ছি যাচ্ছ যাচ্ছে যাব যাবে গিয়েছি গিয়েছিলাম গেলাম যেতে",
    "আসা": "আসি আসো আসে আসছি আসছ আসছে আসব আসবে এসেছি এসেছিলাম আসতে",
    "করা": "করি করো করে করছি করছ করছে করব করবে করেছি করলাম করতে",
    "বলা": "বলি বলো বলে বলছি বলছে বলব বলবে বলেছি বলতে",
    "দেখা": "দেখি দেখো দেখে দেখছি দেখছে দেখব দেখবে দেখেছি দেখতে",
    "নেওয়া": "নিই নাও নেয় নিচ্ছি নিচ্ছে নেব নেবে নিয়েছি নিতে",
    "দেওয়া": "দিই দাও দেয় দিচ্ছি দিচ্ছে দেব দেবে দিয়েছি দিতে",
    "পড়া": "পড়ি পড়ো পড়ে পড়ছি পড়ছে পড়ব পড়বে পড়েছি পড়তে",
    "লেখা": "লিখি লেখো লেখে লিখছি লিখছে লিখব লিখবে লিখেছি লিখতে",
    "শেখা": "শিখি শেখো শেখে শিখছি শিখছে শিখব শিখবে শিখেছি শিখতে",
    "থাকা": "থাকি থাকো থাকে থাকছি থাকব থাকবে থেকেছি থাকতে",
    "চাওয়া": "চাই চাও চায় চাইছি চাইব চাইবে চেয়েছি চাইতে",
    "পারা": "পারি পারো পারে পারছি পারব পারবে পেরেছি পারতে",
    "কেনা": "কিনি কেনে কিনছি কিনব কিনবে কিনেছি কিনতে",
    "বেচা": "বেচি বেচে বেচছি বেচব বেচবে বেচেছি বেচতে",
}
COLLOQUIAL = {"কিভাবে": "কীভাবে", "কেমনে": "কীভাবে", "কই": "কোথায়", "ক্যান": "কেন", "করুম": "করব",
              "করবো": "করব", "যামু": "যাব", "যাবো": "যাব", "খামু": "খাব", "শিখবো": "শিখব", "এহন": "এখন", "বিজনেস": "ব্যবসা"}
WORDS = {w: cat for cat, ws in LEXICON.items() for w in nfc(ws).split()}
FORMS = {f: nfc(v) for v, fs in VERBS.items() for f in nfc(fs).split()}
SLANG = {nfc(a): nfc(b) for a, b in COLLOQUIAL.items()}
SUFFIXES = nfc("গুলো দের ের টা টি তে কে য় র ে").split()


def analyse_language(text):
    info, fixed, verbs = defaultdict(list), [], []
    raw = re.findall(r"[\u0980-\u09ff]+|[a-z]+", text.lower())
    for i, original in enumerate(raw):
        w = SLANG.get(original, original)
        if w not in WORDS and w not in FORMS:
            root = next((w[:-len(x)] for x in SUFFIXES if w.endswith(x) and w[:-len(x)] in WORDS), None)
            if root:
                info[WORDS[root]].append(root)
                fixed += [w, root]
                continue
            if len(w) >= 5:
                near = difflib.get_close_matches(w, list(WORDS) + list(FORMS), 1, 0.88)
                w = near[0] if near else w
        fixed.append(w)
        if w in FORMS:
            if w.endswith("তে"):
                tense = "উদ্দেশ্য"
            elif w.endswith("লাম"):
                tense = "অতীত"
            elif "েছ" in w:
                tense = "সম্পন্ন"
            elif w.endswith(("ছি", "ছে", "ছ")):
                tense = "চলমান"
            elif w.endswith(("ব", "বে")):
                tense = "ভবিষ্যৎ"
            else:
                tense = "বর্তমান"
            negative = (i + 1 < len(raw) and raw[i + 1] in ("না", "নি", "নাই")) or (i > 0 and raw[i - 1] in ("না", "নাই"))
            verbs.append((FORMS[w], tense, negative, w))
        elif w in WORDS:
            info[WORDS[w]].append(w)
    notes = [f"{k}: {', '.join(v)}" for k, v in info.items()]
    notes += [f"ক্রিয়া: {f} → {v} ({t}{', না-বোধক' if n else ''})" for v, t, n, f in verbs]
    return fixed, info, verbs, notes


def intent_of(text):
    rules = [("greeting", r"^\s*(hi|hello|hey|হাই|হ্যালো|আসসালামু|সালাম|নমস্কার)(?![a-z\u0980-\u09ff])"),
             ("thanks", r"ধন্যবাদ|thank"),
             ("diagnose", r"কেন|why|সমস্যা|কমে|হচ্ছে না"),
             ("status", r"(লাভ|ক্ষতি|লোকসান|profit|loss).*(হচ্ছে|কত|নাকি|am i|\?)"),
             ("howto", r"কিভাবে|কীভাবে|কেমনে|how|উপায়")]
    return next((name for name, rx in rules if has(rx, text.lower())), "general")


def is_question(text, info):
    return "?" in text or bool(info["প্রশ্ন"]) or bool(has(r"(^|\s)কি($|\s|[?।])", text))


def understand_statement(text, info, verbs):
    if is_question(text, info) or not verbs or not set(info["ব্যক্তি"]) & {"আমি", "আমরা"}:
        return None, None
    who = "আপনারা" if "আমরা" in info["ব্যক্তি"] else "আপনি"
    said = re.sub(r"^\s*(আমি|আমরা)\s+", "", text.strip(" ।.!"))
    verb = next((v for v, t, _, _ in verbs if t == "উদ্দেশ্য"), verbs[-1][0])
    ask = {nfc("পড়া"): "কী বিষয়ে পড়বেন?",
           nfc("শেখা"): "কোন বিষয়টি শিখতে চান?",
           nfc("যাওয়া"): "সেখানে কী কাজে যাচ্ছেন?",
           nfc("খাওয়া"): "কী খাচ্ছেন বা খেতে চান?"}.get(verb, "এ বিষয়ে কোনো সাহায্য লাগবে?")
    return f"বুঝলাম, {who} বলছেন: “{said}”।", ask


def business_slots(text, words, info, intent, profile, pending):
    talking = "ব্যবসা" in words or pending in ("type", "channel")
    if not talking or intent in ("greeting", "thanks", "diagnose", "status"):
        return False, None, None
    changed = False
    product = next((p for p in nfc("পোশাক কাপড় খাবার জুতা মোবাইল বই").split() if p in words), None)
    short = (pending == "type" and len(text.split()) <= 4 and not is_question(text, info)
             and not has(r"জানি না|না$|\d", text.translate(BN)))
    if product or short:
        profile["type"] = product or text.replace("ব্যবসা", "").strip(" ।.")
        changed = True
    online, shop = "অনলাইন" in text, "দোকান" in text
    if online != shop:
        profile["channel"] = "অনলাইন" if online else "দোকান"
        changed = True
    if "type" not in profile:
        return changed, "কী ধরনের ব্যবসা করতে চান?", "type"
    if "channel" not in profile:
        return changed, "অনলাইনে, নাকি দোকানে বিক্রি করতে চান?", "channel"
    return changed, None, None


# ---------------- 3. Direct skills ----------------

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def calc(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        return OPS[type(node.op)](calc(node.left), calc(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -calc(node.operand)
    raise ValueError("unsupported")


fmt = lambda x: f"{x:,.2f}".rstrip("0").rstrip(".")


def direct_answer(question):
    t = re.sub(r"(?<=\d),(?=\d)", "", question.translate(BN).lower())
    num = r"(\d+(?:\.\d+)?)"
    m = has(num + r"\s*(?:টাকা)?\s*(?:এর|of)?\s*" + num + r"\s*(?:%|শতাংশ|পার্সেন্ট)", t)
    if has(r"মার্জিন|margin", t):
        cost = has(r"(?:খরচ|কেনা|cost)\D{0,15}?" + num, t)
        rate = has(num + r"\s*(?:%|শতাংশ|পার্সেন্ট)", t)
        if cost and rate and float(rate[1]) < 100:
            c, r = float(cost[1]), float(rate[1])
            return f"বিক্রয়মূল্য = খরচ ÷ (১ − মার্জিন) = {fmt(c / (1 - r / 100))} টাকা (খরচ {fmt(c)}, বিক্রয়মূল্যের ওপর মার্জিন {fmt(r)}%)।"
    elif m:
        return f"{fmt(float(m[1]))} এর {fmt(float(m[2]))}% = {fmt(float(m[1]) * float(m[2]) / 100)}"
    expr = t.replace("×", "*").replace("÷", "/")
    expr = re.sub(nfc(r"(কত|হয়|=|\?|।)"), " ", nfc(expr)).strip()
    if (len(expr) <= 100 and re.fullmatch(r"[\d\s.+\-*/()]+", expr)
            and re.search(r"\d\s*\)*\s*[+\-*/]\s*\(*\s*\d", expr)):
        try:
            return f"{expr} = {fmt(calc(ast.parse(expr, mode='eval').body))}"
        except ZeroDivisionError:
            return "শূন্য দিয়ে ভাগ করা যায় না।"
        except (ValueError, SyntaxError, OverflowError):
            pass
    if has(r"(আজ|এখন).*(তারিখ|বার|কয়টা|সময় কত)|what.*(date|time)", t):
        now = datetime.now(timezone(timedelta(hours=6)))
        return f"বাংলাদেশ সময়: {now:%d-%m-%Y}, {now:%I:%M %p}।"
    if has(r"তুমি কে|আপনি কে|তোমার নাম|আপনার নাম|কী করতে পার|কি করতে পার|who are you", t):
        return "আমি Explore AI, একটি নিয়মভিত্তিক সহকারী। ব্যবসা, ভৌত/পদার্থবিজ্ঞান, সাধারণ জ্ঞান, গণিত, স্বাস্থ্য ও নীতি—সব ক্যাটাগরি মিলিয়ে উত্তর দিই।"
    return None


# ---------------- 4. Multi-category reasoning & cross-category synthesis ----------------

def tokens(text):
    words = re.findall(r"[\u0980-\u09ff]+|[a-z]+", nfc(text).lower())
    return [w for w in words if w not in STOP and len(w) > 1]


def similar(a, b):
    short, long = sorted((a, b), key=len)
    return a == b or (len(short) >= 3 and long.startswith(short))


def score_categories(words, previous):
    scores = {}
    for name, (_, keys, facts, _) in CATEGORIES.items():
        keyset, factset = nfc(keys).split(), set(tokens(" ".join(facts)))
        hits = sum(any(similar(w, k) for k in keyset) for w in words)
        extra = sum(any(similar(w, f) for f in factset) for w in words)
        if hits or extra:
            scores[name] = 3 * hits + extra
    if not scores and previous:
        for name in previous[:1]:
            if name in CATEGORIES:
                scores[name] = 0.5
    top = sorted(scores.items(), key=lambda x: -x[1])[:3]
    total = sum(s for _, s in top) or 1
    return [(n, s / total) for n, s in top]


def full_category_mix(words, previous):
    raw = {}
    for name, (_, keys, facts, _) in CATEGORIES.items():
        keyset, factset = nfc(keys).split(), set(tokens(" ".join(facts)))
        hits = sum(any(similar(w, k) for k in keyset) for w in words)
        extra = sum(any(similar(w, f) for f in factset) for w in words)
        prev_bonus = 0.35 if (previous and name in previous[:2]) else 0.0
        raw[name] = 0.25 + 3.0 * hits + 1.0 * extra + prev_bonus
    total = sum(raw.values()) or 1.0
    return sorted(((k, v / total) for k, v in raw.items()), key=lambda x: -x[1])


def retrieve(words, mix):
    docs = [(c, w, f, tokens(f)) for c, w in mix for f in CATEGORIES[c][2]]
    df = Counter(t for d in docs for t in set(d[3]))
    ranked = []
    for cat, weight, fact, ft in docs:
        match = sum(math.log(1 + len(docs) / df[f]) for f in set(ft) if any(similar(w, f) for w in words))
        ranked.append((weight * (1 + match), cat, fact))
    ranked.sort(reverse=True)
    picked, used = [], Counter()
    for _, cat, fact in ranked:
        if used[cat] < max(1, round(dict(mix)[cat] * 3)) and len(picked) < 4:
            picked.append(fact)
            used[cat] += 1
    return picked


# ---------------- 5. Profile & financial analysis ----------------

def parse_amounts(text, pending):
    t = re.sub(r"(?<=\d),(?=\d)", "", nfc(text).translate(BN).lower())
    num = r"(\d+(?:\.\d+)?)\s*(হাজার|লাখ|লক্ষ|কোটি|k\b|lakh)?"
    mult = {"হাজার": 1e3, "k": 1e3, "লাখ": 1e5, "লক্ষ": 1e5, "lakh": 1e5, "কোটি": 1e7}
    value = lambda m: float(m[1]) * mult.get(m[2], 1)
    found = {}
    for clause in re.split(r"[,;।?\n]| এবং | আর | and ", t):
        nums = [m for m in re.finditer(num, clause) if value(m) >= 100]
        for key, (rx, _) in FIELDS.items():
            kw = has(rx, clause)
            if kw and nums:
                best = min(nums, key=lambda m: m.start() - kw.end() if m.start() >= kw.end()
                           else kw.start() - m.end() + 20)
                found[key] = value(best)
    if not found and pending in FIELDS:
        m = re.fullmatch(r"\s*(?:" + nfc("প্রায়") + r"\s*)?" + num + r"\s*(টাকা|taka|tk)?[।.]?\s*", t)
        if m:
            found[pending] = value(m)
    return found


def analyse(p):
    inc, exp = p.get("income"), p.get("expense")
    if inc is None or exp is None:
        miss = [FIELDS[k][1] for k in ("income", "expense") if k not in p]
        return "লাভ-ক্ষতি হিসাব করতে এখনও দরকার: " + ", ".join(miss) + "। অনুমান করে কিছু বলব না।"
    diff = inc - exp
    line = f"আপনার দেওয়া তথ্যে (একই সময়কাল ধরে) আয় {inc:,.0f}, খরচ {exp:,.0f} টাকা। "
    if diff > 0:
        return line + f"লাভ {diff:,.0f} টাকা, মার্জিন {diff / inc:.1%}।"
    if diff < 0:
        more = f" খরচ না কমলে আয় অন্তত {-diff / inc:.1%} বাড়াতে হবে।" if inc else ""
        return line + f"ক্ষতি {-diff:,.0f} টাকা।" + more
    return line + "লাভ-ক্ষতি কিছুই নেই (ব্রেক-ইভেন)।"


def parse_items(text):
    """খরচের খাতভিত্তিক হিসাব, যেমন: ভাড়া ৫ হাজার, বেতন ১০ হাজার।"""
    t = re.sub(r"(?<=\d),(?=\d)", "", nfc(text).translate(BN).lower())
    mult = {"হাজার": 1e3, "লাখ": 1e5, "লক্ষ": 1e5, "কোটি": 1e7}
    items = {}
    for clause in re.split(r"[,;।?\n]| এবং | আর | and ", t):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(হাজার|লাখ|লক্ষ|কোটি)?", clause)
        if not m or float(m[1]) * mult.get(m[2], 1) < 100:
            continue
        for label, rx in EXPENSE_ITEMS.items():
            if has(rx, clause):
                items[label] = float(m[1]) * mult.get(m[2], 1)
    return items


def profile_summary(p):
    lines = [f"• {name}: {p[k]:,.0f} টাকা" for k, (_, name) in FIELDS.items() if k in p]
    lines += [f"• খরচের খাত, {k}: {v:,.0f} টাকা" for k, v in p.get("expense_items", {}).items()]
    if "type" in p:
        lines.append(f"• ব্যবসার ধরন: {p['type']}")
    if "channel" in p:
        lines.append(f"• বিক্রির মাধ্যম: {p['channel']}")
    return "\n".join(lines)


def profile_insights(p):
    out = []
    if "income" in p and "expense" in p:
        out.append(f"মাসিক আয় থেকে খরচ বাদ দিলে থাকে {p['income'] - p['expense']:,.0f} টাকা।")
    if "savings" in p and p.get("expense"):
        out.append(f"আপনার জমা দিয়ে প্রায় {p['savings'] / p['expense']:.1f} মাসের খরচ চলতে পারে।")
    if "debt" in p and "savings" in p:
        out.append(f"জমা ও ঋণ/কিস্তির পার্থক্য {p['savings'] - p['debt']:,.0f} টাকা।")
    return " ".join(out)


# ---------------- 6. Memory (SQLite) ----------------

def db(sql, args=()):
    with closing(sqlite3.connect(DB_PATH, timeout=10)) as con, con:
        return con.execute(sql, args).fetchall()


def init_db():
    db("CREATE TABLE IF NOT EXISTS users(token TEXT PRIMARY KEY, profile TEXT)")
    db("CREATE TABLE IF NOT EXISTS taught(id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT, q TEXT, a TEXT)")
    db("CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, token TEXT, conv TEXT, role TEXT, text TEXT, meta TEXT)")


# ---------------- 7. Optional local model ----------------

LLM, LLM_LOCK = None, threading.Lock()
if os.getenv("MODEL_PATH"):
    try:
        from llama_cpp import Llama
        LLM = Llama(model_path=os.environ["MODEL_PATH"], n_ctx=2048, verbose=False)
    except Exception as e:
        print("Local model not loaded:", e)


def local_model(question, facts, history):
    if not LLM:
        return None
    system = ("Answer in the user's language. Use these facts when relevant; if unsure, say you don't know.\n"
              + "\n".join(facts))
    msgs = [{"role": "system", "content": system}]
    msgs += [{"role": r, "content": t[:300]} for r, t in history[-4:]]
    msgs.append({"role": "user", "content": question})
    try:
        with LLM_LOCK:
            return LLM.create_chat_completion(msgs, max_tokens=350)["choices"][0]["message"]["content"].strip()
    except Exception as e:
        print("model error:", repr(e))
        return None


# ---------------- 7b. Semantic search, knowledge base, causal reasoning & synthesis ----------------

SYNONYMS = {nfc(k): nfc(v) for k, v in {
    "সেল": "বিক্রি", "বিক্রয়": "বিক্রি", "মুনাফা": "লাভ", "কাস্টমার": "ক্রেতা", "গ্রাহক": "ক্রেতা",
    "খদ্দের": "ক্রেতা", "জল": "পানি", "ব্যয়": "খরচ", "লোকসান": "ক্ষতি", "বিজ্ঞাপন": "প্রচার"
}.items()}
FILLER = set(nfc("কি কী কে আছে হয় হলো বলো বলুন বলেন জানাও জানতে চাই আমাকে আমি একটু তো টা এটা করে করা করব লাগে").split())
ENDINGS = nfc("গুলো দের ের টা টি তে র ে").split()


def concepts(text):
    out = []
    digits = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
    for w in re.findall(r"[\u0980-\u09ff]+|[a-z]+", nfc(text).lower().translate(digits)):
        for e in ENDINGS:
            if w.endswith(e) and len(w) - len(e) >= 3:
                w = w[:-len(e)]
                break
        w = SYNONYMS.get(w, w)
        if w not in FILLER:
            out.append(w)
    return out


def close(a, b):
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def parse_knowledge(text):
    for line in text.splitlines():
        p = [x.strip() for x in line.split("|")]
        if len(p) >= 2 and p[0]:
            yield [q.strip() for q in p[0].split(";")], p[1], (p[2] if len(p) > 2 else "")


ENTRIES = list(parse_knowledge(DATA_QA))


def search_scored(question, entries, threshold=0.62):
    query = concepts(question)
    if not query:
        return None, 0.0
    df = Counter(w for qs, _, _ in entries for w in set(concepts(" ".join(qs))))
    weight = lambda w: math.log(1 + len(entries) / (1 + df[w])) + 0.5
    for entry in entries:  # হুবহু মিল থাকলে সেটিই আগে
        if any(concepts(v) == query for v in entry[0]):
            return entry, 1.0
    best, best_score = None, threshold
    for entry in entries:
        for variant in entry[0]:
            words = concepts(variant)
            if not words:
                continue
            cover = lambda a, b: sum(weight(x) for x in a if any(close(x, y) for y in b)) / sum(map(weight, a))
            p, r = cover(query, words), cover(words, query)
            score = 2 * p * r / (p + r) if p + r else 0
            if score > best_score:
                best, best_score = entry, score
    return best, best_score


CAUSES = [(nfc(a), nfc(b), s) for a, b, s in [
    ("দাম", "বিক্রির পরিমাণ", -1), ("প্রচার", "ক্রেতা", 1), ("সেবার মান", "ক্রেতা", 1), ("ক্রেতা", "বিক্রির পরিমাণ", 1),
    ("বিক্রির পরিমাণ", "আয়", 1), ("আয়", "লাভ", 1), ("খরচ", "লাভ", -1), ("লাভ", "হাতের নগদ", 1),
    ("বাকি", "হাতের নগদ", -1), ("স্টক", "হাতের নগদ", -1), ("পড়াশোনা", "দক্ষতা", 1), ("অনুশীলন", "দক্ষতা", 1),
    ("ঘুম", "মনোযোগ", 1), ("দুশ্চিন্তা", "মনোযোগ", -1), ("বাকিতে বিক্রি", "বাকি", 1),
    ("মহাকর্ষ", "পতন", 1), ("ঘর্ষণ", "তাপ", 1), ("তাপ", "প্রসারণ", 1), ("ভোল্টেজ", "কারেন্ট", 1)
]]
NODES = {nfc(k): nfc(v) for k, v in {
    "দাম": "দাম|মূল্য", "প্রচার": "প্রচার|বিজ্ঞাপন", "সেবার মান": "সেবা|মান", "ক্রেতা": "ক্রেতা|কাস্টমার|গ্রাহক",
    "বিক্রির পরিমাণ": "বিক্রি|সেল", "আয়": "আয়", "খরচ": "খরচ|ব্যয়", "লাভ": "লাভ|মুনাফা",
    "বাকি": "বাকি", "স্টক": "স্টক|মজুদ", "হাতের নগদ": "নগদ|ক্যাশ", "পড়াশোনা": "পড়া|পড়াশোনা",
    "অনুশীলন": "অনুশীলন|প্র্যাকটিস", "দক্ষতা": "দক্ষতা|স্কিল", "ঘুম": "ঘুম", "মনোযোগ": "মনোযোগ|ফোকাস",
    "দুশ্চিন্তা": "দুশ্চিন্তা|টেনশন|চিন্তা", "বাকিতে বিক্রি": "বাকি বিক্রি|বাকিতে",
    "মহাকর্ষ": "মহাকর্ষ|ওজন|ভর", "পতন": "পতন|পড়া|গতি|পাতা", "ঘর্ষণ": "ঘর্ষণ|কলম", "তাপ": "তাপ|তাপমাত্রা",
    "প্রসারণ": "প্রসারণ", "ভোল্টেজ": "ভোল্টেজ", "কারেন্ট": "কারেন্ট|বিদ্যুৎ"
}.items()}
arrow = lambda d: "বাড়তে" if d > 0 else "কমতে"


def reason(question, verbs=None):
    q = nfc(question)
    neg_hint = any(neg for _, _, neg, _ in (verbs or []))
    for node, names in NODES.items():
        m = has(r"(?:" + names + r")(?:ের|র)?\s*(?:যদি\s*)?(বাড়ালে|বাড়লে|বাড়াই|বাড়ালাম|কমালে|কমলে|কমাই|কমালাম)", q)
        if not m:
            continue
        start = 1 if m[1].startswith(nfc("বাড়")) else -1
        if neg_hint and has(r"না|নাই", q):
            start = -1
        steps, queue, seen = [], deque([(node, start)]), {node}
        while queue:
            cause, d = queue.popleft()
            for a, b, sign in CAUSES:
                if a == cause and b not in seen:
                    seen.add(b)
                    queue.append((b, d * sign))
                    steps.append(f"{a} {'বাড়লে' if d > 0 else 'কমলে'} {b} {arrow(d * sign)} পারে")
        if not steps:
            return None
        note = "\n\nএটি অন্য সব কিছু একই থাকলে সম্ভাব্য ফল, নিশ্চিত নয়।"
        if node == "দাম":
            note += " দাম বদলালে প্রতিটি বিক্রির আয়ও বদলায়, তাই মোট আয় কোন দিকে যাবে তা অল্প পরিসরে পরীক্ষা করে দেখুন।"
        if node == "প্রচার":
            note += " প্রচারে খরচও হয়, তাই বাড়তি লাভ সেই খরচের চেয়ে বেশি কি না মাপুন।"
        return "যুক্তিটা ধাপে ধাপে:\n• " + "\n• ".join(steps) + note
    if has(r"কেন", q):
        for node in ("লাভ", "হাতের নগদ", "আয়", "ক্রেতা", "মনোযোগ", "দক্ষতা"):
            node = nfc(node)
            m = has(r"(?:" + NODES[node] + r").*(কম|বাড়|কমে|বাড়ে)", q)
            if not m:
                continue
            want = -1 if m[1].startswith("কম") else 1
            why = [f"{a} {'বেড়েছে' if want * s > 0 else 'কমেছে'} কি না" for a, b, s in CAUSES if b == node]
            return f"{node} {'কমার' if want < 0 else 'বাড়ার'} সম্ভাব্য কারণ যাচাই করুন:\n• " + "\n• ".join(why)
    return None


def cross_department_answer(words, question, turn=0, token="", profile=None):
    """ক্যাটাগরি না মিললে বিভিন্ন বিভাগ থেকে সবচেয়ে কাছাকাছি তথ্য বেছে উত্তর বানায়।"""
    ranked = []
    for cat, (label, keys, facts, _) in CATEGORIES.items():
        keyhit = sum(any(similar(w, k) for k in nfc(keys).split()) for w in words)
        scored = []
        for fact in facts:
            fact_words = tokens(fact)
            overlap = sum(any(similar(w, f) for f in fact_words) for w in words)
            closeness = difflib.SequenceMatcher(None, question, nfc(fact)).ratio()
            scored.append((2 * overlap + keyhit + closeness, fact))
        if not scored:
            continue
        score, fact = max(scored)
        ranked.append((score, cat, label, fact))
    ranked.sort(reverse=True)
    pool = ranked[:max(9, sum(r[0] >= 1 for r in ranked))]
    start = (turn * 3) % len(pool)
    picked = [pool[(start + i) % len(pool)] for i in range(3)]
    lines = ["আপনার প্রশ্নের সঙ্গে সম্পর্কিত কয়েকটি দিক একসাথে দেখা যাক:",
             weave([fact for _, _, _, fact in picked])]
    taught = [([q], a, "") for q, a in db("SELECT q,a FROM taught WHERE token=?", (token,))]
    hit, _ = search_scored(question, taught + ENTRIES, threshold=0.45)
    if hit:
        lines.append(f"সম্পর্কিত একটি তথ্য: {hit[1]}")
    link = next((f"{a} {'বাড়লে' if s > 0 else 'কমলে'} {b} বাড়তে পারে" for a, b, s in CAUSES
                 if has(r"(?:" + NODES.get(a, a) + r")", question)), None)
    if link:
        lines.append(f"কারণ-ফলের দিক থেকে, {link}।")
    insight = profile_insights(profile or {})
    if insight and any(cat in ("finance", "sales", "planning", "risk", "growth") and score >= 1
                       for score, cat, _, _ in picked_scores(ranked, picked)):
        lines.append(f"আপনার হিসাব অনুযায়ী, {insight}")
    lines.append(f"আপনি ঠিক কোন দিকটি জানতে চান তা বললে উত্তরটি আরও নির্দিষ্ট করা যাবে।")
    return "\n\n".join(lines), [(cat, 1 / 3) for _, cat, _, _ in picked]


def picked_scores(ranked, picked):
    return [r for r in ranked if r in picked]


def weave(facts):
    """বিভিন্ন বিভাগের অংশ জুড়ে একটি ধারাবাহিক উত্তর বানায়।"""
    starts = ["প্রথমত, ", "এর সঙ্গে, ", "পাশাপাশি, ", "আর, "]
    return "\n\n".join(starts[min(i, 3)] + f for i, f in enumerate(facts))


# ---------------- 4b. Repeat variation & follow-up guarantee ----------------

REPEAT_LEADS = ["আবার জানতে চেয়েছেন, তাই একটু অন্যভাবে বলছি:", "আরেকটি দিক থেকে দেখা যাক:",
                "সহজ করে আবার বলছি:", "এবার অন্যভাবে সাজিয়ে দিচ্ছি:", "প্রশ্নটি আবার এসেছে, তাই নতুন করে বলি:"]
GENERIC_QUESTIONS = ["এর কোন অংশটি আরও বিস্তারিত জানতে চান?", "আপনি কোন পরিস্থিতি থেকে প্রশ্নটি করছেন?",
                     "একটি উদাহরণ দিয়ে বুঝিয়ে দিলে কি সুবিধা হবে?", "এরপর কোন বিষয় নিয়ে কথা বলতে চান?"]
SAFETY_QUESTION = "আপনি কি এই মুহূর্তে নিরাপদ আছেন, আর কাছে কেউ আছেন?"
SAFETY_CONTINUE = ("আপনার কথা শুনছি। এখন একা থাকবেন না, বিশ্বস্ত একজনকে ফোন করুন বা কাছে ডাকুন। "
                   "বিপদ মনে হলে এখনই বাংলাদেশে ৯৯৯, ভারতে ১১২ নম্বরে কল করুন।")


def question_key(text):
    return re.sub(r"\s+|[?।!]", "", nfc(text).lower()).rstrip(".")


def repeat_count(token, question):
    key = question_key(question)
    rows = db("SELECT text FROM messages WHERE token=? AND role='user'", (token,))
    return sum(question_key(t) == key for (t,) in rows)


def vary_facts(facts, mix, turn):
    if not turn or not facts:
        return facts
    pool = facts + [f for c, _ in mix for f in CATEGORIES[c][2] if f not in facts]
    size = min(3, len(pool))
    start = (turn * size) % len(pool)
    return [pool[(start + i) % len(pool)] for i in range(size)]


def final_followups(current, mix, asked, turn):
    """প্রতিটি উত্তরের জন্য এক-দুটি ফলোআপ প্রশ্ন নিশ্চিত করে।"""
    out = [q for q in current if q != "আরেকটু বলো"][:2]
    topics = [t for c, _ in mix for t in CATEGORIES[c][3]]
    pool = [f"{t} সম্পর্কে একটু জানাবেন?" for t in topics] + GENERIC_QUESTIONS
    fresh = [q for q in pool if q not in asked] or pool[turn % len(pool):] + pool[:turn % len(pool)]
    for q in fresh:
        if len(out) >= 2:
            break
        if q not in out:
            out.append(q)
    return out


def think(token, question, last, verbs=None):
    m = re.match(r"\s*" + nfc("(শেখো|মনে রাখো)") + r"\s*[:ঃ]\s*(.+?)\s*=\s*(.+)", question, re.S)
    if m:
        q_key, a_val = m[2].strip(), m[3].strip()
        db("DELETE FROM taught WHERE token=? AND q=?", (token, q_key))
        db("INSERT INTO taught(token,q,a) VALUES(?,?,?)", (token, q_key, a_val))
        return f"শিখে রাখলাম। “{q_key}” জিজ্ঞেস করলে এই উত্তর দেব।", ""
    if has(r"^\s*(আরেকটু বলো|আরো বলো|আরও বলো|বিস্তারিত( বলো| বলুন)?|কেন)\s*[?।]?\s*$", question) and last.get("detail"):
        return last["detail"], ""
    mine = [([q], a, "") for q, a in db("SELECT q,a FROM taught WHERE token=? ORDER BY id DESC", (token,))]
    hit, _ = search_scored(question, mine, threshold=0.58) if mine else (None, 0.0)
    if hit:
        return hit[1], hit[2]
    hit, _ = search_scored(question, ENTRIES, threshold=0.68)
    if hit:
        return hit[1], hit[2]
    chain = reason(question, verbs)
    return (chain, "") if chain else None


# ---------------- 8. Response & follow-up generation ----------------

def followups(mix, profile, asked):
    out, pending = [], None
    if any(c in ("finance", "sales", "growth") for c, _ in mix):
        for k in ("income", "expense"):
            if k not in profile:
                out.append(FIELD_Q[k])
                pending = pending or k
    for cat, _ in mix:
        for topic in CATEGORIES[cat][3]:
            q = f"{topic} সম্পর্কে একটু জানাবেন?"
            if len(out) < 3 and q not in asked:
                out.append(q)
    if not out:
        for cat in CATEGORIES:
            if not CATEGORIES[cat][3]:
                continue
            topic = CATEGORIES[cat][3][0]
            q = f"{topic} সম্পর্কে একটু জানাবেন?"
            if q not in asked:
                out.append(q)
            if len(out) >= 2:
                break
    return out[:3], pending


def respond(token, conv, question, replying_to=""):
    rows = db("SELECT role,text,meta FROM messages WHERE token=? AND conv=? ORDER BY id DESC LIMIT 8", (token, conv))[::-1]
    last = next((safe_json(m, {}) for r, _, m in reversed(rows) if r == "assistant"), {})
    profile = safe_json(db("SELECT profile FROM users WHERE token=?", (token,))[0][0], {})
    question = nfc(question)
    pending = next((k for k, q in FIELD_Q.items() if q == replying_to), None if replying_to else last.get("pending"))
    words_all, info, verbs, notes = analyse_language(question)
    intent = intent_of(question)
    words = tokens(" ".join(words_all)) + [v for v, _, _, _ in verbs if v in ("শেখা", "বেচা", "কেনা")]
    parts, ups, next_pending, mix = [], [], None, []

    crisis = bool(has(CRISIS, question.lower()))
    follow_safety = (not crisis and bool(last.get("urgent"))
                     and (replying_to == SAFETY_QUESTION or (
                         len(question.split()) <= 6
                         and not question.startswith((nfc("শেখো"), nfc("মনে রাখো")))
                         and not direct_answer(question)
                         and not score_categories(tokens(question), None))))
    urgent = crisis or follow_safety
    turn = 0 if urgent else repeat_count(token, question)
    crisis = urgent
    note = None
    if not crisis and has(r"(আমার (সব )?(তথ্য|প্রোফাইল)).*(মুছ|ডিলিট)", question):
        profile.clear()
        note = "আপনার প্রোফাইলের তথ্য মুছে দিয়েছি।"
    elif (not crisis and not re.search(r"\d", question.translate(BN))
          and has(r"আমার.*(প্রোফাইল|তথ্য|হিসাব|জমা|সঞ্চয়|আয়|খরচ|পুঁজি|ঋণ).*(কত|দেখাও|দেখান|জানাও|বলো|বলুন)", question)):
        summary = profile_summary(profile)
        note = (f"আপনার দেওয়া তথ্য:\n{summary}\n{profile_insights(profile)}".strip() if summary
                else "আপনার আয়, খরচ বা জমার পরিমাণ লিখুন, যেমন: আমার জমা ৫০ হাজার। তারপর এখানে হিসাব দেখাব।")
    smart = (note, "") if note else None if crisis else think(token, question, last, verbs)
    direct = None if crisis or smart else direct_answer(question)
    found = {} if crisis or smart or direct else parse_amounts(question, pending)
    items = {} if crisis or smart or direct else parse_items(question)
    if items:
        profile.setdefault("expense_items", {}).update(items)
    if found:
        profile.update(found)
    rule = None if crisis or smart or direct or found or items else next(
        (r for r in RULES if all(has(p, question.lower()) for p in r[1])), None)

    if crisis:
        parts.append(SAFETY_CONTINUE if follow_safety else CRISIS_REPLY)
    elif smart:
        parts.append(smart[0])
        if smart[1]:
            ups = ["আরেকটু বলো"]
    elif direct:
        parts.append(direct)
    elif items and not found:
        parts.append("খরচের খাত মনে রাখলাম:\n" + profile_summary({"expense_items": profile["expense_items"]})
                     + f"\nএই খাতগুলোর মোট {sum(profile['expense_items'].values()):,.0f} টাকা।")
    elif rule:
        cat, _, reply, ask = rule
        parts.append(reply)
        ups, mix = [ask], [(cat, 1.0)] if cat in CATEGORIES else []
        if turn and cat in CATEGORIES and CATEGORIES[cat][2]:
            extra = CATEGORIES[cat][2]
            parts.append("আরও একটি পরামর্শ: " + extra[(turn - 1) % len(extra)])
    elif intent in ("greeting", "thanks") and len(words) <= 3:
        parts.append("হ্যালো! আজ কোন বিষয় নিয়ে ভাবছেন?" if intent == "greeting" else "আপনাকেও ধন্যবাদ।")
    else:
        changed, slot_q, slot = business_slots(question, words_all, info, intent, profile, pending)
        # ফলোআপের জবাব হলে আগের প্রসঙ্গ ধরা হয়, নতুন প্রশ্ন হলে নয়
        mix = score_categories(words, last.get("cats") if replying_to else None)
        if changed:
            mix = [("planning", 0.6), ("marketing", 0.4)]
        if found:
            mix = [("finance", 1.0)]
            parts.append("তথ্যটি মনে রাখলাম: " + ", ".join(f"{FIELDS[k][1]} {v:,.0f}" for k, v in found.items()))
        mix = [(c, w) for c, w in mix if c in CATEGORIES]
        if found or intent == "status" or (intent == "diagnose" and has(r"লাভ|ক্ষতি|লোকসান|টাকা|আয়|খরচ|profit|loss", question)):
            parts.append(analyse(profile))
        restated, ask = (None, None) if found or changed or slot_q else understand_statement(question, info, verbs)
        if restated:
            parts.append(restated)
        if changed and "type" in profile:
            channel = f", বিক্রির মাধ্যম: {profile['channel']}" if "channel" in profile else ""
            parts.append(f"মনে রাখলাম, আপনার ব্যবসা: {profile['type']}{channel}।")
        facts = vary_facts(retrieve(words, mix), mix, turn) if mix else []
        summary = profile_summary(profile)
        generated = local_model(question, facts + ([summary] if summary else []), [(r, t) for r, t, _ in rows])
        if generated:
            parts.append(generated)
        elif facts and not found:
            lead = {"diagnose": "সম্ভাব্য কারণ যাচাই করতে এগুলো দেখুন:", "howto": "যেভাবে এগোতে পারেন:"}
            parts.append(lead.get(intent, "বিষয়টি এভাবে দেখা যায়:") + "\n\n" + weave(facts))
        elif not parts:
            text, mix = cross_department_answer(words, question, turn, token, profile)
            parts.append(text)
            ups = [GENERIC_QUESTIONS[(turn + i) % len(GENERIC_QUESTIONS)] for i in (0, 1)]
        if slot_q or ask:
            ups, next_pending = [slot_q or ask], slot
        elif not ups:
            asked = [q for _, _, m in rows if m for q in safe_json(m, {}).get("followups", [])]
            ups, next_pending = followups(mix, profile, asked)

    # শেষ সুরক্ষা: কোনো উত্তরই তৈরি না হলে
    if not parts:
        text, mix = cross_department_answer(words, question, turn, token, profile)
        parts.append(text)

    if turn:
        parts.insert(0, REPEAT_LEADS[(turn - 1) % len(REPEAT_LEADS)])

    asked = [q for _, _, m in rows if m for q in safe_json(m, {}).get("followups", [])]
    if urgent:
        ups, next_pending = [SAFETY_QUESTION], None
        parts.append(SAFETY_QUESTION)
    else:
        more = ["আরেকটু বলো"] if "আরেকটু বলো" in ups else []
        questions = final_followups(ups, mix, asked, turn)
        parts.append("\n".join(questions))
        ups = questions + more

    db("UPDATE users SET profile=? WHERE token=?", (json.dumps(profile, ensure_ascii=False), token))
    answer = "\n\n".join(parts)
    meta = {"detail": smart[1] if smart else "", "cats": [c for c, _ in mix] or last.get("cats", []),
            "pending": next_pending, "followups": ups, "urgent": urgent,
            "mix": [f"{CATEGORIES[c][0]} {w:.0%}" for c, w in mix] + notes}
    for role, text, m in (("user", question, ""), ("assistant", answer, json.dumps(meta, ensure_ascii=False))):
        db("INSERT INTO messages(token,conv,role,text,meta) VALUES(?,?,?,?,?)", (token, conv, role, text, m))
    return {"answer": answer, "followups": ups, "mix": meta["mix"], "urgent": urgent}


# ---------------- 9. Chat interface ----------------

PAGE = """<!doctype html><html lang="bn"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Explore AI</title>
<style>
:root{--bg:#f3f7f6;--fg:#10302d;--card:#fff;--me:#0f6b5f;--line:#cfdedb}
@media(prefers-color-scheme:dark){:root{--bg:#0d1b1a;--fg:#e4f1ee;--card:#162a28;--me:#14806f;--line:#2b4542}}
*{box-sizing:border-box}body{margin:0;height:100dvh;display:flex;flex-direction:column;background:var(--bg);color:var(--fg);font:16px/1.6 "Hind Siliguri",system-ui,sans-serif}
header,footer{display:flex;gap:8px;padding:10px;border-bottom:1px solid var(--line);flex-wrap:wrap;align-items:center}
h1{font-size:20px;margin:0 auto 0 0}h1 a{color:inherit;text-decoration:none}#log{flex:1;overflow:auto;padding:12px}
.m{max-width:88%;margin:0 0 10px;padding:10px 12px;border-radius:12px;background:var(--card);white-space:pre-wrap}
.user{margin-left:auto;background:var(--me);color:#fff}small{display:block;opacity:.7}
button,select,input{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px}
.f{display:block;margin:0 0 6px;text-align:left}input{flex:1;min-width:0}
</style>
<header><h1><a href="/exploreai.html">Explore AI</a></h1><select id="hist" aria-label="আগের কথোপকথন"></select><button id="new">নতুন</button><button id="clear">মুছুন</button></header>
<main id="log" aria-live="polite"></main>
<footer><input id="q" maxlength="1000" placeholder="আপনার প্রশ্ন লিখুন"><button id="send">পাঠান</button></footer>
<script>
const $=id=>document.getElementById(id);let token=null,conv=String(Date.now()),replying="";
try{token=localStorage.getItem("t")}catch(e){}
async function api(action,extra={}){
 const r=await fetch("/api",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,token,conv,...extra})});
 const d=await r.json();if(!r.ok)throw Error(d.error);token=d.token;try{localStorage.setItem("t",token)}catch(e){}return d}
function add(text,cls,note){const d=document.createElement("div");d.className="m "+cls;d.textContent=text;
 if(note){const s=document.createElement("small");s.textContent=note;d.append(s)}$("log").append(d);d.scrollIntoView()}
function reset(){replying="";$("q").placeholder="আপনার প্রশ্ন লিখুন"}
function chips(list){for(const q of list){const b=document.createElement("button");b.className="f";b.textContent=q;
 b.onclick=()=>{if(q==="আরেকটু বলো"){$("q").value=q;send();return}replying=q;$("q").placeholder="উত্তর লিখুন: "+q;$("q").focus()};$("log").append(b)}}
async function load(){reset();const d=await api("history");$("log").textContent="";
 d.messages.forEach(m=>add(m[1],m[0]));$("hist").replaceChildren(new Option("ইতিহাস",""),...d.convs.map(c=>new Option(c[1].slice(0,25),c[0])))}
const THINK_MIN=30,THINK_MAX=40;  // "ভাবছি" কত সেকেন্ড দেখাবে
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function lock(on){for(const id of["send","new","clear","hist"])$(id).disabled=on}
async function send(){const q=$("q").value.trim();if(!q||$("send").disabled)return;const reply_to=replying;reset();
 $("q").value="";lock(true);add(q,"user");
 const wait=document.createElement("div");wait.className="m";wait.textContent="দাঁড়াও, ভাবছি...";$("log").append(wait);wait.scrollIntoView();
 const start=Date.now(),total=(THINK_MIN+Math.random()*(THINK_MAX-THINK_MIN))*1000;
 const tick=setInterval(()=>{const left=Math.ceil((total-(Date.now()-start))/1000);
  wait.textContent=left>0?"দাঁড়াও, ভাবছি... "+left.toLocaleString("bn-BD")+" সেকেন্ড":"দাঁড়াও, ভাবছি..."},250);
 try{const d=await api("chat",{message:q,reply_to});
  if(!d.urgent)await sleep(Math.max(0,total-(Date.now()-start)));
  wait.remove();add(d.answer,"",d.mix.join("\\n"));chips(d.followups)}
 catch(e){wait.remove();add("পাঠানো যায়নি: "+e.message,"");$("q").value=q}
 finally{clearInterval(tick);lock(false)}}
$("send").onclick=send;$("q").onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing)send()};
$("new").onclick=()=>{conv=String(Date.now());load()};
$("clear").onclick=async()=>{if(confirm("এই কথোপকথন মুছবেন?")){await api("clear");load()}};
$("hist").onchange=e=>{if(e.target.value){conv=e.target.value;load()}};
load().catch(()=>add("সার্ভারের সঙ্গে সংযোগ হয়নি। একটু পরে আবার খুলুন।",""));
</script></html>"""


# ---------------- 9b. Countdown for custom HTML pages ----------------

THINK_SCRIPT = """<script>(()=>{const real=window.fetch.bind(window);
window.fetch=async(u,o)=>{let chat=false;
 try{chat=new URL(u.url||u,location.href).pathname==="/api"&&JSON.parse(o.body).action==="chat"}catch(e){}
 if(!chat)return real(u,o);
 const box=document.createElement("div");
 box.style.cssText="position:fixed;left:50%;bottom:90px;transform:translateX(-50%);z-index:99999;background:#0f6b5f;color:#fff;padding:10px 16px;border-radius:12px;white-space:nowrap";
 document.body.append(box);
 const end=Date.now()+30000+Math.random()*10000;
 const show=()=>{box.textContent="দাঁড়াও, ভাবছি... "+Math.max(0,Math.ceil((end-Date.now())/1000)).toLocaleString("bn-BD")+" সেকেন্ড"};
 show();const tick=setInterval(show,250);
 try{const r=await real(u,o);let urgent=false;
  try{urgent=(await r.clone().json()).urgent}catch(e){}
  if(r.ok&&!urgent)await new Promise(done=>setTimeout(done,Math.max(0,end-Date.now())));
  return r}
 finally{clearInterval(tick);box.remove()}}})()</script>"""


def add_countdown(html):
    if "দাঁড়াও, ভাবছি" in html:
        return html
    head = re.search(r"<head[^>]*>|<meta[^>]*charset[^>]*>|<!doctype[^>]*>", html, re.I)
    at = head.end() if head else 0
    return html[:at] + THINK_SCRIPT + html[at:]


# ---------------- 10. Web server ----------------

HITS = defaultdict(deque)


class Handler(BaseHTTPRequestHandler):
    timeout = 20

    def reply_bytes(self, code, data, kind="application/octet-stream"):
        self.send_response(code)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith(("text/", "application/json", "application/javascript")) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
        self.send_header("Content-Security-Policy", f"frame-ancestors 'self' {FRAME_PARENT}")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def reply(self, code, body, kind="application/json"):
        data = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.reply_bytes(code, data, kind)

    def do_OPTIONS(self):
        self.reply(204, "")

    def do_HEAD(self):
        self.do_GET()

    def resolve_file(self, rel_path):
        root = os.path.realpath(BASE_DIR)
        clean = rel_path.lstrip("/")
        if "\0" in clean or any(part.startswith(".") for part in clean.split("/") if part):
            return None
        if not clean:
            for fname in HOME_HTML_FILES:
                candidate = os.path.realpath(os.path.join(root, fname))
                if candidate.startswith(root + os.sep) and os.path.isfile(candidate):
                    return candidate
            return None
        candidate = os.path.realpath(os.path.join(root, clean))
        if not (candidate == root or candidate.startswith(root + os.sep)):
            return None
        if os.path.isfile(candidate):
            return candidate
        if os.path.isdir(candidate):
            for idx in ("index.html", "homepage.html"):
                p = os.path.join(candidate, idx)
                if os.path.isfile(p):
                    return p
        return None

    def serve_file(self, filepath):
        ext = os.path.splitext(filepath)[1].lower()
        kind = STATIC_EXTS.get(ext) or mimetypes.guess_type(filepath)[0] or "application/octet-stream"
        with open(filepath, "rb") as f:
            data = f.read()
        if os.path.basename(filepath) in HOME_HTML_FILES:
            data = add_countdown(data.decode("utf-8-sig", "replace")).encode()
        self.reply_bytes(200, data, kind)

    def load_explore_page(self):
        for fname in EXPLORE_HTML_FILES:
            p = self.resolve_file(fname)
            if p:
                with open(p, "r", encoding="utf-8-sig") as f:
                    return add_countdown(f.read())
        return PAGE

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/explore", "/explore-ai"):
            self.reply(200, self.load_explore_page(), "text/html")
            return
        filepath = self.resolve_file(path)
        # শুধু অনুমোদিত ধরনের ফাইল দেওয়া হবে (.py, .db, .env ইত্যাদি নয়)
        if filepath and os.path.splitext(filepath)[1].lower() in STATIC_EXTS:
            self.serve_file(filepath)
            return
        if path in ("/", "/exploreai.html", "/explore-ai.html"):
            self.reply(200, self.load_explore_page(), "text/html")
            return
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/api" or not 0 < size <= 8000:
                return self.reply(400, {"error": "bad request"})
            ip = self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[-1].strip()
            hits, now = HITS[ip], time.time()
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= 40:
                return self.reply(429, {"error": "একটু পরে চেষ্টা করুন"})
            hits.append(now)
            d = json.loads(self.rfile.read(size))
            if not isinstance(d, dict):
                return self.reply(400, {"error": "bad request"})
            token, conv = str(d.get("token") or ""), str(d.get("conv") or "1")[:40]
            if not db("SELECT 1 FROM users WHERE token=?", (token,)):
                token = secrets.token_urlsafe(32)
                db("INSERT INTO users VALUES(?,?)", (token, "{}"))
            out = {}
            if d.get("action") == "chat":
                message = str(d.get("message", "")).strip()[:1000]
                if not message:
                    return self.reply(400, {"error": "empty message"})
                out = respond(token, conv, message, nfc(str(d.get("reply_to") or "")))
            elif d.get("action") == "clear":
                db("DELETE FROM messages WHERE token=? AND conv=?", (token, conv))
            else:
                out["messages"] = db("SELECT role,text FROM messages WHERE token=? AND conv=? ORDER BY id", (token, conv))
                out["convs"] = db("SELECT conv,text FROM messages WHERE id IN (SELECT MIN(id) FROM messages WHERE token=? GROUP BY conv) ORDER BY id DESC", (token,))
            self.reply(200, {**out, "token": token})
        except Exception as e:
            print("error:", repr(e))
            self.reply(500, {"error": "server error"})


if __name__ == "__main__":
    init_db()
    ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", 8000))), Handler).serve_forever()
