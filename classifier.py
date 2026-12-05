# -*- coding: utf-8 -*-
"""
المصنّف الذكي: يقرأ محتوى الملف ويقرر هل هو محاضرة أم بحث،
وما المادة أو المجال، وما نوعه (نظري/عملي، مقالة/رسالة جامعية).
"""

import json
import re
import unicodedata
import zipfile
from pathlib import Path

try:
    from pypdf import PdfReader
    HAS_PDF = True
except Exception:  # المكتبة غير مثبتة: نعتمد على اسم الملف فقط
    HAS_PDF = False

LECTURES = "محاضرات"
RESEARCH = "بحوث"
GENERAL_SUBJECT = "مواد عامة"
GENERAL_FIELD = "مجالات عامة"
THEORY, LAB = "نظري", "عملي"
ARTICLE, THESIS = "مقالات وبحوث منشورة", "رسائل وأطاريح جامعية"

# الامتدادات التي نفحص محتواها
CONTENT_EXT = {".pdf", ".docx", ".pptx", ".txt", ".md", ".odt", ".odp"}
# امتدادات أكاديمية قديمة نحكم عليها من اسمها فقط
NAME_ONLY_EXT = {".doc", ".ppt", ".rtf"}
ACADEMIC_EXT = CONTENT_EXT | NAME_ONLY_EXT

MAX_CHARS = 25000
MAX_PDF_PAGES = 6
MAX_SLIDES = 20

# ------------------------------------------------------------------
# الكلمات الدالة (الوزن بين قوسين)
# ------------------------------------------------------------------
LECTURE_TERMS = {
    "lecture": 3, "lectures": 3, "lec": 2, "محاضره": 3, "المحاضره": 3, "محاضرات": 3,
    "lesson": 2, "الدرس": 2, "chapter": 2, "الفصل": 1, "week": 1, "الاسبوع": 1,
    "course": 1, "المقرر": 2, "الماده": 1, "stage": 1, "المرحله": 2, "semester": 1,
    "department": 1, "قسم": 1, "university": 1, "جامعه": 1, "college": 1, "كليه": 1,
    "instructor": 2, "lecturer": 2, "objectives": 1, "اهداف المحاضره": 3,
    "outline": 1, "tutorial": 2, "exercise": 1, "exercises": 1, "تمارين": 2,
    "homework": 2, "quiz": 2, "اسئله": 1, "مدرس": 1, "م.م": 2, "assistant lecturer": 3,
}
RESEARCH_TERMS = {
    "abstract": 4, "الخلاصه": 3, "الملخص": 2, "keywords": 3, "الكلمات المفتاحيه": 4,
    "related work": 3, "literature review": 3, "methodology": 2, "منهجيه البحث": 3,
    "results and discussion": 3, "conclusion": 1, "الاستنتاجات": 2, "references": 2,
    "المصادر": 1, "المراجع": 1, "doi": 4, "journal": 3, "مجله": 2, "conference": 2,
    "proceedings": 3, "et al": 3, "ieee": 2, "elsevier": 3, "springer": 3, "issn": 3,
    "received": 1, "accepted": 1, "published": 1, "copyright": 1, "corresponding author": 3,
    "thesis": 4, "dissertation": 4, "رساله ماجستير": 4, "اطروحه": 4, "اطروحه دكتوراه": 4,
    "submitted in partial fulfillment": 5, "supervisor": 2, "المشرف": 2, "بحث": 1, "البحث": 1,
}
LAB_TERMS = {
    "lab": 3, "laboratory": 3, "practical": 3, "experiment": 2, "مختبر": 3,
    "الجانب العملي": 3, "المحاضره العمليه": 3, "التجربه": 2, "تجربه": 2,
    "lab report": 3, "worksheet": 2,
}
THESIS_TERMS = {
    "thesis": 3, "dissertation": 3, "رساله ماجستير": 3, "اطروحه": 3, "master of science": 2,
    "doctor of philosophy": 3, "submitted in partial fulfillment": 3, "supervisor": 1,
    "المشرف": 1, "رساله مقدمه": 3,
}

