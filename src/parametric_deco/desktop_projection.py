"""Projection tab of the desktop editor: looks, layers, colours and output settings."""
from copy import deepcopy
from dataclasses import asdict, fields
import json

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout,
    QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .visuals.presets import PRESETS, preset_settings
from .visuals.settings import (BOOLEANS, INTEGERS, MAX_OVERLAYS, MAX_PALETTE, OPTIONS, RANGES,
                               Content, Layer, Projection, projection_from_dict)

CONTENT = tuple(f.name for f in fields(Content))
OVERLAY = ('blend', 'opacity')
OUTPUT = tuple(f.name for f in fields(Projection) if f.name not in (*CONTENT, 'layers', 'enabled'))
GROUPS = (
    ('Pattern', ('effect', 'coordinate', 'wave', 'speed', 'phase', 'repeats', 'width', 'softness',
                 'mirror', 'warp', 'warp_scale', 'twist', 'center', 'stagger', 'scatter')),
    ('Where', ('parts', 'edge_only', 'edge_style', 'edge_width', 'z_range')),
    ('Colour', ('color', 'background', 'palette', 'color_by', 'color_span', 'color_speed',
                'brightness')),
)
HINTS = {
    'parts': 'Name patterns such as ["tier1*", "role:backplate"]; [] selects every part',
    'center': 'X, Y in half board widths from the centre', 'z_range': 'Low, high share of the relief',
    'stagger': 'Delay in cycles from the first to the last module',
    'scatter': 'Random delay per part, in cycles',
    'bpm': 'Above zero, speeds count cycles per beat',
    'projector_mm': 'Measured lens position: X, Y from the board centre, Z from the wall',
    'edge_width': 'Share of 100 mm: 0.05 is 5 mm',
    'include_board': 'Also project on the backplate between the parts',
}


class Swatch(QPushButton):
    """A colour button; alpha is part of the choice."""

    def __init__(self, changed):
        super().__init__()
        self.value = [0.0, 0.0, 0.0, 1.0]
        self.changed = changed
        self.clicked.connect(self.choose)

    def show_value(self, value):
        self.value = list(value)
        r, g, b = (round(v * 255) for v in value[:3])
        ink = '#111' if 0.3 * r + 0.6 * g + 0.1 * b > 140 else '#eee'
        self.setText(f'#{r:02x}{g:02x}{b:02x}' + (f' · {value[3]:.0%}' if value[3] < 1 else ''))
        self.setStyleSheet(f'background:rgb({r},{g},{b});color:{ink};padding:4px 8px')

    def choose(self):
        start = QColor.fromRgbF(*self.value)
        color = QColorDialog.getColor(start, self, 'Colour',
                                      QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if color.isValid():
            self.changed([round(v, 4) for v in color.getRgbF()])


class PaletteEditor(QWidget):
    """Colour stops after the main colour."""

    def __init__(self, changed):
        super().__init__()
        self.changed, self.value = changed, []
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)

    def show_value(self, value):
        self.value = [list(c) for c in value]
        while self.row.count():
            old = self.row.takeAt(0).widget()
            if old:
                old.setParent(None)
                old.deleteLater()
        for index, color in enumerate(self.value):
            swatch = Swatch(lambda c, n=index: self.changed(
                [*self.value[:n], c, *self.value[n + 1:]]))
            swatch.show_value(color)
            self.row.addWidget(swatch)
        for text, usable, action in (
                ('+', len(self.value) < MAX_PALETTE,
                 lambda: self.changed([*self.value, [1.0, 1.0, 1.0, 1.0]])),
                ('−', bool(self.value), lambda: self.changed(self.value[:-1]))):
            button = QPushButton(text)
            button.setEnabled(usable)
            button.setFixedWidth(34)
            button.clicked.connect(action)
            self.row.addWidget(button)
        self.row.addStretch(1)


