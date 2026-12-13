"""
main.py — графический интерфейс Smart File Organizer (Tkinter + ttk).

Запуск:  py -3 main.py

Здесь только окно и кнопки. Вся работа с файлами лежит в organizer.py.
Долгие операции (анализ, сортировка, поиск дубликатов) выполняются в отдельном
потоке, а результат передаётся окну через очередь (queue) — поэтому окно
не «зависает», а полоска прогресса двигается.
"""

import ctypes
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter import font as tkfont

import organizer as org

APP_TITLE = "Smart File Organizer"
FONT = "Segoe UI"            # основной шрифт (текст, таблицы)
FONT_DISPLAY = FONT          # шрифт заголовков: узкий жирный, выбирается в apply_theme


# =====================================================================
# Оформление: цвета и масштаб
# =====================================================================

class C:
    """Палитра: чёрный фон, белый текст, один красный акцент."""
    BG = "#0a0a0a"            # фон окна, таблиц и вкладок
    SURFACE = "#0a0a0a"       # поверхности (совпадают с фоном — минимализм)
    SURFACE2 = "#161616"      # заголовки групп, «дорожка» диаграммы, поле ошибок
    LINE = "#2c2c2c"          # тонкие линии
    LINE_STRONG = "#5a5a5a"   # линии кнопок
    HOVER = "#1c1c1c"
    TEXT = "#f4f4f4"
    MUTED = "#8c8c8c"
    DISABLED = "#4a4a4a"
    ACCENT = "#ff2d1f"        # красный акцент
    ACCENT_HOVER = "#ff5748"
    ACCENT_PRESSED = "#d11f13"
    ACCENT_DISABLED = "#3a1512"
    ACCENT_DARK = "#5c1b16"
    SELECT = "#2a0f0c"        # выбранная строка таблицы


SCALE = 1.0   # коэффициент масштаба экрана (на мониторах 150% он равен 1.5)


def px(value: float) -> int:
    """Перевести «пиксели при 100%» в реальные пиксели с учётом масштаба экрана."""
    return int(round(value * SCALE))


def enable_dpi_awareness() -> None:
    """Сказать Windows, что программа сама умеет масштабироваться (текст будет чётким)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _colorref(hex_color: str) -> int:
    """'#rrggbb' -> число в формате Windows COLORREF (0x00BBGGRR)."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return (b << 16) | (g << 8) | r


