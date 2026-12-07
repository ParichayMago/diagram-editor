Diagram editor: a desktop editor for large diagrams that can lay themselves out.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Run

```sh
.venv/bin/diagram-editor        # or: .venv/bin/python -m diagram_editor
```

## Using it

- **Add a box**: double-click empty canvas, or press Ctrl+B / click *Add Box*. Type the name, then Enter.
- **Rename**: double-click a box. Enter or Esc finishes.
- **Label an arrow** with what travels over it (`POST /orders`, `order.created`): double-click the arrow. The label sits at the arrow's midpoint and follows it; clear the text to remove it.
- **Move**: drag a box. Drag on empty canvas to select several, then drag them together.
- **Connect**: Shift-drag from one box to another, or switch to *Connect* mode (C) and drag. Esc goes back to *Select*.
- **Delete**: select boxes or arrows and press Delete. Deleting a box removes its arrows.
- **Zoom**: Ctrl+scroll wheel, Ctrl+= / Ctrl+- / Ctrl+0.

## Tests

```sh
.venv/bin/python -m pytest
```