class ProjectionPanel(QWidget):
    """Edits one complete projection object; the window stores and validates it."""

    def __init__(self, apply, fail):
        super().__init__()
        self.apply, self.fail = apply, fail
        self.data = asdict(Projection())
        self.layer = 0
        self.controls = {}
        outer = QVBoxLayout(self)
        top = QHBoxLayout()
        self.controls['enabled'] = self._control('enabled', False)
        self.controls['enabled'].setText('Show content')
        self.looks = QComboBox()
        self.looks.addItems(['Choose a look…', *PRESETS])
        self.looks.activated.connect(self.use_look)
        top.addWidget(self.controls['enabled'])
        top.addWidget(self.looks, 1)
        outer.addLayout(top)
        layers = QHBoxLayout()
        self.layers = QComboBox()
        self.layers.activated.connect(self.select_layer)
        layers.addWidget(self.layers, 1)
        self.buttons = {}
        for name, action in (('Add', self.add_layer), ('Copy', self.copy_layer),
                             ('Remove', self.remove_layer), ('Up', self.raise_layer)):
            self.buttons[name] = QPushButton(name)
            self.buttons[name].clicked.connect(action)
            layers.addWidget(self.buttons[name])
        outer.addLayout(layers)
        body = QWidget()
        column = QVBoxLayout(body)
        self.blend_box = self._group('Blending', OVERLAY, asdict(Layer()))
        column.addWidget(self.blend_box)
        for title, names in GROUPS:
            column.addWidget(self._group(title, names, self.data))
        column.addWidget(self._group('All layers and output', OUTPUT, self.data))
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.show_projection(self.data)

    def _group(self, title, names, defaults):
        box = QGroupBox(title)
        form = QFormLayout(box)
        for name in names:
            control = self.controls[name] = self._control(name, defaults[name])
            control.setToolTip(HINTS.get(name, ''))
            form.addRow(name.replace('_', ' ').capitalize(), control)
        return box

    def _control(self, name, value):
        def changed(new, key=name):
            self.set_value(key, new)
        if name in BOOLEANS:
            control = QCheckBox()
            control.toggled.connect(changed)
        elif name in OPTIONS:
            control = QComboBox()
            control.addItems(OPTIONS[name])
            control.currentTextChanged.connect(changed)
        elif name in RANGES:
            control = QDoubleSpinBox()
            whole = name in INTEGERS
            control.setDecimals(0 if whole else 3)
            control.setRange(*RANGES[name])
            control.setSingleStep(128 if whole else 1 if name == 'bpm' else 0.05)
            control.setKeyboardTracking(False)
            control.valueChanged.connect(lambda v: changed(int(v) if whole else round(v, 6)))
        elif name in ('color', 'background'):
            control = Swatch(changed)
        elif name == 'palette':
            control = PaletteEditor(changed)
        else:
            control = QLineEdit()

            def typed():
                try:
                    changed(json.loads(control.text()))
                except ValueError:
                    self.fail(f'{name} requires a JSON list. ' + HINTS.get(name, ''))
                    self.show_projection(self.data)
            control.editingFinished.connect(typed)
        return control

    # Values ------------------------------------------------------------------
    def target(self, data):
        return data if self.layer == 0 else data['layers'][self.layer - 1]

    def set_value(self, key, value):
        data = deepcopy(self.data)
        place = self.target(data) if key in CONTENT + OVERLAY else data
        if place.get(key) != value:
            place[key] = value
            self.apply(data)

    def show_projection(self, data):
        self.data = json.loads(json.dumps(data))
        self.layer = min(self.layer, len(self.data['layers']))
        self.layers.clear()
        for n, layer in enumerate((self.data, *self.data['layers'])):
            self.layers.addItem(f"{n + 1} · {layer['effect']} / {layer['coordinate']}")
        self.layers.setCurrentIndex(self.layer)
        self.blend_box.setVisible(self.layer > 0)
        self.buttons['Add'].setEnabled(len(self.data['layers']) < MAX_OVERLAYS)
        self.buttons['Copy'].setEnabled(len(self.data['layers']) < MAX_OVERLAYS)
        self.buttons['Remove'].setEnabled(self.layer > 0)
        self.buttons['Up'].setEnabled(self.layer > 1)
        for key, control in self.controls.items():
            source = self.target(self.data) if key in CONTENT + OVERLAY else self.data
            if key not in source:
                continue
            value = source[key]
            control.blockSignals(True)
            if isinstance(control, QCheckBox):
                control.setChecked(value)
            elif isinstance(control, QComboBox):
                control.setCurrentText(value)
            elif isinstance(control, QDoubleSpinBox):
                control.setValue(value)
            elif isinstance(control, QLineEdit):
                control.setText(json.dumps(value))
            else:
                control.show_value(value)
            control.blockSignals(False)

    # Layers and looks ----------------------------------------------------------
    def select_layer(self, index):
        self.layer = max(index, 0)
        self.show_projection(self.data)

    def _with_layers(self, layers, selected):
        self.layer = selected
        self.apply({**deepcopy(self.data), 'layers': layers})

    def add_layer(self):
        layers = deepcopy(self.data['layers'])
        self._with_layers([*layers, asdict(Layer())], len(layers) + 1)

    def copy_layer(self):
        layers = deepcopy(self.data['layers'])
        source = self.target(self.data)
        copy = {**asdict(Layer()), **{k: deepcopy(source[k]) for k in CONTENT}}
        copy.update({k: source[k] for k in OVERLAY if k in source})
        self._with_layers([*layers, copy], len(layers) + 1)

    def remove_layer(self):
        if self.layer:
            layers = deepcopy(self.data['layers'])
            layers.pop(self.layer - 1)
            self._with_layers(layers, self.layer - 1)

    def raise_layer(self):
        if self.layer > 1:
            layers = deepcopy(self.data['layers'])
            n = self.layer - 1
            layers[n - 1], layers[n] = layers[n], layers[n - 1]
            self._with_layers(layers, self.layer - 1)

    def use_look(self, index):
        if index < 1:
            return
        name = self.looks.itemText(index)
        self.looks.setCurrentIndex(0)
        self.layer = 0
        chosen = preset_settings(name)
        # The measured projector and image sizes belong to the room, not to the look.
        for key in ('projector_mm', 'projector_pixels', 'surfaces'):
            chosen[key] = self.data[key]
        for key in ('atlas_width', 'atlas_height'):
            chosen[key] = max(self.data[key], chosen.get(key, 0))
        self.apply(asdict(projection_from_dict(chosen)))
