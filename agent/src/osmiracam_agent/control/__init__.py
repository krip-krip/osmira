"""Camera control (PTZ): generic actions, camera drivers and the controller.

Design: docs/pilotage.md and ADR 0015. Input devices produce generic events,
a profile maps them to generic actions, the controller applies them to the
controlled camera through its driver. No layer knows a camera brand or a
device model except its own module.
"""
