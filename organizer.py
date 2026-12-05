# -*- coding: utf-8 -*-
"""
منظّم الملفات - أداة لترتيب فوضى الحاسوب
يعزل المحاضرات والبحوث بقراءة محتواها (حسب المادة والنوع)،
ويرتّب باقي الملفات حسب النوع، ويكتشف المكررات،
ويدعم المعاينة قبل التنفيذ والتراجع الكامل.

التشغيل:  python organizer.py
يحتاج Python 3.8+، ومكتبة pypdf لقراءة ملفات PDF (pip install pypdf).
"""

import hashlib
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import classifier

APP_VERSION = "1.1"

# ------------------------------------------------------------------
# تصنيفات الملفات حسب الامتداد
# ------------------------------------------------------------------
CATEGORIES = {
    "صور": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".tif",
            ".tiff", ".ico", ".heic", ".raw", ".psd", ".ai"},
    "فيديو": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
              ".3gp", ".mpeg", ".mpg"},
    "صوتيات": {".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a", ".wma", ".opus"},
    "مستندات PDF": {".pdf"},
    "مستندات Word": {".doc", ".docx", ".odt", ".rtf"},
    "جداول Excel": {".xls", ".xlsx", ".xlsm", ".ods", ".csv"},
    "عروض PowerPoint": {".ppt", ".pptx", ".odp", ".key"},
    "نصوص": {".txt", ".md", ".log", ".tex", ".bib"},
    "كتب إلكترونية": {".epub", ".mobi", ".azw3", ".djvu"},
    "مضغوطات": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"},
    "برامج": {".exe", ".msi", ".apk", ".dmg", ".deb", ".rpm", ".appimage", ".bat"},
    "برمجة": {".py", ".ipynb", ".js", ".ts", ".html", ".css", ".php", ".java",
              ".c", ".cpp", ".h", ".cs", ".json", ".xml", ".yml", ".yaml",
              ".sql", ".sh", ".r", ".m", ".go", ".rs", ".kt", ".dart"},
    "خطوط": {".ttf", ".otf", ".woff", ".woff2"},
}
OTHER = "أخرى"
DUPLICATES = "مكررات"
LOG_NAME = ".organizer_log.json"

EXT_MAP = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}
MANAGED_DIRS = set(CATEGORIES) | {OTHER, DUPLICATES, classifier.LECTURES,
                                    classifier.RESEARCH}

# ملفات النظام التي لا نلمسها
SKIP_FILES = {"desktop.ini", "thumbs.db", ".ds_store", LOG_NAME}
TEMP_EXT = {".tmp", ".crdownload", ".part", ".partial", ".download"}


# ------------------------------------------------------------------
# المنطق الأساسي (مستقل عن الواجهة)
# ------------------------------------------------------------------
def category_of(path: Path) -> str:
    return EXT_MAP.get(path.suffix.lower(), OTHER)


def file_hash(path: Path, chunk=1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def unique_target(target: Path, reserved: set) -> Path:
    """يضيف (1)، (2)... إذا كان الاسم مستخدماً."""
    if not target.exists() and target not in reserved:
        return target
    stem, suffix, parent = target.stem, target.suffix, target.parent
    i = 1
    while True:
        cand = parent / f"{stem} ({i}){suffix}"
        if not cand.exists() and cand not in reserved:
            return cand
        i += 1


def collect_files(root: Path, recursive: bool):
    """يجمع الملفات مع تجاهل المخفية وملفات النظام والمجلدات المنظَّمة سابقاً."""
    files = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            dp = Path(dirpath)
            # لا ندخل المجلدات التي أنشأتها الأداة في الجذر، ولا المخفية
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(".")
                           and not (dp == root and d in MANAGED_DIRS)]
            for name in filenames:
                files.append(dp / name)
    else:
        files = [p for p in root.iterdir() if p.is_file()]

    result = []
    for p in files:
        n = p.name.lower()
        if n.startswith(".") or n.startswith("~$") or n in SKIP_FILES:
            continue
        if p.suffix.lower() in TEMP_EXT or p.is_symlink():
            continue
        result.append(p)
    return result


