from gui.main_window import PAGES, MainWindow


def test_main_window_has_all_pages(qtbot):
    window = MainWindow(hash_backend_name="python")
    qtbot.addWidget(window)
    assert window.nav.count() == window.pages.count() == len(PAGES)

    window.nav.setCurrentRow(2)
    assert window.pages.currentWidget().title == "预览与执行"
    assert "python" in window.backend_label.text()