DEFAULT_SUBJECTS = {
    "الشبكات": ["network", "networking", "tcp", "udp", "osi", "router", "routing", "ethernet",
                "ip address", "subnet", "lan", "wan", "protocol", "شبكات", "الشبكه", "بروتوكول"],
    "الأمن السيبراني": ["security", "cyber", "encryption", "cryptography", "malware", "firewall",
                        "attack", "vulnerability", "authentication", "penetration", "phishing",
                        "امن", "التشفير", "الاختراق", "هجوم", "السيبراني", "الثغرات"],
    "البرمجة": ["programming", "python", "java", "c++", "function", "variable", "loop",
                "object oriented", "compiler", "syntax", "برمجه", "داله", "متغير", "البرنامج"],
    "قواعد البيانات": ["database", "sql", "query", "relational", "normalization", "primary key",
                       "dbms", "قواعد البيانات", "قاعده بيانات", "الاستعلام"],
    "الذكاء الاصطناعي": ["artificial intelligence", "machine learning", "deep learning",
                         "neural network", "nlp", "natural language", "dataset", "training",
                         "transformer", "classification", "الذكاء الاصطناعي", "تعلم الاله",
                         "التعلم العميق", "الشبكات العصبيه", "معالجه اللغه"],
    "هياكل البيانات والخوارزميات": ["data structure", "algorithm", "linked list", "stack", "queue",
                                    "binary tree", "graph", "sorting", "complexity", "هياكل البيانات",
                                    "الخوارزميات", "المكدس", "الطابور", "الفرز"],
    "أنظمة التشغيل": ["operating system", "process", "thread", "scheduling", "kernel",
                      "memory management", "deadlock", "انظمه التشغيل", "نظام التشغيل", "الجدوله"],
    "معمارية الحاسوب والإلكترونيات": ["computer architecture", "logic gate", "circuit",
                                      "microprocessor", "cpu", "register", "flip flop",
                                      "digital logic", "transistor", "البوابات المنطقيه",
                                      "الدوائر", "المعالج", "المسجلات"],
    "الروبوتات والتحكم": ["robot", "robotics", "kinematics", "actuator", "sensor",
                          "control system", "pid", "arduino", "servo", "الروبوت",
                          "الروبوتات", "التحكم", "المستشعر"],
    "الرياضيات": ["calculus", "matrix", "linear algebra", "equation", "integral", "derivative",
                  "probability", "statistics", "discrete mathematics", "التفاضل", "التكامل",
                  "المصفوفات", "الاحتماليه", "الاحصاء", "معادله"],
    "هندسة البرمجيات والويب": ["software engineering", "requirements", "uml", "agile", "scrum",
                               "html", "css", "javascript", "web", "هندسه البرمجيات",
                               "تطوير الويب", "المتطلبات"],
}

SUBJECTS_FILE = Path.home() / ".file_organizer_subjects.json"


# ------------------------------------------------------------------
# تطبيع النص العربي والإنجليزي
# ------------------------------------------------------------------
_TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟـ]")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = _TASHKEEL.sub("", text)
    text = (text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
                .replace("ى", "ي").replace("ة", "ه"))
    return re.sub(r"\s+", " ", text)


