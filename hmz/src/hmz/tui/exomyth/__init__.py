"""Exomyth: one epic drawn across the terminal as a timeline of its sessions, and as a flame.

What the web draws on a canvas, drawn in cells. Every session is a process of its own, under
the session that started it, and every lane of a process is a row; a span is a bar across its
row, cut to the eighth of a cell at either end with the block characters a terminal has for
that, coloured by what it is in the colours of the interface's theme. Zoomed and panned around
the span under the cursor, searched by name, and read whole in a pane under the chart -- a span,
its process, or a stretch of time picked from one span to another, summed by category. The
other views weigh that stretch, or the window: where it went, each agent, flow or program, its
sessions merged or apart, then its spans as they nest, as nested bars over a list of the totals;
and every name its spans go by, summed, in a table sorted by any column.

Drawn a row at a time, and only the rows on screen: each row is a lane of spans sorted by
start, so what falls inside the window is found by bisection, and spans narrower than a cell
are merged into the cell they share -- fifty thousand spans are a screen of rows, not fifty
thousand bars.

A module here holds one part of it: the epic read for drawing, drawn a row at a time and weighed
(:mod:`.model`), and the screen it is drawn on (:mod:`.screen`).
"""
