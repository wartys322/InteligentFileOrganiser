"""
organizer.py — вся «умная» часть программы Smart File Organizer.

Здесь НЕТ графического интерфейса: только работа с файлами.
Благодаря этому логику можно проверять тестами (test_organizer.py),
а окно (main.py) просто вызывает функции из этого файла.

Главные идеи:
  1. scan_folder()      — найти обычные файлы в папке (без вложенных папок);
  2. build_plan()       — составить план сортировки (ничего не двигая!);
  3. execute_plan()     — выполнить план и записать историю в UndoHistory;
  4. find_duplicates()  — найти одинаковые файлы по содержимому (SHA-256);
  5. compute_stats()    — посчитать статистику.

Безопасность: программа никогда не удаляет файлы и никогда не перезаписывает
существующие — при совпадении имён подбирается новое имя: photo (1).jpg.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# Функция-«сообщатель о прогрессе»: progress(сделано, всего)
ProgressFn = Callable[[int, int], None]


# =====================================================================
# 1. Категории файлов
# =====================================================================

CAT_DOCUMENTS = "Документы"
CAT_IMAGES = "Изображения"
CAT_VIDEO = "Видео"
CAT_AUDIO = "Аудио"
CAT_ARCHIVES = "Архивы"
CAT_PROGRAMS = "Программы и установщики"
CAT_OTHER = "Другие файлы"

# Порядок важен: именно в таком порядке категории показываются в окне.
CATEGORY_ORDER = (
    CAT_DOCUMENTS, CAT_IMAGES, CAT_VIDEO, CAT_AUDIO,
    CAT_ARCHIVES, CAT_PROGRAMS, CAT_OTHER,
)

# Имена папок, которые создаются внутри выбранной папки.
CATEGORY_FOLDERS = {
    CAT_DOCUMENTS: "Документы",
    CAT_IMAGES: "Изображения",
    CAT_VIDEO: "Видео",
    CAT_AUDIO: "Аудио",
    CAT_ARCHIVES: "Архивы",
    CAT_PROGRAMS: "Программы",
    CAT_OTHER: "Другое",
}

# Какие расширения относятся к какой категории (всё, чего здесь нет, — «Другие»).
CATEGORY_EXTENSIONS = {
    CAT_DOCUMENTS: {
        ".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls", ".xlsx",
        ".csv", ".ppt", ".pptx", ".odp", ".ods", ".md", ".epub", ".fb2", ".djvu",
    },
    CAT_IMAGES: {
        ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff",
        ".svg", ".ico", ".heic", ".psd",
    },
    CAT_VIDEO: {
        ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
        ".mpg", ".mpeg", ".3gp",
    },
    CAT_AUDIO: {
        ".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".opus", ".aiff",
    },
    CAT_ARCHIVES: {
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz", ".cab", ".iso",
    },
    CAT_PROGRAMS: {".exe", ".msi"},
}

# Обратный словарь «расширение -> категория» строим один раз:
# так поиск категории выполняется мгновенно.
_EXTENSION_TO_CATEGORY = {
    ext: category
    for category, extensions in CATEGORY_EXTENSIONS.items()
    for ext in extensions
}


def get_category(file_name: str | os.PathLike) -> str:
    """Определить категорию по расширению. Регистр букв не важен (.JPG == .jpg)."""
    extension = Path(file_name).suffix.lower()
    return _EXTENSION_TO_CATEGORY.get(extension, CAT_OTHER)


# =====================================================================
# 2. Ошибки и вспомогательные функции
# =====================================================================

class OrganizerError(Exception):
    """Наша собственная ошибка с понятным пользователю текстом."""


class UnsafeFolderError(OrganizerError):
    """Папку выбирать нельзя (системная, корень диска и т. п.)."""


def describe_error(error: BaseException) -> str:
    """Перевести техническую ошибку в понятную фразу на русском."""
    if isinstance(error, OrganizerError):
        return str(error)
    if isinstance(error, PermissionError):
        return "нет доступа или файл занят другой программой"
    if isinstance(error, FileNotFoundError):
        return "файл не найден"
    if isinstance(error, FileExistsError):
        return "такое имя уже занято"
    return getattr(error, "strerror", None) or str(error)


def _is_link(path: Path) -> bool:
    """Ссылка (символическая или junction)? Такие объекты мы не трогаем."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)  # есть в Python 3.12+
    return bool(is_junction and is_junction())