def set_dark_titlebar(window: tk.Misc) -> None:
    """Сделать заголовок окна тёмным (Windows 10/11). Если не получилось — не страшно."""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        set_attr = ctypes.windll.dwmapi.DwmSetWindowAttribute
        one = ctypes.c_int(1)
        for attribute in (20, 19):   # включить тёмный режим заголовка
            if set_attr(hwnd, attribute, ctypes.byref(one), ctypes.sizeof(one)) == 0:
                break
        for attribute, color in ((35, C.BG), (36, C.TEXT)):   # цвет заголовка и текста (Windows 11)
            value = ctypes.c_int(_colorref(color))
            set_attr(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def pick_display_font(root: tk.Tk) -> str:
    """Узкий жирный шрифт для заголовков (есть в Windows 10/11); если нет — обычный."""
    available = set(tkfont.families(root))
    for name in ("Bahnschrift SemiBold Condensed", "Bahnschrift Condensed", "Arial Narrow", "Impact"):
        if name in available:
            return name
    return FONT


def apply_theme(root: tk.Tk) -> None:
    """Настроить стили ttk: чёрный фон, тонкие линии, красный акцент."""
    global FONT_DISPLAY
    FONT_DISPLAY = pick_display_font(root)
    style = ttk.Style(root)
    style.theme_use("clam")   # тема clam лучше всего поддаётся перекраске
    root.configure(bg=C.BG)
    # Шрифт по умолчанию меняем через именованные шрифты Tk. Нельзя использовать
    # option_add("*Font"): он перебивает шрифты, заданные в стилях ttk.
    for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(font_name).configure(family=FONT, size=10)

    style.configure(".", background=C.BG, foreground=C.TEXT, fieldbackground=C.BG,
                    bordercolor=C.LINE, lightcolor=C.BG, darkcolor=C.BG,
                    troughcolor=C.BG, focuscolor=C.BG, font=(FONT, 10))

    # --- Рамки и подписи ---
    style.configure("TFrame", background=C.BG)
    style.configure("Card.TFrame", background=C.BG)
    style.configure("TLabel", background=C.BG, foreground=C.TEXT)
    style.configure("Card.TLabel", background=C.BG)
    style.configure("Muted.TLabel", foreground=C.MUTED)
    style.configure("CardMuted.TLabel", background=C.BG, foreground=C.MUTED)
    style.configure("Title.TLabel", font=(FONT_DISPLAY, 34))
    style.configure("Subtitle.TLabel", foreground=C.MUTED, font=(FONT, 10))
    style.configure("Summary.TLabel", font=(FONT, 11, "bold"))
    style.configure("Empty.TLabel", foreground=C.MUTED, font=(FONT, 11), justify="center")
    style.configure("Status.TLabel", foreground=C.MUTED)
    style.configure("DialogTitle.TLabel", font=(FONT_DISPLAY, 20))
    style.configure("TileCaption.TLabel", foreground=C.MUTED, font=(FONT, 9))
    style.configure("TileValue.TLabel", font=(FONT_DISPLAY, 28))
    style.configure("TileAccent.TLabel", foreground=C.ACCENT, font=(FONT_DISPLAY, 28))

    # --- Кнопки: тонкий контур, при наведении контур белеет ---
    def outline_button(name, fg, border, hover_border, hover_bg, disabled_fg, disabled_border):
        style.configure(name, background=C.BG, foreground=fg, bordercolor=border, lightcolor=border,
                        darkcolor=border, focusthickness=0, relief="solid", borderwidth=1,
                        padding=(px(18), px(9)), font=(FONT, 10, "bold"))
        edges = [("disabled", disabled_border), ("pressed", hover_border), ("active", hover_border)]
        style.map(name, bordercolor=edges, lightcolor=edges, darkcolor=edges,
                  background=[("disabled", C.BG), ("pressed", C.HOVER), ("active", hover_bg)],
                  foreground=[("disabled", disabled_fg)])

    def filled_button(name, bg, hover, pressed, fg, disabled_bg, disabled_fg):
        style.configure(name, background=bg, foreground=fg, bordercolor=bg, lightcolor=bg,
                        darkcolor=bg, focusthickness=0, relief="flat", borderwidth=1,
                        padding=(px(18), px(9)), font=(FONT, 10, "bold"))
        states = [("disabled", disabled_bg), ("pressed", pressed), ("active", hover)]
        style.map(name, background=states, bordercolor=states, lightcolor=states, darkcolor=states,
                  foreground=[("disabled", disabled_fg)])

    outline_button("TButton", C.TEXT, C.LINE_STRONG, C.TEXT, C.HOVER, C.DISABLED, C.LINE)
    filled_button("Accent.TButton", C.ACCENT, C.ACCENT_HOVER, C.ACCENT_PRESSED, "#ffffff",
                  C.ACCENT_DISABLED, "#7d4a45")
    outline_button("Warn.TButton", C.ACCENT, C.ACCENT_DARK, C.ACCENT, C.HOVER, C.DISABLED, C.LINE)

    # --- Поле с путём ---
    style.configure("Path.TEntry", fieldbackground=C.BG, foreground=C.TEXT,
                    bordercolor=C.LINE, lightcolor=C.LINE, darkcolor=C.LINE,
                    insertcolor=C.TEXT, padding=(px(12), px(9)))
    style.map("Path.TEntry", fieldbackground=[("readonly", C.BG)], foreground=[("readonly", C.TEXT)])

    # --- Вкладки: только текст, выбранная — красная ---
    style.configure("TNotebook", background=C.BG, borderwidth=0, bordercolor=C.BG,
                    lightcolor=C.BG, darkcolor=C.BG, tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", background=C.BG, foreground=C.MUTED, borderwidth=0,
                    bordercolor=C.BG, lightcolor=C.BG, darkcolor=C.BG,
                    padding=(px(14), px(8)), font=(FONT_DISPLAY, 14))
    # Тема clam сама красит рамки вкладок светлым — перекрываем все состояния цветом фона.
    hide = [("selected", C.BG), ("active", C.BG), ("!selected", C.BG)]
    style.map("TNotebook.Tab", background=hide, bordercolor=hide, lightcolor=hide, darkcolor=hide,
              foreground=[("selected", C.ACCENT), ("active", C.TEXT)],
              expand=[("selected", (0, 0, 0, 0))],
              padding=[("selected", (px(14), px(8)))])   # такой же отступ, как у остальных вкладок

    # --- Таблицы ---
    style.configure("Treeview", background=C.BG, fieldbackground=C.BG,
                    foreground=C.TEXT, borderwidth=0, relief="flat", rowheight=px(32),
                    font=(FONT, 10))
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])   # убираем рамку
    style.map("Treeview", background=[("selected", C.SELECT)], foreground=[("selected", C.TEXT)])
    style.configure("Treeview.Heading", background=C.BG, foreground=C.MUTED,
                    bordercolor=C.LINE, lightcolor=C.BG, darkcolor=C.BG,
                    relief="flat", padding=(px(10), px(9)), font=(FONT, 9, "bold"))
    style.map("Treeview.Heading", foreground=[("active", C.TEXT)], background=[("active", C.BG)])

    # --- Полоса прокрутки (тонкая, без стрелок) ---
    style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
        "sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Vertical.TScrollbar", background=C.LINE, troughcolor=C.BG,
                    bordercolor=C.BG, lightcolor=C.LINE, darkcolor=C.LINE,
                    arrowsize=px(10), gripcount=0)
    style.map("Vertical.TScrollbar", background=[("pressed", C.LINE_STRONG), ("active", C.LINE_STRONG)],
              lightcolor=[("pressed", C.LINE_STRONG), ("active", C.LINE_STRONG)],
              darkcolor=[("pressed", C.LINE_STRONG), ("active", C.LINE_STRONG)])

    # --- Полоса прогресса ---
    style.configure("Horizontal.TProgressbar", background=C.ACCENT, troughcolor=C.SURFACE2,
                    bordercolor=C.BG, lightcolor=C.ACCENT, darkcolor=C.ACCENT, thickness=px(4))



