"""
Тесты для organizer.py. Запуск:  py -3 -m unittest -v

Все тесты работают только во ВРЕМЕННЫХ папках, которые создаются заново
и удаляются после каждого теста. Реальные папки пользователя не затрагиваются.
"""

import ctypes
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import organizer as org


class TempFolderTestCase(unittest.TestCase):
    """Базовый класс: у каждого теста есть своя пустая временная папка self.root."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sfo_test_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def make_file(self, name, content=b"data"):
        """Создать файл в тестовой папке и вернуть его путь."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def sort_everything(self, history=None):
        """Проанализировать папку и выполнить сортировку. Вернуть (история, результат)."""
        history = history or org.UndoHistory()
        scan = org.scan_folder(self.root)
        plan = org.build_plan(scan.files, self.root)
        return history, org.execute_plan(plan, history)


# ---------------------------------------------------------------------
class CategoryTests(unittest.TestCase):
    def test_known_extensions(self):
        cases = {
            "report.pdf": org.CAT_DOCUMENTS, "notes.txt": org.CAT_DOCUMENTS,
            "table.xlsx": org.CAT_DOCUMENTS, "slides.pptx": org.CAT_DOCUMENTS,
            "photo.png": org.CAT_IMAGES, "photo.jpeg": org.CAT_IMAGES,
            "film.mkv": org.CAT_VIDEO, "clip.mp4": org.CAT_VIDEO,
            "song.flac": org.CAT_AUDIO, "voice.wav": org.CAT_AUDIO,
            "pack.7z": org.CAT_ARCHIVES, "pack.zip": org.CAT_ARCHIVES,
            "setup.exe": org.CAT_PROGRAMS, "setup.msi": org.CAT_PROGRAMS,
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(org.get_category(name), expected)

    def test_case_is_ignored(self):
        for name in ("PHOTO.JPG", "Photo.JpG", "photo.jpg"):
            with self.subTest(name=name):
                self.assertEqual(org.get_category(name), org.CAT_IMAGES)

    def test_unknown_and_missing_extension(self):
        for name in ("file.xyz123", "README", ".gitignore", "data."):
            with self.subTest(name=name):
                self.assertEqual(org.get_category(name), org.CAT_OTHER)

    def test_only_last_extension_matters(self):
        self.assertEqual(org.get_category("backup.tar.gz"), org.CAT_ARCHIVES)
        self.assertEqual(org.get_category("photo.jpg.exe"), org.CAT_PROGRAMS)


# ---------------------------------------------------------------------
class ScanTests(TempFolderTestCase):
    def test_finds_only_files_in_selected_folder(self):
        self.make_file("a.txt")
        self.make_file("nested/b.txt")        # во вложенную папку не заходим
        scan = org.scan_folder(self.root)
        self.assertEqual([f.name for f in scan.files], ["a.txt"])

    def test_service_files_are_skipped(self):
        self.make_file("keep.txt")
        self.make_file("desktop.ini")
        self.make_file(".hidden_by_name")
        self.make_file("~$lock.docx")
        scan = org.scan_folder(self.root)
        self.assertEqual([f.name for f in scan.files], ["keep.txt"])
        self.assertEqual(len(scan.skipped), 3)

    @unittest.skipUnless(os.name == "nt", "атрибуты файлов есть только в Windows")
    def test_hidden_attribute_is_skipped(self):
        path = self.make_file("secret.txt")
        self.make_file("normal.txt")
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)  # HIDDEN
        scan = org.scan_folder(self.root)
        self.assertEqual([f.name for f in scan.files], ["normal.txt"])
        self.assertEqual(scan.skipped[0][0], "secret.txt")

    def test_symlinks_are_skipped(self):
        target = self.make_file("real.txt")
        link = self.root / "link.txt"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("нет прав на создание символических ссылок")
        scan = org.scan_folder(self.root)
        self.assertEqual([f.name for f in scan.files], ["real.txt"])
        self.assertIn("link.txt", [name for name, _ in scan.skipped])

    def test_file_with_access_error_is_skipped_and_scan_continues(self):
        """Если Windows не даёт даже прочитать сведения о файле — он пропускается, анализ идёт дальше."""
        self.make_file("ok.txt")
        self.make_file("locked.txt")
        real = org._service_reason

        def fake(entry):
            if entry.name == "locked.txt":
                raise PermissionError("доступ запрещён")
            return real(entry)

        with mock.patch.object(org, "_service_reason", side_effect=fake):
            scan = org.scan_folder(self.root)
        self.assertEqual([f.name for f in scan.files], ["ok.txt"])
        self.assertEqual(scan.skipped, [("locked.txt", "нет доступа или файл занят другой программой")])

    def test_scan_does_not_open_file_contents(self):
        """Анализ только читает список файлов — содержимое не открывается (это быстро и безопасно)."""
        self.make_file("a.txt")
        self.make_file("b.txt")
        with mock.patch("builtins.open", side_effect=AssertionError("файл открыт при анализе")):
            scan = org.scan_folder(self.root)
        self.assertEqual(len(scan.files), 2)

    def test_sizes_and_categories(self):
        self.make_file("a.png", b"12345")
        info = org.scan_folder(self.root).files[0]
        self.assertEqual((info.size, info.category), (5, org.CAT_IMAGES))

    def test_unsafe_folders_are_rejected(self):
        drive_root = Path(self.root.anchor)
        with self.assertRaises(org.UnsafeFolderError):
            org.scan_folder(drive_root)
        windows = os.environ.get("SystemRoot")
        if windows:
            with self.assertRaises(org.UnsafeFolderError):
                org.check_folder(windows)
            with self.assertRaises(org.UnsafeFolderError):
                org.check_folder(Path(windows) / "System32")

    def test_not_a_folder_is_rejected(self):
        file = self.make_file("a.txt")
        with self.assertRaises(org.UnsafeFolderError):
            org.check_folder(file)
        with self.assertRaises(org.UnsafeFolderError):
            org.check_folder(self.root / "missing")


