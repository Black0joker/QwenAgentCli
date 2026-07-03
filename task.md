Create a Textual widget that renders a terminal logo inspired by the Gemini CLI logo.

Requirements:

- DO NOT copy the original logo exactly.
- Create an original geometric logo with the same overall feeling.
- The logo should be built entirely from Unicode block characters such as:
  - ▄ ▀ █ ▌ ▐ ▖ ▗ ▘ ▝ ■
  - or Braille characters if they produce smoother edges.
- The logo should look sharp in a terminal.
- Width should be around 6–8 characters.
- Height should be around 7–9 lines.
- The logo should have a slight ">" or arrow / ribbon appearance.
- Use asymmetrical pixel-art styling.

Colors:

Use a gradient similar to Gemini CLI:

Top:
- #6EA8FE

Middle:
- #8B7CFF

Lower:
- #B26CFF

Bottom:
- #C87AFF

The colors should smoothly transition from blue into purple.

Implementation:

- Create a custom Static widget named Logo.
- Use Rich Text or Text.from_markup().
- Apply colors using Rich markup.
- The logo should preserve alignment using a monospace font.
- No emojis.
- No images.
- No SVG.
- Pure terminal rendering.

Example layout:

      >
     >>
    >>>
     >>
      >

The final result should feel modern, minimal, premium, and similar in quality to Gemini CLI.