# Небольшие готовые «детали» интерфейса
class Table(ttk.Frame):
    """Таблица (Treeview) с полосой прокрутки и подсказкой, когда она пуста."""

    def __init__(self, parent, columns, tree_heading=None, tree_width=300):
        """
        columns — список (id, заголовок, ширина, выравнивание, растягивать ли).
        tree_heading — если задан, добавляется первый столбец-«дерево» (для групп дубликатов).
        """
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(self, columns=[c[0] for c in columns], selectmode="browse",
                                 show="tree headings" if tree_heading else "headings")
        if tree_heading:
            self.tree.heading("#0", text=tree_heading.upper(), anchor="w")
            self.tree.column("#0", width=px(tree_width), minwidth=px(160), stretch=True)
        for column_id, heading, width, anchor, stretch in columns:
            self.tree.heading(column_id, text=heading.upper(), anchor=anchor)
            self.tree.column(column_id, width=px(width), minwidth=px(70), anchor=anchor, stretch=stretch)

        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=self._on_scroll)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")

        self.tree.tag_configure("muted", foreground=C.MUTED)
        self.tree.tag_configure("group", background=C.SURFACE2, foreground=C.TEXT, font=(FONT, 10, "bold"))

        self.hint = ttk.Label(self, style="Empty.TLabel", justify="center", anchor="center")
        self._hint_visible = False
        self._count = 0

    def _on_scroll(self, first, last):
        """Показываем полосу прокрутки только когда строки не помещаются."""
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()
        self.scrollbar.set(first, last)

    def clear(self, hint: str = "") -> None:
        self.tree.delete(*self.tree.get_children())
        self._count = 0
        self.hint.configure(text=hint)
        self.hint.place(relx=0.5, rely=0.5, anchor="center")
        self._hint_visible = True

    def add(self, values, text="", tags=(), parent="", open_=False) -> str:
        if self._hint_visible:
            self.hint.place_forget()
            self._hint_visible = False
        tags = tuple(tags)
        if not parent:
            self._count += 1
        return self.tree.insert(parent, "end", text=text, values=values, tags=tags, open=open_)


class Tile(tk.Frame):
    """Плитка статистики: тонкая рамка, крупное число и подпись."""

    def __init__(self, parent, caption: str, value_style="TileValue.TLabel"):
        super().__init__(parent, bg=C.BG, highlightbackground=C.LINE, highlightcolor=C.LINE,
                         highlightthickness=1)
        inner = ttk.Frame(self, padding=(px(18), px(12)))
        inner.pack(fill="both", expand=True)
        self.value = ttk.Label(inner, text="—", style=value_style)
        self.value.pack(anchor="w")
        ttk.Label(inner, text=caption.upper(), style="TileCaption.TLabel").pack(anchor="w")

    def set(self, text: str) -> None:
        self.value.configure(text=text)


