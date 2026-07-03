'''Logo widget for the terminal UI.'''

from textual.widgets import Static
from rich.text import Text


class Logo(Static):
    '''A widget that displays a terminal logo with a gradient from blue to purple.
    
    The logo is inspired by the Gemini CLI logo and uses Unicode block characters
    to create a modern, minimal, premium visual identity.
    '''
    
    def render(self) -> Text:
        '''Render the logo with a gradient from #6EA8FE to #C87AFF.'''
        # Asymmetrical arrow/ribbon design built with block characters
        # Width ranges from 3 to 8 characters, height is 7 lines
        lines = [
            "[color=#6EA8FE]   ▄▄▄[/color]",
            "[color=#7D9FFE]  ▄████▄[/color]",
            "[color=#8B7CFF] ▄██████▄[/color]",
            "[color=#9F7CFF]████████[/color]",
            "[color=#B26CFF] ██████▀[/color]",
            "[color=#BD73FF]  ████▀[/color]",
            "[color=#C87AFF]   ██▀[/color]"
        ]
        return Text.from_markup("\n".join(lines))
