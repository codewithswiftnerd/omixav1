"""Puts search results in a sensible order, and says why.

The databases each rank in their own way, and none of them says what a result is missing. Here the search is split into
ideas ("mosquitoes emergence" is two), each idea knows its usual other names, and a result is placed by how many of the
ideas its title and abstract mention, and how close together.

This is word matching. It can't tell whether a paper is good, or whether it supports a claim, and never says it can.
"""
from __future__ import annotations

import re

STOP = set("a an and are as at be been between by can could did do does during for from had has have how in into is it its many much may might more most of on or our over "
           "per should so some such than that the their there these they this those through to under up use used using was were what when where whether which who whom why will with within without would".split())
# Words that describe a study rather than its subject. Used only when nothing else is left.
FILLER = set("effect effects impact impacts influence influences relationship relationships association associations role roles study studies investigation assessment assess evaluation evaluate "
             "analysis comparative comparison case selected find out determine examine explore describe among towards toward level levels factor factors affecting affect affects related "
             "relation caused causes cause using based common new review nature extent university college polytechnic department faculty state local government area areas city nigeria nigerian hours number".split())
_PLACE = re.compile(r"\b(?:in|at|of|from)\s+(?:the\s+)?(?:Federal\s+|State\s+)?(?:University|College|Polytechnic)\s+of\s+[A-Z]\w+(?:\s+[A-Z]\w+)*")
# Names for the same thing. The first is how it's shown.
SAME = [
    ["mosquito", "mosquitoes", "culicidae", "anopheles", "aedes", "culex"], ["emergence", "eclosion", "adult emergence"], ["malaria", "plasmodium"], ["larvae", "larva", "larval", "immature stages"],
    ["students", "undergraduates", "undergraduate"], ["pupils", "school children", "schoolchildren", "primary school"], ["cgpa", "gpa", "grade point average", "academic performance", "academic achievement", "grades"],
    ["adolescents", "teenagers", "adolescence", "young people"], ["sleep", "sleep duration", "sleep quality"], ["social media", "facebook", "instagram", "tiktok", "whatsapp"], ["smartphone", "mobile phone", "cell phone"],
    ["hypertension", "high blood pressure"], ["diabetes", "diabetic", "hyperglycemia", "hyperglycaemia"], ["blood sugar", "blood glucose", "glycemic", "glycaemic"], ["anaemia", "anemia", "haemoglobin", "hemoglobin"],
    ["breastfeeding", "breast feeding", "lactation"], ["contraception", "contraceptive", "family planning", "birth control"], ["vaccination", "vaccine", "immunization", "immunisation"],
    ["hiv", "human immunodeficiency virus", "aids"], ["typhoid", "salmonella typhi", "enteric fever"], ["antibiotic resistance", "antimicrobial resistance", "drug resistance", "multidrug resistant"],
    ["antibacterial", "antimicrobial", "antibacterial activity"], ["bacteria", "bacterial", "microorganisms", "microbial"], ["fungi", "fungal", "mycological"], ["worms", "helminths", "helminth", "helminthiasis", "schistosomiasis"],
    ["plant extract", "leaf extract", "crude extract", "phytochemical", "phytochemicals"], ["bitter leaf", "vernonia amygdalina"], ["moringa", "moringa oleifera"], ["neem", "azadirachta indica", "dogonyaro"], ["cassava", "manihot esculenta"],
    ["maize", "corn", "zea mays"], ["rice", "oryza sativa"], ["cowpea", "vigna unguiculata"], ["catfish", "clarias gariepinus", "clarias"], ["poultry", "broiler", "broilers", "chicken"],
    ["crude oil", "petroleum", "oil spill", "hydrocarbon"], ["bioremediation", "biodegradation"], ["heavy metals", "heavy metal", "trace metals"], ["water quality", "drinking water", "potable water", "borehole"],
    ["teachers", "teacher", "lecturers"], ["nurses", "nurse", "nursing"], ["women", "female", "mothers", "maternal"], ["children", "child", "paediatric", "pediatric", "infants"], ["farmers", "farmer", "smallholder"],
    ["small businesses", "smes", "sme", "small and medium enterprises", "entrepreneurs"], ["unemployment", "joblessness", "job loss"], ["online learning", "e-learning", "distance learning"], ["anxiety", "anxious"],
    ["obesity", "overweight", "body mass index", "bmi"], ["waste disposal", "waste management", "solid waste"], ["insecticide treated nets", "bed nets", "bednets", "llin", "itn"], ["knowledge", "awareness"], ["attitude", "attitudes", "perception", "perceptions"],
]
# One word, several subjects. (what it means, words that go with it, words that go with the others)
SENSES = {
    "emergence": [("Adult insects coming out of their pupae", ["adult emergence", "eclosion", "pupae", "pupal", "pupa", "larvae", "larval", "emergence trap", "breeding", "oviposition"], ["virus", "disease", "diseases", "outbreak", "pathogen", "epidemic", "infection", "infections", "resistance"]),
                  ("A disease or resistance appearing", ["virus", "disease", "outbreak", "pathogen", "epidemic", "resistance", "infection"], ["eclosion", "pupae", "pupal", "emergence trap", "oviposition"]),
                  ("Seedlings coming up", ["seedling", "germination", "seed", "sowing"], ["virus", "disease", "eclosion", "pupae", "outbreak"])],
    "resistance": [("Insecticides", ["insecticide", "pyrethroid", "ddt", "vector"], ["antibiotic", "antimicrobial", "insulin"]), ("Antibiotics and other drugs", ["antibiotic", "antimicrobial", "drug", "susceptibility"], ["insecticide", "pyrethroid", "insulin"]),
                   ("Insulin", ["insulin", "glucose", "metabolic"], ["antibiotic", "antimicrobial", "insecticide"])],
    "stress": [("How people feel", ["psychological", "perceived stress", "mental", "coping", "burnout"], ["oxidative", "drought", "salinity", "heat", "abiotic"]), ("Oxidative stress in the body", ["oxidative", "antioxidant", "malondialdehyde", "catalase"], ["psychological", "coping", "burnout", "drought"]),
               ("Plants or animals under hard conditions", ["drought", "salinity", "heat", "abiotic", "tolerance"], ["psychological", "coping", "burnout"])],
    "culture": [("Growing cells or microbes", ["bacterial", "isolates", "medium", "in vitro", "cell"], ["cultural", "society", "organizational", "tradition"]), ("People and society", ["cultural", "society", "tradition", "organizational"], ["isolates", "in vitro", "medium", "bacterial"])],
    "depression": [("The illness", ["depressive", "mental", "symptoms", "anxiety"], ["economic", "recession", "tectonic"]), ("The economy", ["economic", "recession", "financial"], ["depressive", "symptoms", "anxiety"])],
}


