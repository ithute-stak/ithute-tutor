"""Extractive tutoring from a learner's published classroom texts."""
from collections import Counter
from math import log, sqrt
import re

STOP = set("a an and are as at be by can do does explain for from give how i in is it me of on or please show the to what when where which why with".split())


def tokens(value):
    return Counter(w for w in re.findall(r"\w+", value.casefold()) if w not in STOP)


def passages(lessons, question):
    """Fit a TF-IDF index to the class corpus and rank matching passages by cosine."""
    docs = []
    frequency = Counter()
    for lesson in lessons:
        body = "\n".join(x for x in (lesson.summary,lesson.body) if x)
        for part in re.split(r"\n+|(?<=[.?!])\s+", body[:16000]):
            part = part.strip()[:800]
            if not part:
                continue
            words = tokens(lesson.title + " " + part)
            frequency.update(words.keys())
            docs.append((lesson,part,words))
    query = tokens(question)
    if not docs or not query:
        return []
    weights = {word: 1+log((len(docs)+1)/(n+1)) for word,n in frequency.items()}

    def vector(counts):
        values = {w:(1+log(n))*weights[w] for w,n in counts.items() if w in weights}
        norm = sqrt(sum(x*x for x in values.values())) or 1
        return {w:v/norm for w,v in values.items()}

    q = vector(query)
    matches = []
    for lesson,part,words in docs:
        if not words.keys() & q.keys():
            continue
        v = vector(words)
        score = sum(v.get(k,0)*x for k,x in q.items())
        matches.append((score,dict(lesson_id=lesson.id,title=lesson.title,passage=part)))
    return [m for score,m in sorted(matches,key=lambda pair:-pair[0])[:3]]
