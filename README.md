<p align="center">
  <img src="assets/banner.svg" alt="Omarchy SwapKVM" width="100%" />
</p>

<p align="center">
  <a href="https://omarchy.org/"><img src="https://img.shields.io/badge/Omarchy-bar%20widget-d4d4d8?style=flat-square&amp;labelColor=27272a" alt="Omarchy bar widget" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-d4d4d8?style=flat-square&amp;labelColor=27272a" alt="MIT license" /></a>
</p>

<p align="center">
  Switch your monitor, mouse, and keyboard between Omarchy and a Mac.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#use">Use</a> ·
  <a href="#configure">Configure</a> ·
  <a href="#development">Development</a>
</p>

## See it in action

![SwapKVM popup showing that the monitor and mouse are on Omarchy, the keyboard is disconnected, and Switch to Mac is available.](assets/popup.png)

*The Omarchy widget rendered in Quickshell with simulated device status.*

## Install

From a clean, committed checkout on Omarchy, run:

```sh
./install-local
```

The installer validates the checkout, then uses Omarchy's plugin installer
to add and enable the widget on the right side of the bar.

SwapKVM uses the system Python with PyGObject, BlueZ, and `ddcutil`. The
monitor must accept DDC/CI input switching and the Omarchy user must have
access to its I²C bus. Pair both Logitech devices over Bluetooth first.

## Use

Click the SwapKVM icon to see the monitor input and the two Bluetooth
connections. Click **Switch to Mac** when you're ready to switch.

For a direct shortcut, add this to your Hyprland `bindings.lua`. Replace an
existing binding for the same shortcut if you're migrating from `desk-switch`.

```lua
o.bind("SUPER + CTRL + SHIFT + M", "Switch desk to Mac",
  '"$HOME/.config/omarchy/plugins/desk.swapkvm/bin/swapkvm" mac')
```

### Switch back from the Mac

Enable key-based SSH access to Omarchy and clone this repo on the Mac. Have
Karabiner run a small wrapper that sets your host and calls
[mac/desk-switch](mac/desk-switch):

```sh
#!/bin/sh
export SWAPKVM_HOST=omarchy
exec ~/omarchy-swapkvm/mac/desk-switch
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `SWAPKVM_HOST` | required | SSH host name or alias of the Omarchy machine |
| `SWAPKVM_PYTHON` | `python3` | Python used for the helper (3.9 or newer) |
| `SWAPKVM_CHANNEL` | `2` | Easy-Switch slot paired with Omarchy |

It moves the monitor over SSH, sends the mouse and keyboard with the
[bundled SoftKVM helper](third_party/softkvm/logi_hidpp.py), then runs
`swapkvm check` on Omarchy. It tries up to three times and shows a notification
naming anything that stayed behind.

`swapkvm check` exits 0 and prints an empty line when all three arrive.
Otherwise it exits 1 and prints the missing names, separated by commas and
spaces. The monitor is reported as `ViewSonic`.

The helper exits 0 when at least one matching device switches and none fail.
A device without ChangeHost is skipped. The helper exits 1 on a switch error
or when no device switches. `--dry-run` exits 0 if at least one device can
switch and the probe reports no errors.

The CLI works over SSH even when the Omarchy shell is closed. Use
`bin/swapkvm status --json` to check the input and connections without switching.

If an RDP session disables the HDMI output, re-enable it before switching the
monitor. A sleeping or disconnected mouse or keyboard has to wake and connect
to the sending host before it can switch.

## Configure

Copy [settings.json](settings.json) to `~/.config/omarchy/swapkvm.json` and
change the values you need. You can also supply just the keys you want to
override. Both the widget and CLI use `$XDG_CONFIG_HOME/omarchy/swapkvm.json`
when `XDG_CONFIG_HOME` is set.

| Key | Default | Meaning |
| --- | --- | --- |
| `connector` | `HDMI-A-1` | DRM connector. Include a card prefix if the connector name is shared. |
| `ddc_bus` | `3` | I²C bus for `ddcutil` |
| `omarchy_source` | `"0x11"` | DDC input value for Omarchy |
| `mac_source` | `"0x12"` | DDC input value for the Mac |
| `mouse_name` | `"MX Anywhere 3"` | Mouse name reported by BlueZ |
| `mouse_feature_index` | `10` | Mouse HID++ CHANGE_HOST feature index |
| `keyboard_name` | `"MX Keys Mini"` | Keyboard name reported by BlueZ |
| `keyboard_feature_index` | `9` | Keyboard HID++ CHANGE_HOST feature index |
| `mac_channel` | `1` | Mac Easy-Switch slot, numbered 1–3 |

The default source values match the ViewSonic VA2708-QHD setup. Use the
actual VCP 60 values for your monitor, since input labels can differ.

## Development

```sh
./validate
```

Runs the simulated switching tests, validates the manifest, and lints the
widget. The simulated tests do not access hardware.

[MIT License](LICENSE)