def stem(w: str) -> str:
    w = w.lower()
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 4 and w.endswith("oes"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for end in ("ence", "ance", "ing", "ent", "ant", "ed"):
        if len(w) - len(end) >= 5 and w.endswith(end):
            return w[:-len(end)]
    return w


def words(t: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[^\W_]+", str(t or "").lower())]


def _written(t: str) -> list[str]:
    """The same words as words(), as they were written."""
    return re.findall(r"[^\W_]+", str(t or "").lower())


_SAME = [(names, [words(n) for n in names]) for names in SAME]


def _other(w: str) -> str:
    """The plural of a singular and the other way round, because an exact search for one misses the other."""
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        return w[:-1]
    return w[:-1] + "ies" if w.endswith("y") and w[-2:-1] not in "aeiou" else w + ("es" if w.endswith(("s", "x", "ch", "sh")) else "s")


PLACES = {"nigeria", "nigerian", "africa", "african"} & FILLER          # left out for papers, kept for datasets


def concepts(q: str, place: bool = False) -> list[dict]:
    """[{'label', 'terms': [other names, first is what was typed], 'stems': [[...]]}], at most six, in the order typed."""
    raw = re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", _PLACE.sub(" ", q).lower())       # “at University of Port Harcourt” is where, not what
    toks = [stem(w) for w in raw]
    out, i = [], 0
    while i < len(raw):
        best = None
        for names, forms in _SAME:
            for f in forms:
                if len(f) > (len(best[1]) if best else 0) and toks[i:i + len(f)] == f:
                    best = (names, f, forms)
        if best:
            typed = " ".join(raw[i:i + len(best[1])])
            if not any(c["key"] == best[0][0] for c in out):
                out.append({"key": best[0][0], "label": typed, "terms": [typed] + [n for n in best[0] if n != typed], "stems": [best[1]] + [f for f in best[2] if f != best[1]]})
            i += len(best[1])
            continue
        w = raw[i]
        if w not in STOP and len(w) > 1 and not any(c["key"] == toks[i] for c in out):
            out.append({"key": toks[i], "label": w, "terms": [w, _other(w)], "stems": [words(w)], "filler": w in FILLER and not (place and w in PLACES)})
        i += 1
    real = [c for c in out if not c.get("filler")]
    return (real or out)[:6]


def senses(q: str, found: list[dict]) -> dict | None:
    """The first word in the search that means different things, unless the rest of the search already settles it."""
    have = set(words(q))
    for c in found:
        word = next((w for w in SENSES if c["stems"][0] == words(w)), None)
        if word and not any(set(words(t)) <= have for _, near, _ in SENSES[word] for t in near):
            return {"word": c["label"], "key": word, "options": [m for m, _, _ in SENSES[word]]}
    return None


def pick(key: str):
    """'emergence:0' -> (words that fit, words that don't), or None."""
    word, _, n = str(key or "").partition(":")
    if word in SENSES and n.isdigit() and int(n) < len(SENSES[word]):
        _, near, far = SENSES[word][int(n)]
        return near, far
    return None


def _at(seq: list[str], hay: list[str]) -> int:
    n = len(seq)
    return next((i for i in range(len(hay) - n + 1) if hay[i:i + n] == seq), -1)


_LOOSE = re.compile(r"\b([^\W_]+)-(borne|transmitted|related|associated|based|derived)\b", re.I)


def judge(rec: dict, found: list[dict], sense=None) -> dict:
    """Which ideas this record mentions, and a number to sort by."""
    title, body = words(rec["title"]), words(rec.get("abstract"))
    seen = [(title, _written(rec["title"])), (body, _written(rec.get("abstract")))]
    loose = {stem(m.group(1)) for m in _LOOSE.finditer(rec["title"])}
    has, lacks, total, places = [], [], 0.0, []
    for c in found:
        got, found_as = 0.0, None
        for n, form in enumerate(c["stems"]):
            k = 1 if n == 0 else .9
            at = _at(form, title)
            if at >= 0:
                got = max(got, k * (.6 if form[-1] in loose else 1))
                places.append(at)
            elif _at(form, body) >= 0:
                got = max(got, .5 * k)
            for stems, raw in seen:                                    # the words that are really there, what was typed first
                if found_as is None and (i := _at(form, stems)) >= 0:
                    found_as = " ".join(raw[i:i + len(form)])
        total += got
        (has if got else lacks).append(found_as if got else c["label"])
    n = len(found) or 1
    score = total / n
    if len(found) > 1 and len(places) >= len(found) and max(places) - min(places) <= 5:
        score += .15
    if sense:
        both = title + body
        near, far = (any(_at(words(t), both) >= 0 for t in xs) for xs in sense)
        score += .2 if near and not far else 0 if near else -.4 if far else -.05
        if far and not near:
            lacks = lacks + ["the meaning you chose"]
    share = len(has) / n
    return {"score": round(score, 4), "close": (share == 1 if n < 4 else share >= .75) and "the meaning you chose" not in lacks, "has": has, "lacks": lacks, "title_only": not rec.get("abstract")}


def order(rows: list[dict], found: list[dict], sense=None) -> list[dict]:
    """rows come in the databases' own joint order, which settles ties."""
    n = max(len(rows), 1)
    scored = []
    for i, r in enumerate(rows):
        m = judge(r, found, sense)
        scored.append((not m["close"], -(m["score"] + .1 * (1 - i / n)), i, {**r, "match": {k: m[k] for k in ("close", "has", "lacks", "title_only")}}))
    return [x[3] for x in sorted(scored, key=lambda x: x[:3])]


def author_is(rec: dict, name: str) -> bool:
    want = {w for w in re.findall(r"[^\W\d_]+", name.lower()) if len(w) > 1}
    return bool(want) and any(want <= set(re.findall(r"[^\W\d_]+", f"{a['family']} {a.get('given') or ''}".lower())) or a["family"].lower() in want for a in rec["authors"])


def journal_is(rec: dict, name: str) -> bool:
    want = [w for w in words(name) if w not in ("the", "of", "and", "journal")] or words(name)
    return bool(want) and set(want) <= set(words(rec.get("container")))