def plural_ru(number: int, forms: tuple[str, str, str]) -> str:
    """Склонение по-русски: plural_ru(2, ('файл','файла','файлов')) -> '2 файла'."""
    n = abs(number) % 100
    if 11 <= n <= 14:
        word = forms[2]
    elif n % 10 == 1:
        word = forms[0]
    elif 2 <= n % 10 <= 4:
        word = forms[1]
    else:
        word = forms[2]
    return f"{number} {word}"


def format_size(size: int) -> str:
    """Размер в удобном виде: 1536 -> '1,5 КБ'."""
    value = float(size)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024:
            if unit == "Б":
                return f"{int(value)} Б"
            return f"{value:.1f}".replace(".", ",") + f" {unit}"
        value /= 1024
    return f"{value:.1f}".replace(".", ",") + " ТБ"


def unique_path(path: Path, reserved: Optional[set[str]] = None) -> Path:
    """
    Подобрать свободное имя: photo.jpg -> photo (1).jpg -> photo (2).jpg ...

    reserved — имена, которые уже «заняты» планом сортировки (ещё не созданы
    на диске, но другим файлам они уже обещаны).
    """
    reserved = reserved or set()

    def is_taken(candidate: Path) -> bool:
        # normcase: на Windows «A.txt» и «a.txt» — это одно и то же имя.
        # lexists: учитывает и «битые» ссылки.
        return os.path.lexists(candidate) or os.path.normcase(str(candidate)) in reserved

    candidate = path
    number = 0
    while is_taken(candidate):
        number += 1
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
    return candidate


def safe_move(source: Path, destination: Path) -> None:
    """
    Переместить файл, НИКОГДА не перезаписывая существующий.

    Отдельная проверка нужна потому, что shutil.move в некоторых случаях
    молча заменяет файл с таким же именем.
    """
    if os.path.lexists(destination):
        raise OrganizerError("такое имя уже занято — файл не перезаписан")
    shutil.move(os.fspath(source), os.fspath(destination))


# =====================================================================
# 3. Защита от выбора опасных папок
# =====================================================================

def _protected_folders() -> list[str]:
    """Системные папки Windows, в которых программа работать не должна."""
    variables = ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)",
                 "ProgramW6432", "ProgramData")
    result = []
    for name in variables:
        value = os.environ.get(name)
        if value:
            result.append(os.path.normcase(os.path.abspath(value)))
    return result


def check_folder(folder: str | os.PathLike) -> Path:
    """Проверить, что папку можно обрабатывать; вернуть полный путь к ней."""
    path = Path(folder)
    try:
        path = path.resolve()
    except OSError as error:
        raise UnsafeFolderError(f"Не удалось открыть папку: {describe_error(error)}")
    if not path.is_dir():
        raise UnsafeFolderError("Выбранный путь не является папкой.")
    if path.parent == path:
        raise UnsafeFolderError("Нельзя выбирать корень диска. Выберите обычную папку.")
    normalized = os.path.normcase(str(path))
    for protected in _protected_folders():
        if normalized == protected or normalized.startswith(protected + os.sep):
            raise UnsafeFolderError(
                "Это системная папка Windows. Работа с ней запрещена ради безопасности."
            )
    return path


# =====================================================================
# 4. Поиск файлов в папке
# =====================================================================

# Служебные имена, которые не нужно сортировать.
IGNORED_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}

# Атрибуты файлов Windows (числа из документации Windows).
_ATTR_HIDDEN = 0x2
_ATTR_SYSTEM = 0x4
_ATTR_OFFLINE = 0x1000              # файл не хранится на диске
_ATTR_RECALL_ON_OPEN = 0x40000      # файл-«заглушка» облака (OneDrive и т. п.)
_ATTR_RECALL_ON_DATA_ACCESS = 0x400000


@dataclass(frozen=True)
class FileInfo:
    """Один найденный файл."""
    path: Path
    size: int
    category: str

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class ScanResult:
    """Результат анализа папки."""
    files: list[FileInfo] = field(default_factory=list)
    # Пропущенные объекты: (имя, причина)
    skipped: list[tuple[str, str]] = field(default_factory=list)