# ---------------------------------------------------------------------
class SortingTests(TempFolderTestCase):
    def test_preview_does_not_touch_files(self):
        self.make_file("a.txt")
        self.make_file("b.png")
        before = sorted(p.name for p in self.root.iterdir())
        plan = org.build_plan(org.scan_folder(self.root).files, self.root)
        self.assertEqual(len(plan), 2)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)  # ничего не создано и не двинуто

    def test_files_go_to_category_folders(self):
        names = ["a.pdf", "b.PNG", "c.mp4", "d.mp3", "e.zip", "f.exe", "g.unknown"]
        for name in names:
            self.make_file(name, name)
        _, result = self.sort_everything()
        self.assertEqual((result.moved, result.errors), (7, []))
        expected = {
            "Документы/a.pdf", "Изображения/b.PNG", "Видео/c.mp4", "Аудио/d.mp3",
            "Архивы/e.zip", "Программы/f.exe", "Другое/g.unknown",
        }
        for relative in expected:
            with self.subTest(relative=relative):
                self.assertTrue((self.root / relative).is_file())
        # В корне остались только папки категорий
        self.assertTrue(all(p.is_dir() for p in self.root.iterdir()))

    def test_content_is_preserved(self):
        self.make_file("a.txt", "привет")
        self.sort_everything()
        self.assertEqual((self.root / "Документы" / "a.txt").read_text(encoding="utf-8"), "привет")

    def test_existing_folders_are_reused(self):
        (self.root / "Документы").mkdir()
        self.make_file("a.txt")
        _, result = self.sort_everything()
        self.assertEqual(result.moved, 1)

    def test_name_conflict_with_existing_file(self):
        self.make_file("Документы/report.txt", "OLD")
        self.make_file("report.txt", "NEW")
        _, result = self.sort_everything()
        self.assertEqual(result.errors, [])
        self.assertEqual((self.root / "Документы" / "report.txt").read_text(), "OLD")
        self.assertEqual((self.root / "Документы" / "report (1).txt").read_text(), "NEW")

    def test_conflict_names_are_chosen_one_after_another(self):
        self.make_file("Изображения/photo.jpg", "0")
        self.make_file("Изображения/photo (1).jpg", "1")
        self.make_file("photo.jpg", "2")
        self.sort_everything()
        self.assertEqual((self.root / "Изображения" / "photo (2).jpg").read_text(), "2")

    def test_same_name_within_one_plan_is_made_unique(self):
        """Имя, обещанное в плане, считается занятым ещё до перемещения."""
        folder = self.root / "Документы"
        reserved = set()
        first = org.unique_path(folder / "a.txt", reserved)
        reserved.add(os.path.normcase(str(first)))
        second = org.unique_path(folder / "a.txt", reserved)
        self.assertEqual((first.name, second.name), ("a.txt", "a (1).txt"))

    def test_name_conflict_is_case_insensitive_on_windows(self):
        self.make_file("Документы/Report.TXT", "OLD")
        self.make_file("report.txt", "NEW")
        self.sort_everything()
        self.assertEqual(len(list((self.root / "Документы").iterdir())), 2)

    def test_no_overwrite_if_name_taken_after_preview(self):
        """Файл с таким именем появился ПОСЛЕ предпросмотра — перезаписи нет."""
        self.make_file("a.txt", "NEW")
        plan = org.build_plan(org.scan_folder(self.root).files, self.root)
        self.make_file("Документы/a.txt", "APPEARED LATER")
        history = org.UndoHistory()
        result = org.execute_plan(plan, history)
        self.assertEqual(result.errors, [])
        self.assertEqual((self.root / "Документы" / "a.txt").read_text(), "APPEARED LATER")
        self.assertEqual((self.root / "Документы" / "a (1).txt").read_text(), "NEW")

    def test_safe_move_refuses_to_overwrite(self):
        source = self.make_file("src.txt", "S")
        target = self.make_file("dst.txt", "T")
        with self.assertRaises(org.OrganizerError):
            org.safe_move(source, target)
        self.assertEqual(target.read_text(), "T")
        self.assertTrue(source.exists())

    def test_no_file_is_ever_deleted(self):
        for i in range(5):
            self.make_file(f"f{i}.txt", str(i))
        self.make_file("dup1.bin", "same")
        self.make_file("dup2.bin", "same")   # дубликаты тоже не удаляются
        self.sort_everything()
        found = [p for p in self.root.rglob("*") if p.is_file()]
        self.assertEqual(len(found), 7)


