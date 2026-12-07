# Switch

An on/off setting **applied at once**, without a Save button: a right of an instance on a source (Picture, Control).

- `<label class="os-switch"><input type="checkbox" role="switch"><span class="os-switch__track"></span><span class="os-sr">Picture of CAM 1</span></label>`. The label may be visible (text after the track) or, in a table whose column says what it is, only for screen readers (`os-sr`).
- Off: `surface-3` track, grey knob. On: `accent` track, knob on the right. Never red or green: those are tally.
- Disabled (`disabled` on the input): dimmed; say why in the `title` of the label ("Node full: 4 of 4 decoders").
- The change is sent as soon as it is made. If the Core refuses it, the switch goes back and an Alert says why.
- Inside a form with a Save button, use a Checkbox instead: a Switch promises an immediate effect.
