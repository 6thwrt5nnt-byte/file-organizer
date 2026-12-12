"""مخطِّط LED — نقطة تشغيل البرنامج."""
import os
import sys
import traceback


def _log_path():
    from ledplanner.library import settings_dir
    return os.path.join(settings_dir(), "error.log")


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("LEDPlanner")
    app.setOrganizationName("LEDPlanner")
    app.setLayoutDirection(Qt.RightToLeft)
    app.setStyle("Fusion")

    fams = set(QFontDatabase.families())
    for fam in ("Segoe UI", "Tahoma", "Arial", "DejaVu Sans"):
        if fam in fams:
            app.setFont(QFont(fam, 10))
            break

    pal = app.palette()
    pal.setColor(QPalette.Highlight, QColor("#E67E22"))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.Link, QColor("#D35400"))
    pal.setColor(QPalette.Window, QColor("#F7F5F2"))
    app.setPalette(pal)
    from ledplanner.theme import STYLE
    app.setStyleSheet(STYLE)
    from PySide6.QtGui import QIcon
    ico = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "app.ico")
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))

    def excepthook(t, v, tb):
        text = "".join(traceback.format_exception(t, v, tb))
        try:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except Exception:
            pass
        try:
            QMessageBox.critical(None, "خطأ غير متوقع",
                                 "حدث خطأ غير متوقع، ولم يُغلق البرنامج.\n"
                                 "احفظ عملك. تفاصيل الخطأ محفوظة في:\n" + _log_path() + "\n\n" + str(v))
        except Exception:
            pass
    sys.excepthook = excepthook

    from ledplanner.ui_main import MainWindow
    if len(sys.argv) >= 4 and sys.argv[1] == "--selftest":
        sys.exit(selftest(app, sys.argv[2], sys.argv[3]))
    w = MainWindow()
    w.show()
    # فتح ملف مُمرّر من سطر الأوامر (أو بالسحب على أيقونة البرنامج)
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        p = sys.argv[1]
        if p.lower().endswith(".ledp"):
            w.open_project(p)
        else:
            w.open_design(p)
    sys.exit(app.exec())


def selftest(app, src, out_dir):
    """فحص ذاتي للنسخة المبنية: استيراد ← توزيع ← تقرير ← DXF، والنتيجة في selftest.txt"""
    from ledplanner.importers import import_file
    from ledplanner.geometry import letters_bounds, transform_letters
    from ledplanner.ui_main import MainWindow
    os.makedirs(out_dir, exist_ok=True)
    log = []
    try:
        res = import_file(src)
        w = MainWindow()
        x0, y0, _, _ = letters_bounds(res.letters)
        w.project.letters = transform_letters(res.letters, 1.0, -x0, -y0)
        w.rebuild_scene()
        w.run_layout(False)
        w.update_stats()
        w.export_report(os.path.join(out_dir, "report.pdf"))
        from ledplanner.project import export_dxf, save_project
        w._project_from_widgets()
        export_dxf(w.project, os.path.join(out_dir, "layout.dxf"))
        save_project(w.project, os.path.join(out_dir, "project.ledp"))
        from ledplanner.theme import icon as _icon
        icons_ok = not _icon("led-on").isNull() and not _icon("led-on").pixmap(16, 16).isNull()
        log.append(f"icons={'ok' if icons_ok else 'MISSING'}")
        log.append(f"letters={len(w.project.letters)} modules={w._plan.total_modules} "
                   f"watts={w._plan.total_watts:.1f} psu={w._plan.psu_count}")
        ok = icons_ok and w._plan.total_modules > 0 and os.path.getsize(os.path.join(out_dir, "report.pdf")) > 5000
        log.append("SELFTEST OK" if ok else "SELFTEST FAIL")
        w.dirty = False
        code = 0 if ok else 1
    except Exception:
        log.append(traceback.format_exc())
        log.append("SELFTEST FAIL")
        code = 1
    with open(os.path.join(out_dir, "selftest.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(log))
    return code


if __name__ == "__main__":
    main()