# ---------------------------------------------------------------------
class ErrorHandlingTests(TempFolderTestCase):
    def test_locked_file_does_not_stop_the_rest(self):
        self.make_file("a.txt")
        self.make_file("b.txt")
        self.make_file("c.txt")
        plan = org.build_plan(org.scan_folder(self.root).files, self.root)
        real_move = org.shutil.move

        def fake_move(src, dst):
            if src.endswith("b.txt"):
                raise PermissionError("файл занят")
            return real_move(src, dst)

        history = org.UndoHistory()
        with mock.patch.object(org.shutil, "move", side_effect=fake_move):
            result = org.execute_plan(plan, history)
        self.assertEqual(result.moved, 2)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("b.txt", result.errors[0])
        self.assertTrue((self.root / "b.txt").exists())          # заблокированный остался на месте
        self.assertTrue((self.root / "Документы" / "a.txt").exists())
        self.assertTrue((self.root / "Документы" / "c.txt").exists())

    def test_file_removed_after_preview(self):
        a = self.make_file("a.txt")
        self.make_file("b.txt")
        plan = org.build_plan(org.scan_folder(self.root).files, self.root)
        a.unlink()
        result = org.execute_plan(plan, org.UndoHistory())
        self.assertEqual(result.moved, 1)
        self.assertEqual(len(result.errors), 1)

    def test_symlink_in_plan_is_not_moved(self):
        target = self.make_file("real.txt")
        link = self.root / "link.txt"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("нет прав на создание символических ссылок")
        plan = [org.PlanItem(link, org.CAT_DOCUMENTS, self.root / "Документы" / "link.txt", 0)]
        result = org.execute_plan(plan, org.UndoHistory())
        self.assertEqual(result.moved, 0)
        self.assertTrue(link.is_symlink())

    def test_folder_name_taken_by_a_file(self):
        self.make_file("Документы", "я файл, а не папка")
        self.make_file("a.txt")
        plan = org.build_plan(
            [org.FileInfo(self.root / "a.txt", 4, org.CAT_DOCUMENTS)], self.root)
        result = org.execute_plan(plan, org.UndoHistory())
        self.assertEqual(result.moved, 0)
        self.assertEqual(len(result.errors), 1)
        self.assertTrue((self.root / "a.txt").exists())

    def test_failed_moves_are_not_in_history(self):
        self.make_file("a.txt")
        plan = org.build_plan(org.scan_folder(self.root).files, self.root)
        history = org.UndoHistory()
        with mock.patch.object(org.shutil, "move", side_effect=PermissionError):
            org.execute_plan(plan, history)
        self.assertFalse(history.can_undo)

    def test_error_descriptions_are_russian(self):
        self.assertIn("доступа", org.describe_error(PermissionError()))
        self.assertIn("не найден", org.describe_error(FileNotFoundError()))