def _service_reason(entry: os.DirEntry) -> Optional[str]:
    """Если файл служебный/скрытый/облачный — вернуть причину пропуска."""
    name = entry.name
    if name.lower() in IGNORED_NAMES or name.startswith(".") or name.startswith("~$"):
        return "служебный файл"
    attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    if attributes & (_ATTR_HIDDEN | _ATTR_SYSTEM):
        return "скрытый или системный файл"
    if attributes & (_ATTR_OFFLINE | _ATTR_RECALL_ON_OPEN | _ATTR_RECALL_ON_DATA_ACCESS):
        return "файл не скачан из облака"
    return None


def scan_folder(folder: str | os.PathLike) -> ScanResult:
    """
    Найти обычные файлы прямо в папке. Вложенные папки НЕ просматриваются.

    os.scandir быстрее, чем Path.iterdir: размер и атрибуты файла
    Windows отдаёт сразу вместе со списком, без лишних обращений к диску.

    Содержимое файлов при анализе НЕ открывается: открытие тысяч файлов очень
    медленно (антивирус проверяет каждый). Недоступные файлы обрабатываются там,
    где они реально нужны: при поиске дубликатов они игнорируются, а при
    сортировке такая ошибка показывается в отчёте, и файл остаётся на месте.
    """
    folder = check_folder(folder)
    result = ScanResult()
    with os.scandir(folder) as iterator:
        entries = sorted(iterator, key=lambda e: e.name.lower())
    for entry in entries:
        try:
            if entry.is_symlink():
                result.skipped.append((entry.name, "символическая ссылка"))
                continue
            if not entry.is_file(follow_symlinks=False):
                continue  # папки и прочие объекты молча пропускаем
            reason = _service_reason(entry)
            if reason:
                result.skipped.append((entry.name, reason))
            else:
                size = entry.stat(follow_symlinks=False).st_size
                result.files.append(
                    FileInfo(Path(entry.path), size, get_category(entry.name))
                )
        except OSError as error:
            result.skipped.append((entry.name, describe_error(error)))
    return result


# =====================================================================
# 5. План сортировки и его выполнение
# =====================================================================

@dataclass
class PlanItem:
    """Одна строка плана: что куда будет перемещено."""
    source: Path
    category: str
    destination: Path   # полный путь назначения (уже с уникальным именем)
    size: int

    @property
    def folder_name(self) -> str:
        return self.destination.parent.name


def build_plan(files: list[FileInfo], root: str | os.PathLike) -> list[PlanItem]:
    """
    Составить план сортировки. Эта функция НИЧЕГО не перемещает и не создаёт —
    она только считает, куда пойдёт каждый файл.
    """
    root = Path(root)
    reserved: set[str] = set()   # имена, уже обещанные другим файлам плана
    plan = []
    for info in files:
        folder = root / CATEGORY_FOLDERS[info.category]
        destination = unique_path(folder / info.path.name, reserved)
        reserved.add(os.path.normcase(str(destination)))
        plan.append(PlanItem(info.path, info.category, destination, info.size))
    return plan


@dataclass
class MoveRecord:
    """Запись истории: откуда и куда был перемещён файл."""
    source: Path
    destination: Path


@dataclass
class OperationResult:
    """Итог операции: сколько файлов обработано и какие были проблемы."""
    moved: int = 0
    errors: list[str] = field(default_factory=list)
    remaining: int = 0   # (для отмены) сколько записей осталось в истории


def _move_one(item: PlanItem, created: list[Path]) -> Path:
    """
    Переместить один файл по плану. Возвращает фактический путь назначения.
    Если для этого пришлось создать новую папку, она добавляется в список created.
    """
    source = item.source
    # Файл мог измениться между предпросмотром и подтверждением — проверяем заново.
    if _is_link(source):
        raise OrganizerError("это ссылка — перемещение запрещено")
    if not source.is_file():
        raise OrganizerError("файл исчез или был изменён")

    folder = item.destination.parent
    if _is_link(folder):
        raise OrganizerError("папка назначения является ссылкой — пропущено")
    if not folder.exists():
        folder.mkdir()            # если по этому имени лежит файл, будет ошибка
        created.append(folder)    # запоминаем: при отмене пустую папку уберём
    elif not folder.is_dir():
        raise OrganizerError("в этом месте лежит файл с именем папки категории")

    # Имя могли занять после составления плана — подбираем заново.
    final = unique_path(item.destination)
    safe_move(source, final)
    return final