def build_plan(root, recursive=False, by_date=False, find_dups=True,
               progress=None, smart=True, academic_only=False, subjects=None):
    """
    يبني خطة النقل بدون تنفيذ أي شيء.
    يعيد قائمة من (المصدر، الهدف، السبب، الوصف).
    السبب: lecture | research | duplicate | type
    """
    root = Path(root)
    files = collect_files(root, recursive)
    plan, reserved, seen_hashes = [], set(), {}
    if smart and subjects is None:
        subjects = classifier.load_subjects()

    # ترتيب ثابت: الأقدم أولاً، حتى يبقى الأصل ويُعزل المكرر الأحدث
    files.sort(key=lambda p: (p.stat().st_mtime, str(p)))

    # تجميع حسب الحجم أولاً لتسريع كشف المكررات
    size_count = {}
    if find_dups:
        for p in files:
            size_count[p.stat().st_size] = size_count.get(p.stat().st_size, 0) + 1

    total = len(files)
    for i, src in enumerate(files, 1):
        if progress:
            progress(i, total)
        try:
            st = src.stat()
        except OSError:
            continue

        reason = "type"
        if find_dups and st.st_size > 0 and size_count.get(st.st_size, 0) > 1:
            try:
                h = file_hash(src)
            except OSError:
                h = None
            if h:
                if h in seen_hashes:
                    reason = "duplicate"
                else:
                    seen_hashes[h] = src

        result = None
        if smart and reason != "duplicate":
            result = classifier.classify(src, subjects)

        if reason == "duplicate":
            if academic_only and not (smart and classifier.classify(src, subjects)):
                continue
            dest_dir, label = root / DUPLICATES, "مكرر"
        elif result:
            parts, label, reason = result
            dest_dir = root.joinpath(*parts)
        else:
            if academic_only:
                continue  # وضع المحاضرات والبحوث فقط: نترك باقي الملفات
            dest_dir = root / category_of(src)
            label = category_of(src)
            if by_date:
                d = datetime.fromtimestamp(st.st_mtime)
                dest_dir = dest_dir / f"{d.year}" / f"{d.month:02d}"

        target = dest_dir / src.name
        if target.resolve() == src.resolve():
            continue  # الملف في مكانه الصحيح أصلاً
        target = unique_target(target, reserved)
        reserved.add(target)
        plan.append((src, target, reason, label))
    return plan