# ---------------------------------------------------------------------
class DuplicateTests(TempFolderTestCase):
    def find(self):
        return org.find_duplicates(org.scan_folder(self.root).files)

    def test_same_content_different_names(self):
        self.make_file("original.txt", "одинаковое содержимое")
        self.make_file("копия.txt", "одинаковое содержимое")
        self.make_file("other.txt", "другое содержимое")
        groups = self.find()
        self.assertEqual(len(groups), 1)
        self.assertEqual([f.name for f in groups[0].files], ["original.txt", "копия.txt"])

    def test_same_name_different_content_is_not_duplicate(self):
        self.make_file("a.txt", "AAAA")
        self.make_file("sub/a.txt", "AAAA")   # то же имя, но во вложенной папке — не сканируется
        self.make_file("b.txt", "BBBB")       # тот же размер, другое содержимое
        self.assertEqual(self.find(), [])

    def test_same_size_different_content(self):
        self.make_file("a.bin", "12345")
        self.make_file("b.bin", "54321")
        self.assertEqual(self.find(), [])

    def test_large_files_with_same_start_but_different_end(self):
        """Проверка второго шага: начало одинаковое, а конец разный."""
        head = b"x" * (org.QUICK_SIZE + 1000)
        self.make_file("a.bin", head + b"A")
        self.make_file("b.bin", head + b"B")
        self.make_file("c.bin", head + b"A")
        groups = self.find()
        self.assertEqual(len(groups), 1)
        self.assertEqual([f.name for f in groups[0].files], ["a.bin", "c.bin"])

    def test_different_sizes_are_never_hashed(self):
        self.make_file("a.bin", "1")
        self.make_file("b.bin", "22")
        with mock.patch.object(org, "file_sha256") as hasher, \
             mock.patch.object(org, "quick_hash") as quick:
            self.assertEqual(self.find(), [])
        hasher.assert_not_called()
        quick.assert_not_called()

    def test_wasted_space(self):
        self.make_file("a1.dat", b"A" * 1000)
        self.make_file("a2.dat", b"A" * 1000)
        self.make_file("a3.dat", b"A" * 1000)      # 3 копии -> лишних 2 * 1000
        self.make_file("b1.dat", b"B" * 500)
        self.make_file("b2.dat", b"B" * 500)       # 2 копии -> лишняя 1 * 500
        self.make_file("unique.dat", b"C" * 700)
        groups = self.find()
        self.assertEqual(len(groups), 2)
        self.assertEqual(org.total_wasted(groups), 2500)
        self.assertEqual(groups[0].wasted_bytes, 2000)   # самая «дорогая» группа первая

    def test_empty_files_are_ignored(self):
        self.make_file("e1.txt", b"")
        self.make_file("e2.txt", b"")
        self.assertEqual(self.find(), [])

    def test_unreadable_file_is_ignored(self):
        self.make_file("a.txt", "same")
        self.make_file("b.txt", "same")
        self.make_file("c.txt", "same")
        real = org.file_sha256

        def fake(path):
            if str(path).endswith("b.txt"):
                raise PermissionError
            return real(path)

        with mock.patch.object(org, "file_sha256", side_effect=fake):
            groups = self.find()
        self.assertEqual([f.name for f in groups[0].files], ["a.txt", "c.txt"])

    def test_sha256_matches_hashlib(self):
        import hashlib
        data = os.urandom(3 * org.CHUNK_SIZE + 123)   # больше трёх блоков
        path = self.make_file("big.bin", data)
        self.assertEqual(org.file_sha256(path), hashlib.sha256(data).hexdigest())

    def test_progress_reaches_total(self):
        self.make_file("a.txt", "same")
        self.make_file("b.txt", "same")
        self.make_file("c.txt", "unique!")
        self.make_file("d.txt", "unique?")
        calls = []
        org.find_duplicates(org.scan_folder(self.root).files, lambda d, t: calls.append((d, t)))
        self.assertTrue(calls)
        self.assertEqual(calls[-1][0], calls[-1][1])

    def test_duplicates_are_not_deleted(self):
        self.make_file("a.txt", "same")
        self.make_file("b.txt", "same")
        self.find()
        self.assertEqual(len(list(self.root.iterdir())), 2)


