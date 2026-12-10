"""Loader-section grouping and version ordering for the mod file dialog."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QSizePolicy

from ui.pages.mod_browser_page import (
    CollapsibleSection,
    ProjectFilesDialog,
    _mc_version_sort_key,
)


class LoaderSectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _dialog(self, project_type='mod'):
        dialog = ProjectFilesDialog.__new__(ProjectFilesDialog)
        dialog.project_type = project_type
        return dialog

    def test_loader_key_is_stable_and_deduplicated(self):
        dialog = self._dialog()
        file = SimpleNamespace(loaders=['quilt', 'Fabric'])
        self.assertEqual(dialog._file_loader_key(file), ('fabric', 'quilt'))
        self.assertEqual(
            dialog._loader_section_title(('fabric', 'quilt'), '1.20.1'),
            'Fabric / Quilt 1.20.1',
        )

    def test_non_mods_and_unknown_loaders_fall_back_to_minecraft(self):
        dialog = self._dialog('resourcepack')
        self.assertEqual(
            dialog._file_loader_key(SimpleNamespace(loaders=['fabric'])), ()
        )
        dialog = self._dialog()
        self.assertEqual(
            dialog._file_loader_key(SimpleNamespace(loaders=[])), ()
        )
        self.assertEqual(
            dialog._loader_section_title((), '1.20.1'), 'Minecraft 1.20.1'
        )

    def test_stable_versions_sort_before_their_prereleases(self):
        items = [
            ('26.4-rc-2', ('fabric',)),
            ('26.4', ('fabric',)),
            ('26.4-rc-1', ('neoforge',)),
            ('26.4', ('neoforge',)),
        ]
        items.sort(key=lambda item: dialog_rank(item[1]))
        items.sort(key=lambda item: _mc_version_sort_key(item[0]), reverse=True)
        self.assertEqual(
            [item[0] for item in items],
            ['26.4', '26.4', '26.4-rc-2', '26.4-rc-1'],
        )

    def test_sections_sort_loader_family_within_same_mc(self):
        dialog = self._dialog()
        keys = [
            ('26.4', ('forge',)),
            ('26.4', ()),
            ('26.4', ('fabric',)),
            ('26.3', ('fabric',)),
            ('26.4', ('neoforge',)),
        ]
        keys.sort(key=lambda item: dialog._loader_section_rank(item[1]))
        keys.sort(key=lambda item: _mc_version_sort_key(item[0]), reverse=True)
        self.assertEqual(
            keys,
            [
                ('26.4', ('fabric',)),
                ('26.4', ('forge',)),
                ('26.4', ('neoforge',)),
                ('26.4', ()),
                ('26.3', ('fabric',)),
            ],
        )

    def test_section_light_refreshes_toggle_and_arrow(self):
        section = CollapsibleSection('Fabric 26.3')
        section.apply_light(True)
        self.assertTrue(section._light)
        self.assertTrue(section._toggle.arrow._light)
        self.assertEqual(
            section._toggle.sizePolicy().horizontalPolicy(),
            QSizePolicy.Expanding,
        )
        section.apply_light(False)
        self.assertFalse(section._toggle.arrow._light)
        section.deleteLater()


def dialog_rank(loader_key):
    dialog = ProjectFilesDialog.__new__(ProjectFilesDialog)
    dialog.project_type = 'mod'
    return dialog._loader_section_rank(loader_key)


if __name__ == '__main__':
    unittest.main()