class Dialog(tk.Toplevel):
    """Тёмное окно-сообщение (вместо светлого стандартного окна Windows)."""

    def __init__(self, parent, title, message, details=None, yes_text="Понятно", no_text=None):
        super().__init__(parent, bg=C.BG)
        self.result = False
        self.withdraw()
        self.title(APP_TITLE)
        self.transient(parent)
        self.resizable(False, False)

        body = ttk.Frame(self, padding=(px(26), px(22), px(26), px(18)))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, style="DialogTitle.TLabel").pack(anchor="w")
        ttk.Label(body, text=message, wraplength=px(460), justify="left").pack(anchor="w", pady=(px(10), 0))

        if details:   # длинный список (например, ошибки) — в прокручиваемом поле
            frame = ttk.Frame(body)
            frame.pack(fill="both", expand=True, pady=(px(14), 0))
            lines = details if isinstance(details, list) else [details]
            text = tk.Text(frame, width=62, height=min(len(lines), 8) + 1, wrap="word", relief="flat",
                           bg=C.SURFACE2, fg=C.TEXT, padx=px(10), pady=px(8), font=(FONT, 9),
                           highlightthickness=0, borderwidth=0)
            bar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=bar.set)
            text.insert("1.0", "\n".join(lines))
            text.configure(state="disabled")
            text.pack(side="left", fill="both", expand=True)
            bar.pack(side="right", fill="y")

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(px(22), 0))
        yes = ttk.Button(buttons, text=yes_text, style="Accent.TButton", command=self._accept)
        yes.pack(side="right")
        if no_text:
            ttk.Button(buttons, text=no_text, command=self._cancel).pack(side="right", padx=(0, px(10)))

        self.bind("<Return>", lambda e: self._accept())
        self.bind("<Escape>", lambda e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        # Ставим окно по центру главного окна
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        set_dark_titlebar(self)
        self.deiconify()
        self.grab_set()
        yes.focus_set()

    def _accept(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = False
        self.destroy()


def show_dialog(parent, title, message, details=None, yes_text="Понятно", no_text=None) -> bool:
    """Показать окно и дождаться ответа. Возвращает True, если нажата главная кнопка."""
    dialog = Dialog(parent, title, message, details, yes_text, no_text)
    dialog.wait_window()
    return dialog.result



# Главное окно
class App:
    def __init__(self, root: tk.Tk):
        global SCALE
        self.root = root
        SCALE = root.winfo_fpixels("1i") / 96

        # --- Данные программы ---
        self.folder = None            # выбранная папка (Path)
        self.scan = None              # результат анализа
        self.files = []               # найденные файлы
        self.plan = []                # план сортировки (после предпросмотра)
        self.groups = None            # группы дубликатов (None — ещё не искали)
        self.stats = None
        self.history = org.UndoHistory()

        # --- Состояние фоновой задачи ---
        self.busy = False
        self._task = None

        root.title(APP_TITLE)
        width, height = px(1180), px(760)
        x = max((root.winfo_screenwidth() - width) // 2, 0)
        y = max((root.winfo_screenheight() - height) // 3, 0)
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.minsize(px(980), px(640))
        apply_theme(root)
        self.build_ui()
        set_dark_titlebar(root)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.reset_results()
        self.update_buttons()


    # Построение окна
    def build_ui(self):
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)
        margin = px(28)

        # 1. Название и описание
        header = ttk.Frame(root)
        header.grid(row=0, column=0, sticky="ew", padx=margin, pady=(px(22), px(14)))
        tk.Frame(header, bg=C.ACCENT, width=px(44), height=px(4)).pack(anchor="w", pady=(0, px(10)))
        ttk.Label(header, text=APP_TITLE.upper(), style="Title.TLabel").pack(anchor="w")
        ttk.Label(header, style="Subtitle.TLabel",
                  text="Автоматическая сортировка файлов по категориям, поиск дубликатов и статистика папки"
                  ).pack(anchor="w", pady=(px(2), 0))

        # 2. Выбор папки и путь
        folder_card = ttk.Frame(root, style="Card.TFrame", padding=px(14))
        folder_card.grid(row=1, column=0, sticky="ew", padx=margin)
        folder_card.columnconfigure(1, weight=1)
        self.btn_choose = ttk.Button(folder_card, text="Выбрать папку…", command=self.choose_folder)
        self.btn_choose.grid(row=0, column=0, padx=(0, px(12)))
        self.path_var = tk.StringVar(value="Папка не выбрана")
        ttk.Entry(folder_card, textvariable=self.path_var, state="readonly",
                  style="Path.TEntry").grid(row=0, column=1, sticky="ew")

        # 3. Кнопки действий
        actions = ttk.Frame(root)
        actions.grid(row=2, column=0, sticky="ew", padx=margin, pady=px(14))
        actions.columnconfigure(5, weight=1)   # «пружина»: кнопка отмены уезжает вправо
        self.btn_analyze = ttk.Button(actions, text="Анализировать", command=self.analyze)
        self.btn_preview = ttk.Button(actions, text="Предпросмотр", command=self.preview)
        self.btn_sort = ttk.Button(actions, text="Запустить сортировку", style="Accent.TButton",
                                   command=self.confirm_sort)
        self.btn_dups = ttk.Button(actions, text="Найти дубликаты", command=self.find_duplicates)
        self.btn_undo = ttk.Button(actions, text="Отменить сортировку", style="Warn.TButton",
                                   command=self.undo)
        for column, button in enumerate((self.btn_analyze, self.btn_preview, self.btn_sort, self.btn_dups)):
            button.grid(row=0, column=column, padx=(0, px(10)))
        self.btn_undo.grid(row=0, column=6, sticky="e")

        # 4. Разделы (вкладки)
        self.tabs = ttk.Notebook(root)
        # Левый отступ меньше на размер внутреннего отступа вкладки: текст вкладок встаёт вровень с заголовком.
        self.tabs.grid(row=3, column=0, sticky="nsew", padx=(margin - px(14), margin))
        self.build_files_tab()
        self.build_preview_tab()
        self.build_duplicates_tab()
        self.build_stats_tab()

        # 5. Строка состояния
        status = ttk.Frame(root)
        status.grid(row=4, column=0, sticky="ew", padx=margin, pady=(px(10), px(14)))
        status.columnconfigure(0, weight=1)
        self.status_var = tk.StringVar(value="Выберите папку, чтобы начать.")
        self.status_label = ttk.Label(status, textvariable=self.status_var, style="Status.TLabel")
        self.status_label.grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(status, length=px(240), mode="determinate")
        self.progress.grid(row=0, column=1, sticky="e")
        self.progress.grid_remove()

    def make_tab(self, title):
        tab = ttk.Frame(self.tabs, style="Card.TFrame", padding=(px(14), px(16), px(0), px(8)))
        tab.columnconfigure(0, weight=1)
        self.tabs.add(tab, text=title.upper())
        return tab

    def build_files_tab(self):
        tab = self.make_tab("Файлы")
        tab.rowconfigure(1, weight=1)
        self.files_summary = tk.StringVar()
        ttk.Label(tab, textvariable=self.files_summary, style="Summary.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, px(12)))
        self.files_table = Table(tab, [
            ("name", "Название файла", 380, "w", True),
            ("category", "Категория", 260, "w", False),
            ("size", "Размер", 110, "e", False),
        ])
        self.files_table.grid(row=1, column=0, sticky="nsew")

    def build_preview_tab(self):
        tab = self.make_tab("Предпросмотр")
        tab.rowconfigure(1, weight=1)
        top = ttk.Frame(tab, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, px(12)))
        top.columnconfigure(0, weight=1)
        self.preview_summary = tk.StringVar()
        ttk.Label(top, textvariable=self.preview_summary, style="Summary.TLabel").grid(row=0, column=0, sticky="w")
        self.btn_confirm = ttk.Button(top, text="Подтвердить сортировку", style="Accent.TButton",
                                      command=self.confirm_sort)
        self.btn_confirm.grid(row=0, column=1, sticky="e")
        self.preview_table = Table(tab, [
            ("name", "Название файла", 180, "w", True),
            ("source", "Исходное расположение", 190, "w", True),
            ("category", "Категория", 190, "w", False),
            ("target", "Папка назначения", 190, "w", True),
            ("size", "Размер", 90, "e", False),
        ])
        self.preview_table.grid(row=1, column=0, sticky="nsew")

    def build_duplicates_tab(self):
        tab = self.make_tab("Дубликаты")
        tab.rowconfigure(2, weight=1)
        self.dups_summary = tk.StringVar()
        ttk.Label(tab, textvariable=self.dups_summary, style="Summary.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(tab, style="CardMuted.TLabel",
                  text="Файлы сравниваются по содержимому (SHA-256), а не по названию. "
                       "Программа ничего не удаляет — решение остаётся за вами."
                  ).grid(row=1, column=0, sticky="w", pady=(px(2), px(12)))
        self.dups_table = Table(tab, [
            ("location", "Расположение", 380, "w", True),
            ("size", "Размер", 190, "e", False),
        ], tree_heading="Файл", tree_width=330)
        self.dups_table.grid(row=2, column=0, sticky="nsew")

    def build_stats_tab(self):
        tab = self.make_tab("Статистика")
        tab.rowconfigure(1, weight=1)
        tiles = ttk.Frame(tab, style="Card.TFrame")
        tiles.grid(row=0, column=0, sticky="ew", pady=(0, px(16)))
        self.tile_total = Tile(tiles, "Всего файлов")
        self.tile_size = Tile(tiles, "Общий размер")
        self.tile_groups = Tile(tiles, "Групп дубликатов")
        self.tile_wasted = Tile(tiles, "Можно освободить", "TileAccent.TLabel")
        for column, tile in enumerate((self.tile_total, self.tile_size, self.tile_groups, self.tile_wasted)):
            tiles.columnconfigure(column, weight=1, uniform="tiles")
            tile.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else px(10), 0))
        self.chart = tk.Canvas(tab, bg=C.BG, highlightthickness=0, borderwidth=0)
        self.chart.grid(row=1, column=0, sticky="nsew")
        self.chart.bind("<Configure>", lambda event: self.draw_chart())

    # -----------------------------------------------------------------
    # Состояние кнопок и строки состояния
    # -----------------------------------------------------------------
    def update_buttons(self):
        free = not self.busy

        def set_state(button, enabled):
            button.configure(state="normal" if (enabled and free) else "disabled")

        set_state(self.btn_choose, True)
        set_state(self.btn_analyze, self.folder is not None)
        set_state(self.btn_preview, bool(self.files))
        set_state(self.btn_sort, bool(self.plan))
        set_state(self.btn_confirm, bool(self.plan))
        set_state(self.btn_dups, self.folder is not None)
        set_state(self.btn_undo, self.history.can_undo)

    def set_status(self, text, kind="info"):
        color = {"info": C.MUTED, "ok": C.TEXT, "error": C.ACCENT}[kind]
        self.status_label.configure(foreground=color)
        self.status_var.set(text)

    def reset_results(self):
        """Очистить все результаты (при смене папки или после сортировки/отмены)."""
        self.scan, self.files, self.plan, self.groups, self.stats = None, [], [], None, None
        self.files_summary.set("Файлы папки")
        self.files_table.clear("Как начать:\n\n1. Нажмите «Выбрать папку…»\n2. Нажмите «Анализировать»\n"
                               "3. Посмотрите «Предпросмотр» и подтвердите сортировку")
        self.preview_summary.set("План сортировки")
        self.preview_table.clear("Сначала выполните анализ, затем нажмите «Предпросмотр».\n"
                                 "До вашего подтверждения файлы не перемещаются.")
        self.dups_summary.set("Дубликаты")
        self.dups_table.clear("Нажмите «Найти дубликаты», чтобы найти одинаковые файлы.")
        self.update_stats()

    # -----------------------------------------------------------------
    # Окна-сообщения и выход
    # -----------------------------------------------------------------
    def info(self, title, message, details=None):
        show_dialog(self.root, title, message, details)

    def ask(self, title, message, yes_text, no_text="Отмена"):
        return show_dialog(self.root, title, message, None, yes_text, no_text)

    def on_close(self):
        if self.busy:
            self.info("Идёт операция", "Дождитесь окончания операции, чтобы файлы не были повреждены.")
            return
        self.root.destroy()

    # -----------------------------------------------------------------
    # Фоновые задачи (потоки + очередь)
    # -----------------------------------------------------------------
    def run_task(self, work, on_done, status):
        """
        Выполнить work(progress) в отдельном потоке.
        Поток кладёт сообщения в очередь, а окно раз в 50 мс забирает их.
        Так элементы интерфейса меняются только из главного потока (это безопасно).
        """
        if self.busy:
            return
        self.busy = True
        self.set_status(status)
        self.progress.configure(mode="indeterminate")
        self.progress.grid()
        self.progress.start(12)
        self.update_buttons()

        messages = queue.Queue()

        def worker():
            try:
                result = work(lambda done, total: messages.put(("progress", done, total)))
                messages.put(("done", result))
            except Exception as error:   # любую ошибку покажем пользователю, а не «уроним» программу
                messages.put(("error", error))

        self._task = (messages, on_done)
        threading.Thread(target=worker, daemon=True).start()
        self.root.after(50, self.poll_task)

    def poll_task(self):
        messages, on_done = self._task
        finished = None
        while True:
            try:
                message = messages.get_nowait()
            except queue.Empty:
                break
            if message[0] == "progress":
                _, done, total = message
                if str(self.progress.cget("mode")) != "determinate":
                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                self.progress.configure(maximum=max(total, 1), value=done)
            else:
                finished = message
        if finished is None:
            self.root.after(50, self.poll_task)
            return
        self.progress.stop()
        self.progress.grid_remove()
        self.busy = False
        self._task = None
        if finished[0] == "error":
            error = finished[1]
            self.set_status("Операция не выполнена.", "error")
            self.info("Что-то пошло не так", org.describe_error(error))
        else:
            on_done(finished[1])
        self.update_buttons()

    # -----------------------------------------------------------------
    # Действия пользователя
    # -----------------------------------------------------------------
    def choose_folder(self):
        selected = filedialog.askdirectory(title="Выберите папку для сортировки", mustexist=True,
                                           initialdir=str(self.folder) if self.folder else None)
        if not selected:
            return
        try:
            folder = org.check_folder(selected)
        except org.OrganizerError as error:
            self.info("Эту папку выбрать нельзя", str(error))
            return
        self.folder = folder
        self.path_var.set(str(folder))
        self.reset_results()
        self.set_status("Папка выбрана. Нажмите «Анализировать».")
        self.update_buttons()

    def analyze(self):
        self.run_task(lambda progress: org.scan_folder(self.folder), self.on_analyzed,
                      "Анализ папки…")

    def on_analyzed(self, scan):
        self.scan, self.files, self.plan, self.groups = scan, scan.files, [], None
        self.show_files()
        self.preview_summary.set("План сортировки")
        self.preview_table.clear("Нажмите «Предпросмотр», чтобы увидеть план сортировки.")
        self.dups_summary.set("Дубликаты")
        self.dups_table.clear("Нажмите «Найти дубликаты», чтобы найти одинаковые файлы.")
        self.update_stats()
        self.tabs.select(0)
        if self.files:
            self.set_status(f"Найдено: {org.plural_ru(len(self.files), ('файл', 'файла', 'файлов'))}. "
                            "Нажмите «Предпросмотр».", "ok")
        else:
            self.set_status("В папке нет файлов для сортировки.")

    def show_files(self):
        table = self.files_table
        table.clear("В этой папке нет файлов для сортировки.")
        for info in self.files:
            table.add((info.name, info.category, org.format_size(info.size)))
        for name, reason in self.scan.skipped:
            table.add((name, f"Пропущен: {reason}", ""), tags=("muted",))
        total = sum(f.size for f in self.files)
        text = (f"Найдено файлов: {len(self.files)}  ·  Размер: {org.format_size(total)}")
        if self.scan.skipped:
            text += f"  ·  Пропущено: {len(self.scan.skipped)}"
        self.files_summary.set(text)

    def preview(self):
        """Составить и показать план. Файлы при этом НЕ перемещаются."""
        self.plan = org.build_plan(self.files, self.folder)
        table = self.preview_table
        table.clear("Нет файлов для сортировки.")
        for item in self.plan:
            old, new = item.source.name, item.destination.name
            name = old if old == new else f"{old}  →  {new}"   # показываем переименование
            table.add((name, str(item.source.parent), item.category,
                       str(item.destination.parent), org.format_size(item.size)))
        renamed = sum(1 for item in self.plan if item.source.name != item.destination.name)
        text = f"К перемещению: {org.plural_ru(len(self.plan), ('файл', 'файла', 'файлов'))}"
        if renamed:
            text += f"  ·  С новым именем: {renamed}"
        self.preview_summary.set(text)
        self.tabs.select(1)
        self.update_buttons()
        if self.plan:
            self.set_status("Проверьте план. Пока вы не подтвердили, ничего не перемещено.")
        else:
            self.set_status("Нет файлов для сортировки.")

    def confirm_sort(self):
        count = org.plural_ru(len(self.plan), ("файл", "файла", "файлов"))
        agreed = self.ask(
            "Подтвердите сортировку",
            f"Будет перемещено: {count} — в папки категорий внутри выбранной папки.\n\n"
            "Файлы не удаляются и не перезаписываются. Если имя занято, добавляется номер: photo (1).jpg.\n"
            "Сортировку можно отменить кнопкой «Отменить сортировку».",
            "Отсортировать")
        if not agreed:
            return
        plan = list(self.plan)
        self.run_task(lambda progress: org.execute_plan(plan, self.history, progress),
                      self.on_sorted, "Перемещение файлов…")

    def on_sorted(self, result):
        self.reset_results()
        self.update_buttons()
        if result.errors:
            self.set_status(f"Готово с замечаниями: перемещено {result.moved}, не удалось {len(result.errors)}.",
                            "error")
            self.info("Сортировка завершена с замечаниями",
                      f"Перемещено файлов: {result.moved}.\nНе удалось переместить: {len(result.errors)}. "
                      "Эти файлы остались на своих местах.", result.errors)
        else:
            self.set_status(f"Готово! Перемещено файлов: {result.moved}. Можно отменить кнопкой справа.", "ok")
            self.info("Сортировка завершена",
                      f"Перемещено файлов: {result.moved}.\n"
                      "Если результат не нравится, нажмите «Отменить сортировку».")

    def undo(self):
        agreed = self.ask("Отменить сортировку?",
                          "Файлы последней сортировки вернутся на прежние места. "
                          "Если старое место уже занято другим файлом, он не будет перезаписан.",
                          "Вернуть файлы")
        if not agreed:
            return
        self.run_task(lambda progress: self.history.undo_last(progress), self.on_undone,
                      "Возврат файлов…")

    def on_undone(self, result):
        self.reset_results()
        self.update_buttons()
        if result.errors:
            extra = ("\n\nЭти файлы остались в папках категорий. Освободите место и нажмите "
                     "«Отменить сортировку» ещё раз." if result.remaining else "")
            self.set_status(f"Отмена с замечаниями: возвращено {result.moved}, проблем {len(result.errors)}.",
                            "error")
            self.info("Отмена выполнена не полностью",
                      f"Возвращено файлов: {result.moved}.\nПроблем: {len(result.errors)}.{extra}",
                      result.errors)
        else:
            self.set_status(f"Готово! Возвращено файлов: {result.moved}.", "ok")
            self.info("Сортировка отменена", f"Возвращено файлов: {result.moved}.")

    def find_duplicates(self):
        def work(progress):
            scan = None
            files = self.files
            if not files:              # анализ ещё не делали — делаем сами
                scan = org.scan_folder(self.folder)
                files = scan.files
            return scan, files, org.find_duplicates(files, progress)

        self.run_task(work, self.on_duplicates, "Поиск дубликатов…")

    def on_duplicates(self, result):
        scan, files, groups = result
        if scan is not None:
            self.scan, self.files = scan, files
            self.show_files()
        self.groups = groups
        table = self.dups_table
        table.clear("Дубликатов не найдено — все файлы уникальны.")
        for number, group in enumerate(groups, 1):
            copies = len(group.files)
            parent = table.add(
                (f"{org.plural_ru(copies, ('файл', 'файла', 'файлов'))} по {org.format_size(group.size)}",
                 f"можно освободить {org.format_size(group.wasted_bytes)}"),
                text=f"Группа {number}", tags=("group",), open_=True)
            for info in group.files:
                table.add((str(info.path.parent), org.format_size(info.size)), text=info.name, parent=parent)
        wasted = org.total_wasted(groups)
        if groups:
            self.dups_summary.set(f"Групп дубликатов: {len(groups)}  ·  "
                                  f"Можно освободить: {org.format_size(wasted)}")
            self.set_status(f"Найдено групп дубликатов: {len(groups)}. Ничего не удалено.", "ok")
        else:
            self.dups_summary.set("Дубликатов не найдено")
            self.set_status("Дубликатов не найдено.", "ok")
        self.update_stats()
        self.tabs.select(2)

    # -----------------------------------------------------------------
    # Статистика и диаграмма
    # -----------------------------------------------------------------
    def update_stats(self):
        if self.scan is None:
            self.stats = None
            for tile in (self.tile_total, self.tile_size, self.tile_groups, self.tile_wasted):
                tile.set("—")
        else:
            self.stats = org.compute_stats(self.files, self.groups)
            stats = self.stats
            self.tile_total.set(str(stats.total_files))
            self.tile_size.set(org.format_size(stats.total_size))
            self.tile_groups.set("—" if stats.duplicate_groups is None else str(stats.duplicate_groups))
            self.tile_wasted.set("—" if stats.wasted_bytes is None else org.format_size(stats.wasted_bytes))
        self.draw_chart()

    def draw_chart(self):
        """Столбчатая диаграмма на Canvas: сколько файлов в каждой категории."""
        canvas = self.chart
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 60 or height < 60:
            return
        if self.stats is None:
            canvas.create_text(width / 2, height / 2, fill=C.MUTED, font=(FONT, 11),
                               text="Статистика появится после анализа папки")
            return
        categories = org.CATEGORY_ORDER
        row_h = min(px(46), (height - px(8)) / len(categories))
        label_w, value_w, gap = px(210), px(150), px(16)
        bar_left = label_w + gap
        bar_right = max(width - value_w - gap, bar_left + px(80))
        thick = px(6)                                     # тонкие плоские полоски
        track = bar_right - bar_left
        biggest = max(self.stats.counts.values()) or 1
        for index, category in enumerate(categories):
            y = px(4) + row_h * (index + 0.5)
            count = self.stats.counts[category]
            canvas.create_text(0, y, text=category.upper(), anchor="w",
                               fill=C.TEXT if count else C.MUTED, font=(FONT_DISPLAY, 13))
            canvas.create_line(bar_left, y, bar_left + track, y, width=1, fill=C.LINE)   # тонкая «дорожка»
            if count:
                length = track * count / biggest
                canvas.create_line(bar_left, y, bar_left + length, y,
                                   width=thick, capstyle="butt", fill=C.ACCENT)
            canvas.create_text(width, y, anchor="e", fill=C.TEXT if count else C.MUTED, font=(FONT, 10),
                               text=f"{count}  ·  {org.format_size(self.stats.sizes[category])}")


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