# ---------------------------------------------------------------------
class UndoTests(TempFolderTestCase):
    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def test_undo_restores_everything(self):
        self.make_file("a.txt", "1")
        self.make_file("b.png", "2")
        self.make_file("c.unknown", "3")
        before = self.snapshot()
        history, _ = self.sort_everything()
        self.assertNotEqual(self.snapshot(), before)
        self.assertTrue(history.can_undo)
        result = history.undo_last()
        self.assertEqual((result.moved, result.errors), (3, []))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(history.can_undo)

    def test_undo_without_history_does_nothing(self):
        result = org.UndoHistory().undo_last()
        self.assertEqual((result.moved, result.errors), (0, []))

    def test_undo_restores_original_name_after_conflict(self):
        self.make_file("Документы/a.txt", "OLD")
        self.make_file("a.txt", "NEW")
        history, _ = self.sort_everything()
        history.undo_last()
        self.assertEqual((self.root / "a.txt").read_text(), "NEW")
        self.assertEqual((self.root / "Документы" / "a.txt").read_text(), "OLD")  # чужой файл не тронут
        self.assertFalse((self.root / "Документы" / "a (1).txt").exists())

    def test_undo_never_overwrites_occupied_place(self):
        self.make_file("a.txt", "MINE")
        history, _ = self.sort_everything()
        self.make_file("a.txt", "SOMEONE ELSE")      # старое место занято другим файлом
        result = history.undo_last()
        self.assertEqual(result.moved, 0)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual((self.root / "a.txt").read_text(), "SOMEONE ELSE")
        self.assertEqual((self.root / "Документы" / "a.txt").read_text(), "MINE")

    def test_undo_can_be_repeated_after_problem_is_solved(self):
        self.make_file("a.txt", "MINE")
        history, _ = self.sort_everything()
        blocker = self.make_file("a.txt", "BLOCKER")
        first = history.undo_last()
        self.assertEqual(first.remaining, 1)
        self.assertTrue(history.can_undo)
        blocker.unlink()                              # пользователь сам освободил место
        second = history.undo_last()
        self.assertEqual((second.moved, second.errors), (1, []))
        self.assertEqual((self.root / "a.txt").read_text(), "MINE")

    def test_undo_when_moved_file_is_gone(self):
        self.make_file("a.txt")
        self.make_file("b.txt")
        history, _ = self.sort_everything()
        (self.root / "Документы" / "a.txt").unlink()   # пользователь удалил файл сам
        result = history.undo_last()
        self.assertEqual(result.moved, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertTrue((self.root / "b.txt").exists())

    def test_undo_removes_only_folders_created_by_sorting(self):
        (self.root / "Документы").mkdir()               # эта папка существовала до сортировки
        self.make_file("a.txt")
        self.make_file("b.png")
        history, _ = self.sort_everything()
        history.undo_last()
        self.assertTrue((self.root / "Документы").is_dir())        # чужая папка осталась
        self.assertFalse((self.root / "Изображения").exists())     # созданная программой убрана

    def test_undo_keeps_created_folder_if_it_is_not_empty(self):
        self.make_file("b.png")
        history, _ = self.sort_everything()
        self.make_file("Изображения/new_file.png", "added later by user")
        history.undo_last()
        self.assertTrue((self.root / "Изображения" / "new_file.png").exists())

    def test_failed_sorting_leaves_no_empty_folders(self):
        self.make_file("a.txt")
        plan = org.build_plan(org.scan_folder(self.root).files, self.root)
        with mock.patch.object(org.shutil, "move", side_effect=PermissionError):
            org.execute_plan(plan, org.UndoHistory())
        self.assertFalse((self.root / "Документы").exists())

    def test_only_last_sorting_is_undone(self):
        self.make_file("a.txt")
        history, _ = self.sort_everything()
        self.make_file("b.txt")
        self.sort_everything(history)
        history.undo_last()                            # отменяется только вторая сортировка
        self.assertTrue((self.root / "b.txt").exists())
        self.assertTrue((self.root / "Документы" / "a.txt").exists())
        self.assertTrue(history.can_undo)


# ---------------------------------------------------------------------
class StatsAndFormatTests(TempFolderTestCase):
    def test_stats(self):
        self.make_file("a.txt", b"1" * 10)
        self.make_file("b.pdf", b"2" * 20)
        self.make_file("c.png", b"3" * 30)
        self.make_file("d.xyz", b"4" * 40)
        files = org.scan_folder(self.root).files
        stats = org.compute_stats(files)
        self.assertEqual(stats.total_files, 4)
        self.assertEqual(stats.total_size, 100)
        self.assertEqual(stats.counts[org.CAT_DOCUMENTS], 2)
        self.assertEqual(stats.counts[org.CAT_IMAGES], 1)
        self.assertEqual(stats.counts[org.CAT_OTHER], 1)
        self.assertEqual(stats.counts[org.CAT_VIDEO], 0)
        self.assertIsNone(stats.duplicate_groups)     # дубликаты ещё не искали

    def test_stats_with_duplicates(self):
        self.make_file("a.dat", b"x" * 100)
        self.make_file("b.dat", b"x" * 100)
        files = org.scan_folder(self.root).files
        stats = org.compute_stats(files, org.find_duplicates(files))
        self.assertEqual((stats.duplicate_groups, stats.wasted_bytes), (1, 100))

    def test_format_size(self):
        self.assertEqual(org.format_size(0), "0 Б")
        self.assertEqual(org.format_size(1023), "1023 Б")
        self.assertEqual(org.format_size(1536), "1,5 КБ")
        self.assertEqual(org.format_size(5 * 1024 ** 2), "5,0 МБ")
        self.assertEqual(org.format_size(3 * 1024 ** 3), "3,0 ГБ")

    def test_plural(self):
        forms = ("файл", "файла", "файлов")
        expected = {0: "0 файлов", 1: "1 файл", 2: "2 файла", 5: "5 файлов",
                    11: "11 файлов", 21: "21 файл", 24: "24 файла", 112: "112 файлов"}
        for number, text in expected.items():
            with self.subTest(number=number):
                self.assertEqual(org.plural_ru(number, forms), text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