def execute_plan(plan: list[PlanItem], history: "UndoHistory",
                 progress: Optional[ProgressFn] = None) -> OperationResult:
    """
    Выполнить план. Каждый перемещённый файл записывается в историю,
    чтобы сортировку можно было отменить. Ошибка с одним файлом
    не останавливает остальные.
    """
    result = OperationResult()
    records: list[MoveRecord] = []
    created: list[Path] = []    # папки, которые создала именно эта сортировка
    total = len(plan)
    try:
        for number, item in enumerate(plan, 1):
            try:
                final = _move_one(item, created)
                records.append(MoveRecord(item.source, final))
                result.moved += 1
            except (OSError, OrganizerError) as error:
                result.errors.append(f"{item.source.name}: {describe_error(error)}")
            if progress:
                progress(number, total)
    finally:
        # Даже при неожиданной ошибке то, что уже перемещено, попадёт в историю.
        if records:
            history.add_batch(records, created)
        else:
            _remove_empty_folders(created)   # ничего не переместили — созданные папки не нужны
    return result


def _remove_empty_folders(folders: list[Path]) -> None:
    """Убрать пустые папки. rmdir удаляет ТОЛЬКО пустую папку, файлы затронуть не может."""
    for folder in reversed(folders):
        try:
            folder.rmdir()
        except OSError:
            pass   # папка не пуста или занята — оставляем как есть


@dataclass
class Batch:
    """Одна сортировка целиком: перемещённые файлы и созданные ею папки."""
    records: list[MoveRecord]
    created_folders: list[Path] = field(default_factory=list)


class UndoHistory:
    """История перемещений текущего запуска программы (нужна для отмены)."""

    def __init__(self) -> None:
        self._batches: list[Batch] = []

    def add_batch(self, records: list[MoveRecord], created_folders: Optional[list[Path]] = None) -> None:
        self._batches.append(Batch(list(records), list(created_folders or [])))

    @property
    def can_undo(self) -> bool:
        return bool(self._batches)

    def undo_last(self, progress: Optional[ProgressFn] = None) -> OperationResult:
        """
        Вернуть файлы последней сортировки на прежние места.
        Если старое место занято — файл НЕ перезаписывается, а пользователю
        сообщается о проблеме. Такие файлы остаются в истории: можно освободить
        место и нажать «Отменить» ещё раз.
        """
        result = OperationResult()
        if not self._batches:
            return result
        batch = self._batches.pop()
        retry: list[MoveRecord] = []
        total = len(batch.records)
        # Возвращаем в обратном порядке — как стек.
        for number, record in enumerate(reversed(batch.records), 1):
            try:
                if not os.path.lexists(record.destination):
                    raise OrganizerError("файл не найден в папке назначения (его переместили или удалили)")
                if os.path.lexists(record.source):
                    retry.append(record)
                    raise OrganizerError("на старом месте уже лежит другой файл — не перезаписываю")
                if not record.source.parent.is_dir():
                    raise OrganizerError("исходная папка больше не существует")
                safe_move(record.destination, record.source)
                result.moved += 1
            except (OSError, OrganizerError) as error:
                if isinstance(error, PermissionError):
                    retry.append(record)   # файл занят — можно повторить позже
                result.errors.append(f"{record.source.name}: {describe_error(error)}")
            if progress:
                progress(number, total)
        # Папки категорий, которые создала эта сортировка, убираем, если они опустели.
        _remove_empty_folders(batch.created_folders)
        if retry:
            self._batches.append(Batch(list(reversed(retry)), batch.created_folders))
        result.remaining = len(retry)
        return result


# =====================================================================
# 6. Поиск дубликатов
# =====================================================================

CHUNK_SIZE = 1024 * 1024      # читаем файл блоками по 1 МБ, а не целиком
QUICK_SIZE = 64 * 1024        # «быстрая проверка» — только первые 64 КБ


