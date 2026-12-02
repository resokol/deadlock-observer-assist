import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication
from observer_assist.tournament_panel import TournamentPanel
from observer_assist.tournaments import TournamentStore


def test_winner_names_follow_selected_teams_with_stable_side_ids(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    alpha, beta = store.add_team(tid, 'Alpha'), store.add_team(tid, 'Beta')
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    panel = TournamentPanel(store, settings, lambda: None)
    try:
        panel.amber.setCurrentIndex(panel.amber.findData(alpha))
        panel.sapphire.setCurrentIndex(panel.sapphire.findData(beta))
        assert panel.winner.itemText(panel.winner.findData(2)) == 'Alpha'
        assert panel.winner.itemText(panel.winner.findData(3)) == 'Beta'
        panel.winner.setCurrentIndex(panel.winner.findData(2))
        panel.amber.setCurrentIndex(panel.amber.findData(beta))
        panel.sapphire.setCurrentIndex(panel.sapphire.findData(alpha))
        assert panel.winner.currentData() == 2
        assert panel.winner.currentText() == 'Beta'
        panel.set_slave(True)
        panel.apply_shared({'tournament': store.get(tid), 'amber': alpha, 'sapphire': beta})
        assert panel.winner.itemText(panel.winner.findData(2)) == 'Alpha'
        assert panel.winner.itemText(panel.winner.findData(3)) == 'Beta'
        assert not panel.winner.isEnabled()
    finally:
        panel.stop()
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()