def execute_plan(root, plan, progress=None):
    """ينفّذ الخطة ويحفظ سجلاً للتراجع. يعيد (عدد الناجح، قائمة الأخطاء)."""
    root = Path(root)
    log_path = root / LOG_NAME
    history = []
    if log_path.exists():
        try:
            history = json.loads(log_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            history = []

    moves, errors = [], []
    total = len(plan)
    for i, (src, dst, *_rest) in enumerate(plan, 1):
        if progress:
            progress(i, total)
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst = unique_target(dst, set())
            shutil.move(str(src), str(dst))
            moves.append({"from": str(src), "to": str(dst)})
        except Exception as e:  # ملف مفتوح أو بلا صلاحية
            errors.append(f"{src.name}: {e}")

    if moves:
        history.append({"time": datetime.now().isoformat(timespec="seconds"),
                        "moves": moves})
        log_path.write_text(json.dumps(history, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        hide_file(log_path)
    return len(moves), errors


def undo_last(root):
    """يعيد آخر عملية ترتيب كما كانت. يعيد (عدد المُستعاد، الأخطاء) أو None."""
    root = Path(root)
    log_path = root / LOG_NAME
    if not log_path.exists():
        return None
    try:
        history = json.loads(log_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not history:
        return None

    last = history.pop()
    restored, errors = 0, []
    for m in reversed(last["moves"]):
        src, dst = Path(m["to"]), Path(m["from"])
        try:
            if not src.exists():
                errors.append(f"{src.name}: غير موجود")
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst = unique_target(dst, set())
            shutil.move(str(src), str(dst))
            restored += 1
        except Exception as e:
            errors.append(f"{src.name}: {e}")

    remove_empty_dirs(root)
    if history:
        unhide_file(log_path)
        log_path.write_text(json.dumps(history, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        hide_file(log_path)
    else:
        unhide_file(log_path)
        log_path.unlink()
    return restored, errors


def remove_empty_dirs(root):
    """يحذف المجلدات الفارغة التي أنشأتها الأداة فقط."""
    root = Path(root)
    for name in MANAGED_DIRS:
        d = root / name
        if not d.is_dir():
            continue
        for dirpath, _, _ in sorted(os.walk(d), key=lambda x: -len(x[0])):
            try:
                os.rmdir(dirpath)  # ينجح فقط إن كان فارغاً
            except OSError:
                pass


def hide_file(path):
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)
        except Exception:
            pass


def unhide_file(path):
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x80)
        except Exception:
            pass


def human_size(n):
    for unit in ["B", "KB", "MB", "GB"]:
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ------------------------------------------------------------------
# الواجهة الرسومية
# ------------------------------------------------------------------
def run_gui():
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    BG, CARD, ACCENT, TEXT, MUTED = "#f4f6fb", "#ffffff", "#2b59c3", "#1f2937", "#6b7280"
    FONT = ("Segoe UI", 10)

    app = tk.Tk()
    app.title(f"منظّم الملفات {APP_VERSION}")
    app.geometry("980x700")
    app.minsize(800, 580)
    app.configure(bg=BG)

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD)
    style.configure("TLabel", background=BG, foreground=TEXT, font=FONT)
    style.configure("Card.TLabel", background=CARD, foreground=TEXT, font=FONT)
    style.configure("Title.TLabel", background=BG, foreground=ACCENT,
                    font=("Segoe UI", 16, "bold"))
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=FONT)
    style.configure("TCheckbutton", background=CARD, font=FONT)
    style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"),
                    foreground="white", background=ACCENT, padding=8)
    style.map("Accent.TButton", background=[("active", "#1e46a3"),
                                            ("disabled", "#9aa9cf")])
    style.configure("TButton", font=FONT, padding=8)
    style.configure("Treeview", font=FONT, rowheight=26)
    style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))

    folder = tk.StringVar()
    recursive = tk.BooleanVar(value=False)
    by_date = tk.BooleanVar(value=False)
    find_dups = tk.BooleanVar(value=True)
    smart = tk.BooleanVar(value=True)
    academic_only = tk.BooleanVar(value=False)
    status = tk.StringVar(value="اختر مجلداً للبدء (مثل التنزيلات أو سطح المكتب).")
    state = {"plan": []}

    # ---- العنوان ----
    head = ttk.Frame(app, padding=(16, 14, 16, 4))
    head.pack(fill="x")
    ttk.Label(head, text="🎓  منظّم الملفات", style="Title.TLabel").pack(anchor="e")
    ttk.Label(head, text="يقرأ محتوى ملفاتك فيعزل المحاضرات حسب المادة (نظري/عملي) "
                         "والبحوث حسب المجال (مقالة/رسالة)، ويرتّب الباقي حسب النوع.",
              style="Muted.TLabel").pack(anchor="e")
    if not classifier.HAS_PDF:
        ttk.Label(head, text="تنبيه: مكتبة pypdf غير مثبتة، لذا تُصنَّف ملفات PDF من "
                             "أسمائها فقط (pip install pypdf).",
                  style="Muted.TLabel", foreground="#b45309").pack(anchor="e")

    # ---- بطاقة الإعدادات ----
    card = ttk.Frame(app, style="Card.TFrame", padding=12)
    card.pack(fill="x", padx=16, pady=8)

    row = ttk.Frame(card, style="Card.TFrame")
    row.pack(fill="x")

    def choose():
        d = filedialog.askdirectory(title="اختر المجلد المراد ترتيبه")
        if d:
            folder.set(d)
            clear_preview()
            status.set("اضغط «معاينة» لرؤية ما سيتم قبل التنفيذ.")

    def quick(name):
        p = Path.home() / name
        if p.is_dir():
            folder.set(str(p))
            clear_preview()
            status.set("اضغط «معاينة» لرؤية ما سيتم قبل التنفيذ.")
        else:
            messagebox.showwarning("غير موجود", f"لم أجد المجلد:\n{p}")

    ttk.Button(row, text="اختيار مجلد...", command=choose).pack(side="right")
    entry = ttk.Entry(row, textvariable=folder, font=FONT, justify="left")
    entry.pack(side="right", fill="x", expand=True, padx=8)

    qrow = ttk.Frame(card, style="Card.TFrame")
    qrow.pack(fill="x", pady=(8, 0))
    ttk.Label(qrow, text="اختصارات:", style="Card.TLabel").pack(side="right")
    for label, name in [("التنزيلات", "Downloads"), ("سطح المكتب", "Desktop"),
                        ("المستندات", "Documents")]:
        ttk.Button(qrow, text=label, command=lambda n=name: quick(n)).pack(
            side="right", padx=3)

    opts = ttk.Frame(card, style="Card.TFrame")
    opts.pack(fill="x", pady=(10, 0))
    ttk.Checkbutton(opts, text="تصنيف ذكي: عزل المحاضرات والبحوث حسب محتواها",
                    variable=smart, command=lambda: clear_preview()).pack(anchor="e")
    ttk.Checkbutton(opts, text="ترتيب المحاضرات والبحوث فقط (ترك باقي الملفات مكانها)",
                    variable=academic_only, command=lambda: clear_preview()).pack(anchor="e")
    ttk.Checkbutton(opts, text="عزل الملفات المكررة في مجلد «مكررات»",
                    variable=find_dups, command=lambda: clear_preview()).pack(anchor="e")
    ttk.Checkbutton(opts, text="تقسيم إضافي حسب السنة والشهر",
                    variable=by_date, command=lambda: clear_preview()).pack(anchor="e")
    ttk.Checkbutton(opts, text="تضمين الملفات داخل المجلدات الفرعية (بحذر)",
                    variable=recursive, command=lambda: clear_preview()).pack(anchor="e")

    # ---- الأزرار ----
    btns = ttk.Frame(app, padding=(16, 0))
    btns.pack(fill="x")
    b_preview = ttk.Button(btns, text="👁  معاينة")
    b_run = ttk.Button(btns, text="✔  ترتيب الآن", style="Accent.TButton",
                       state="disabled")
    b_undo = ttk.Button(btns, text="↶  تراجع عن آخر ترتيب")
    b_subjects = ttk.Button(btns, text="📚  المواد والكلمات الدالة")
    b_preview.pack(side="right")
    b_run.pack(side="right", padx=8)
    b_undo.pack(side="left")
    b_subjects.pack(side="left", padx=8)

    # ---- جدول المعاينة ----
    table_frame = ttk.Frame(app, padding=(16, 8))
    table_frame.pack(fill="both", expand=True)
    cols = ("dest", "label", "size", "name")
    tree = ttk.Treeview(table_frame, columns=cols, show="headings")
    tree.heading("name", text="الملف", anchor="e")
    tree.heading("size", text="الحجم", anchor="center")
    tree.heading("label", text="التصنيف", anchor="e")
    tree.heading("dest", text="سيُنقل إلى", anchor="e")
    tree.column("name", width=290, anchor="e")
    tree.column("size", width=80, anchor="center")
    tree.column("label", width=260, anchor="e")
    tree.column("dest", width=280, anchor="e")
    tree.tag_configure("dup", foreground="#b45309")
    tree.tag_configure("lecture", foreground="#1d4ed8")
    tree.tag_configure("research", foreground="#047857")
    sb = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    sb.pack(side="left", fill="y")
    tree.pack(side="left", fill="both", expand=True)

    # ---- شريط الحالة ----
    foot = ttk.Frame(app, padding=(16, 4, 16, 12))
    foot.pack(fill="x")
    bar = ttk.Progressbar(foot, mode="determinate")
    bar.pack(fill="x")
    ttk.Label(foot, textvariable=status, style="Muted.TLabel").pack(anchor="e", pady=(4, 0))

    # ---- الوظائف ----
    def clear_preview():
        state["plan"] = []
        tree.delete(*tree.get_children())
        b_run.configure(state="disabled")

    def set_busy(busy):
        s = "disabled" if busy else "normal"
        b_preview.configure(state=s)
        b_undo.configure(state=s)
        if busy:
            b_run.configure(state="disabled")

    def prog(i, total):
        app.after(0, lambda: (bar.configure(maximum=max(total, 1), value=i)))

    def valid_root():
        p = folder.get().strip()
        if not p or not Path(p).is_dir():
            messagebox.showwarning("تنبيه", "اختر مجلداً صحيحاً أولاً.")
            return None
        root = Path(p).resolve()
        if root == Path(root.anchor) or root == Path.home():
            messagebox.showerror("مرفوض", "لأمانك، لا يمكن ترتيب جذر القرص أو مجلد "
                                 "المستخدم بالكامل. اختر مجلداً محدداً مثل التنزيلات.")
            return None
        for sysdir in ("windows", "program files", "program files (x86)",
                       "programdata", "appdata", "system32"):
            if sysdir in [part.lower() for part in root.parts]:
                messagebox.showerror("مرفوض", "هذا مجلد نظام أو برامج، "
                                     "وترتيبه قد يعطّل البرامج.")
                return None
        return root

    def preview():
        root = valid_root()
        if not root:
            return
        clear_preview()
        set_busy(True)
        status.set("جارٍ الفحص...")

        def work():
            try:
                plan = build_plan(root, recursive.get(), by_date.get(),
                                  find_dups.get(), prog, smart=smart.get(),
                                  academic_only=academic_only.get() and smart.get())
                app.after(0, lambda: show_plan(root, plan))
            except Exception as e:
                err = str(e)
                app.after(0, lambda: (set_busy(False),
                                      messagebox.showerror("خطأ", err)))
        threading.Thread(target=work, daemon=True).start()

    def show_plan(root, plan):
        set_busy(False)
        state["plan"] = plan
        counts, total_size = {"lecture": 0, "research": 0, "duplicate": 0, "type": 0}, 0
        # المحاضرات والبحوث أولاً في الجدول
        order = {"lecture": 0, "research": 1, "duplicate": 2, "type": 3}
        for src, dst, reason, label in sorted(plan, key=lambda x: (order[x[2]], str(x[1]))):
            try:
                size = src.stat().st_size
            except OSError:
                size = 0
            total_size += size
            counts[reason] += 1
            rel = str(dst.parent.relative_to(root)).replace(os.sep, " ← ")
            tag = {"duplicate": "dup", "lecture": "lecture",
                   "research": "research"}.get(reason, "")
            tree.insert("", "end", values=(rel, label, human_size(size), src.name),
                        tags=(tag,) if tag else ())
        if not plan:
            status.set("✓ لا يوجد ما يُنقل، المجلد مرتّب أصلاً.")
            return
        msg = (f"{len(plan)} ملف ({human_size(total_size)}) — "
               f"محاضرات: {counts['lecture']} • بحوث: {counts['research']} • "
               f"مكررات: {counts['duplicate']} • ملفات أخرى: {counts['type']}")
        status.set(msg)
        b_run.configure(state="normal")

    def run():
        root = valid_root()
        plan = state["plan"]
        if not root or not plan:
            return
        if not messagebox.askyesno("تأكيد", f"سيتم نقل {len(plan)} ملف.\n"
                                   "يمكنك التراجع لاحقاً. هل تريد المتابعة؟"):
            return
        set_busy(True)
        status.set("جارٍ الترتيب...")

        def work():
            ok, errors = execute_plan(root, plan, prog)
            app.after(0, lambda: done(ok, errors))
        threading.Thread(target=work, daemon=True).start()

    def done(ok, errors):
        set_busy(False)
        clear_preview()
        status.set(f"✓ تم ترتيب {ok} ملف بنجاح.")
        if errors:
            messagebox.showwarning("بعض الملفات لم تُنقل",
                                   "قد تكون مفتوحة في برنامج آخر:\n\n" +
                                   "\n".join(errors[:15]))
        else:
            messagebox.showinfo("تم", f"تم ترتيب {ok} ملف بنجاح ✓")

    def undo():
        p = folder.get().strip()
        if not p or not Path(p).is_dir():
            messagebox.showwarning("تنبيه", "اختر المجلد الذي رتّبته سابقاً.")
            return
        if not messagebox.askyesno("تراجع", "إعادة الملفات إلى أماكنها قبل آخر ترتيب؟"):
            return
        res = undo_last(p)
        clear_preview()
        if res is None:
            messagebox.showinfo("تراجع", "لا توجد عملية سابقة للتراجع عنها في هذا المجلد.")
            return
        restored, errors = res
        status.set(f"↶ تمت إعادة {restored} ملف إلى مكانه الأصلي.")
        if errors:
            messagebox.showwarning("تنبيه", "\n".join(errors[:15]))
        else:
            messagebox.showinfo("تم", f"تمت إعادة {restored} ملف ✓")

    def edit_subjects():
        """نافذة لإضافة المواد وتعديل كلماتها الدالة."""
        subjects = classifier.load_subjects()
        win = tk.Toplevel(app)
        win.title("المواد والكلمات الدالة")
        win.geometry("700x480")
        win.configure(bg=BG)
        win.transient(app)

        ttk.Label(win, text="لكل مادة كلمات دالة تظهر في محاضراتها أو بحوثها "
                            "(عربي أو إنجليزي، افصل بينها بفاصلة).",
                  style="Muted.TLabel").pack(anchor="e", padx=12, pady=(12, 6))
        body = ttk.Frame(win, padding=12)
        body.pack(fill="both", expand=True)

        lst = tk.Listbox(body, font=FONT, width=28, exportselection=False,
                         justify="right")
        lst.pack(side="right", fill="y")
        right = ttk.Frame(body, padding=(0, 0, 12, 0))
        right.pack(side="right", fill="both", expand=True)
        name_var = tk.StringVar()
        ttk.Label(right, text="اسم المادة:").pack(anchor="e")
        ttk.Entry(right, textvariable=name_var, font=FONT, justify="right").pack(fill="x")
        ttk.Label(right, text="الكلمات الدالة:").pack(anchor="e", pady=(8, 0))
        words_txt = tk.Text(right, font=FONT, height=10, wrap="word")
        words_txt.pack(fill="both", expand=True)

        def refresh(select=None):
            lst.delete(0, "end")
            for n in subjects:
                lst.insert("end", n)
            if select in subjects:
                i = list(subjects).index(select)
                lst.selection_set(i)
                lst.see(i)

        def on_select(_=None):
            sel = lst.curselection()
            if not sel:
                return
            n = lst.get(sel[0])
            name_var.set(n)
            words_txt.delete("1.0", "end")
            words_txt.insert("1.0", "، ".join(subjects[n]))

        def save_current():
            n = name_var.get().strip()
            words = [w.strip() for w in
                     words_txt.get("1.0", "end").replace("،", ",").split(",") if w.strip()]
            if not n or not words:
                messagebox.showwarning("تنبيه", "اكتب اسم المادة وكلمة دالة واحدة على الأقل.",
                                       parent=win)
                return
            sel = lst.curselection()
            old = lst.get(sel[0]) if sel else None
            if old and old != n and old in subjects:
                del subjects[old]
            subjects[n] = words
            classifier.save_subjects(subjects)
            refresh(n)
            clear_preview()

        def new_subject():
            lst.selection_clear(0, "end")
            name_var.set("")
            words_txt.delete("1.0", "end")

        def delete_subject():
            sel = lst.curselection()
            if not sel:
                return
            n = lst.get(sel[0])
            if messagebox.askyesno("حذف", f"حذف مادة «{n}»؟", parent=win):
                del subjects[n]
                classifier.save_subjects(subjects)
                new_subject()
                refresh()
                clear_preview()

        def reset_defaults():
            if messagebox.askyesno("استعادة", "استعادة قائمة المواد الافتراضية؟",
                                   parent=win):
                subjects.clear()
                subjects.update(classifier.DEFAULT_SUBJECTS)
                classifier.save_subjects(subjects)
                new_subject()
                refresh()
                clear_preview()

        lst.bind("<<ListboxSelect>>", on_select)
        bar_ = ttk.Frame(win, padding=(12, 0, 12, 12))
        bar_.pack(fill="x")
        ttk.Button(bar_, text="💾 حفظ المادة", style="Accent.TButton",
                   command=save_current).pack(side="right")
        ttk.Button(bar_, text="➕ مادة جديدة", command=new_subject).pack(side="right", padx=6)
        ttk.Button(bar_, text="🗑 حذف", command=delete_subject).pack(side="right")
        ttk.Button(bar_, text="استعادة الافتراضي", command=reset_defaults).pack(side="left")
        refresh()

    b_preview.configure(command=preview)
    b_run.configure(command=run)
    b_undo.configure(command=undo)
    b_subjects.configure(command=edit_subjects)

    # فحص آلي أثناء البناء: يفتح الواجهة ونافذة المواد ثم يغلقها
    if os.environ.get("FILE_ORGANIZER_SMOKE"):
        folder.set(os.environ["FILE_ORGANIZER_SMOKE"])
        app.after(300, edit_subjects)
        app.after(600, preview)
        app.after(6000, app.destroy)

    app.mainloop()


