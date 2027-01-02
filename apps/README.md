# Matrix Notes and Matrix Clock

Matrix Full includes both apps. They work offline and need no resident service.

## Notes

Start typing in the blank page or press **Ctrl+N**. Enter moves from the title to the text. The app saves as you write and before switching notes. **Ctrl+S** saves immediately. Use **Ctrl+F** to search titles and text, **Ctrl+L** to show or hide the list, and **Ctrl+Shift+S** to export a plain text copy.

Press **Ctrl+G** or click the magnifier to find text inside the current note. Select a phrase first to look for other occurrences, or open a note from a library search and press **Ctrl+G** to jump to that term. **Enter** and **Shift+Enter** move through matches in either direction and wrap around. **F3** and **Shift+F3** also work while editing. Press **Esc** to return to the text.

Use **Ctrl+Enter** on a line to make a checklist item or toggle its checkmark. You can also click the box. Enter continues the list and Enter on an empty item ends it. The footer tracks completed items. Click its arrow or press **F4** for the next unchecked line and **Shift+F4** for the previous one. Both directions wrap around. Existing lines starting with `[ ] ` or `[x] ` work too.

Pin important notes to the top. Archive moves a note out of the main list. Open Archive and choose Restore to bring it back.

Notes are stored locally in `$XDG_DATA_HOME/matrix-notes/notes.sqlite3`. This is a plain SQLite database. Keep a backup if the notes matter to you.

## Clock

Use **+** or **Ctrl+N** in World to search the installed time zone database. The bright dots span 06:00 to 18:00 in each city. The vertical marker shows its local time. Drag the slider to compare times up to 12 hours ahead or behind in 15-minute steps. Choose **Now** to return to the present.

**Ctrl+1** opens World and **Ctrl+2** opens Stopwatch. Press **L** while timing to mark a lap. The copy button copies tab-separated lap numbers, split times, elapsed times and the total. Pause before resetting.

The stopwatch includes time spent asleep or away from the app. It resumes on the same boot and reopens paused at its last saved reading after a reboot. Cities and stopwatch state are kept in `$XDG_CONFIG_HOME/matrix-clock/clocks.json`.

## Run from source

Both apps use the system Python 3, PyGObject, GTK 4, libadwaita, Pycairo and system time zone data. From the repository root, run either app or the display-independent tests.

```sh
python3 -IB apps/notes.py
python3 -IB apps/clock.py
python3 -IB apps/test_apps.py
```