def load_subjects():
    """يحمّل المواد من ملف المستخدم، وينشئه بالقيم الافتراضية أول مرة."""
    try:
        if SUBJECTS_FILE.exists():
            data = json.loads(SUBJECTS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                return {str(k): [str(w) for w in v] for k, v in data.items()}
    except (OSError, ValueError):
        pass
    save_subjects(DEFAULT_SUBJECTS)
    return dict(DEFAULT_SUBJECTS)


def save_subjects(subjects):
    try:
        SUBJECTS_FILE.write_text(json.dumps(subjects, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    except OSError:
        pass


# ------------------------------------------------------------------
# استخراج النص
# ------------------------------------------------------------------
def _xml_text(raw: bytes) -> str:
    s = raw.decode("utf-8", "ignore")
    s = re.sub(r"</(a:p|w:p|text:p)>", "\n", s)
    return re.sub(r"<[^>]+>", " ", s)


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            if not HAS_PDF:
                return ""
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception:
                    return ""
            parts, meta = [], reader.metadata or {}
            for key in ("/Title", "/Subject", "/Keywords"):
                if meta.get(key):
                    parts.append(str(meta.get(key)))
            for page in reader.pages[:MAX_PDF_PAGES]:
                parts.append(page.extract_text() or "")
                if sum(map(len, parts)) > MAX_CHARS:
                    break
            return "\n".join(parts)[:MAX_CHARS]

        if ext in {".docx", ".pptx", ".odt", ".odp"}:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if ext == ".docx":
                    targets = ["word/document.xml"]
                elif ext == ".pptx":
                    slides = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                                    key=lambda n: int(re.findall(r"\d+", n)[-1]))
                    targets = slides[:MAX_SLIDES]
                else:
                    targets = ["content.xml"]
                targets = [t for t in targets if t in names]
                if "docProps/core.xml" in names:
                    targets.insert(0, "docProps/core.xml")
                text = "\n".join(_xml_text(z.read(t)) for t in targets)
                return text[:MAX_CHARS]

        if ext in {".txt", ".md"}:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read(MAX_CHARS)
    except Exception:
        return ""
    return ""


# ------------------------------------------------------------------
# حساب الدرجات
# ------------------------------------------------------------------
_pattern_cache = {}


def _count(term: str, text: str) -> int:
    term = normalize(term)
    pat = _pattern_cache.get(term)
    if pat is None:
        if re.search(r"[a-z]", term):
            pat = re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])")
        else:  # العربية: مطابقة جزئية تسمح بالسوابق مثل (و، ب، لل)
            pat = re.compile(re.escape(term))
        _pattern_cache[term] = pat
    return len(pat.findall(text))


def score(terms: dict, text: str, cap=4) -> int:
    return sum(w * min(_count(t, text), cap) for t, w in terms.items())


def best_subject(text: str, subjects: dict):
    best, best_score = None, 0
    for name, words in subjects.items():
        s = sum(min(_count(w, text), 5) * (2 if " " in w.strip() else 1) for w in words)
        if s > best_score:
            best, best_score = name, s
    return (best, best_score) if best_score >= 3 else (None, best_score)


def classify(path: Path, subjects: dict):
    """
    يعيد None إن لم يكن الملف محاضرة ولا بحثاً،
    وإلا يعيد (قائمة أجزاء المسار، وصف عربي، النوع 'lecture' أو 'research').
    """
    ext = path.suffix.lower()
    if ext not in ACADEMIC_EXT:
        return None

    name = normalize(re.sub(r"[_\-.]+", " ", path.stem))
    body = normalize(extract_text(path)) if ext in CONTENT_EXT else ""
    # بعض ملفات PDF العربية تُستخرج معكوسة الاتجاه، فنضيف النسخة المعكوسة
    if re.search(r"[؀-ۿ]", body):
        body = body + " \n " + body[::-1]

    # اسم الملف دليل قوي، لذا نضاعف وزنه
    lab = score(LAB_TERMS, body) + 3 * score(LAB_TERMS, name, cap=1)
    # أوراق المختبر والتجارب العملية جزء من المحاضرات
    lec = score(LECTURE_TERMS, body) + 3 * score(LECTURE_TERMS, name, cap=1) + lab
    res = score(RESEARCH_TERMS, body) + 3 * score(RESEARCH_TERMS, name, cap=1)
    if ext in {".pptx", ".ppt", ".odp"}:
        lec += 4  # العروض التقديمية غالباً محاضرات
    if re.search(r"(?<![a-z])(lec|lecture|ch|chapter)\s*\d+", name) or re.search(r"محاضره\s*\d+", name):
        lec += 6

    if max(lec, res) < 5:
        return None

    full = name + " \n " + body
    subject, _ = best_subject(full, subjects)

    if res > lec:
        field = subject or GENERAL_FIELD
        kind = THESIS if score(THESIS_TERMS, full) >= 4 else ARTICLE
        return [RESEARCH, field, kind], f"بحث • {field} • {kind}", "research"

    subj = subject or GENERAL_SUBJECT
    kind = LAB if lab >= 6 else THEORY
    return [LECTURES, subj, kind], f"محاضرة • {subj} • {kind}", "lecture"