# ------------------------------------------------------------------
# وضع سطر الأوامر (اختياري)
#   python organizer.py "C:\Users\me\Downloads"            -> معاينة
#   python organizer.py "C:\Users\me\Downloads" --apply    -> تنفيذ
#   python organizer.py "C:\Users\me\Downloads" --undo     -> تراجع
#   خيارات إضافية: --date  --recursive  --no-dups  --no-smart  --academic-only
# ------------------------------------------------------------------
def run_cli(args):
    # طرفية Windows لا تعرض العربية افتراضياً، فنحوّل المخرجات إلى UTF-8
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stdout is None:  # نسخة exe بلا نافذة طرفية
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    root = Path(args[0]).resolve()
    if not root.is_dir():
        print("المجلد غير موجود:", root)
        return 1
    if "--undo" in args:
        res = undo_last(root)
        print("لا توجد عملية للتراجع." if res is None else f"أُعيد {res[0]} ملف.")
        return 0
    plan = build_plan(root, "--recursive" in args, "--date" in args,
                      "--no-dups" not in args, smart="--no-smart" not in args,
                      academic_only="--academic-only" in args)
    for src, dst, reason, label in plan:
        print(f"{src.name}  ->  {dst.parent.relative_to(root)}   [{label}]")
    print(f"\nالمجموع: {len(plan)} ملف")
    if "--apply" in args and plan:
        ok, errors = execute_plan(root, plan)
        print(f"تم نقل {ok} ملف.")
        for e in errors:
            print("  خطأ:", e)
    elif plan:
        print("(معاينة فقط — أضف --apply للتنفيذ)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(run_cli(sys.argv[1:]))
    run_gui()
