"""Controls shared by the workbench and its dialogs."""

from textual.widgets import Checkbox


class StateCheckbox(Checkbox):
    """Keep the check mark meaningful even when the terminal ignores colors."""

    @property
    def BUTTON_INNER(self):
        return "X" if self.value else " "