def file_sha256(path: str | os.PathLike) -> str:
    """
    SHA-256 всего файла. Читаем кусками, поэтому даже файл на 10 ГБ
    не занимает много оперативной памяти.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def quick_hash(path: str | os.PathLike) -> str:
    """SHA-256 только начала файла (быстро). Нужен для отсева явно разных файлов."""
    with open(path, "rb") as file:
        return hashlib.sha256(file.read(QUICK_SIZE)).hexdigest()


@dataclass
class DuplicateGroup:
    """Группа файлов с одинаковым содержимым."""
    sha256: str
    size: int
    files: list[FileInfo]

    @property
    def wasted_bytes(self) -> int:
        """Сколько места займут лишние копии (одну копию оставляем)."""
        return self.size * (len(self.files) - 1)


def _group_by_hash(files: list[FileInfo], hash_function,
                   on_each: Optional[Callable[[], None]] = None) -> dict[str, list[FileInfo]]:
    """Разложить файлы по «корзинам» с одинаковым хешем. Нечитаемые файлы игнорируем."""
    buckets: dict[str, list[FileInfo]] = defaultdict(list)
    for info in files:
        try:
            buckets[hash_function(info.path)].append(info)
        except OSError:
            pass   # файл нельзя прочитать (занят, удалён) — пропускаем
        if on_each:
            on_each()
    return buckets


def find_duplicates(files: list[FileInfo],
                    progress: Optional[ProgressFn] = None) -> list[DuplicateGroup]:
    """
    Найти файлы с одинаковым содержимым. Алгоритм по шагам:

      1. Группируем файлы по размеру. Разный размер — файлы точно разные,
         хешировать их не нужно (это экономит много времени).
      2. Для больших файлов одного размера сначала сравниваем только
         начало (64 КБ). Разное начало — файлы разные.
      3. Для оставшихся считаем SHA-256 всего файла и группируем одинаковые.

    Имя файла при этом вообще не учитывается. Пустые файлы (0 байт)
    пропускаются: освободить с них нечего.
    """
    by_size: dict[int, list[FileInfo]] = defaultdict(list)
    for info in files:
        if info.size > 0:
            by_size[info.size].append(info)

    candidates = [group for group in by_size.values() if len(group) > 1]
    total = sum(len(group) for group in candidates)
    done = 0

    def tick(count: int = 1) -> None:
        nonlocal done
        done += count
        if progress:
            progress(done, total)

    groups: list[DuplicateGroup] = []
    for same_size in candidates:
        size = same_size[0].size
        if size > QUICK_SIZE:
            pools = list(_group_by_hash(same_size, quick_hash).values())
        else:
            pools = [same_size]   # маленький файл: быстрая проверка уже была бы полной
        pools = [pool for pool in pools if len(pool) > 1]
        tick(len(same_size) - sum(len(pool) for pool in pools))  # отсеянные — уже обработаны

        for pool in pools:
            for sha, members in _group_by_hash(pool, file_sha256, on_each=tick).items():
                if len(members) > 1:
                    members.sort(key=lambda f: f.name.lower())
                    groups.append(DuplicateGroup(sha, size, members))

    groups.sort(key=lambda g: g.wasted_bytes, reverse=True)
    return groups


def total_wasted(groups: list[DuplicateGroup]) -> int:
    """Сколько места можно освободить, если оставить по одной копии."""
    return sum(group.wasted_bytes for group in groups)


# =====================================================================
# 7. Статистика
# =====================================================================

@dataclass
class Stats:
    total_files: int
    total_size: int
    counts: dict[str, int]          # категория -> сколько файлов
    sizes: dict[str, int]           # категория -> суммарный размер
    duplicate_groups: Optional[int]  # None — поиск дубликатов ещё не запускали
    wasted_bytes: Optional[int]


def compute_stats(files: list[FileInfo],
                  groups: Optional[list[DuplicateGroup]] = None) -> Stats:
    counts = {category: 0 for category in CATEGORY_ORDER}
    sizes = {category: 0 for category in CATEGORY_ORDER}
    for info in files:
        counts[info.category] += 1
        sizes[info.category] += info.size
    return Stats(
        total_files=len(files),
        total_size=sum(sizes.values()),
        counts=counts,
        sizes=sizes,
        duplicate_groups=None if groups is None else len(groups),
        wasted_bytes=None if groups is None else total_wasted(groups),
    )
